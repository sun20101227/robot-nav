import argparse
import json
from pathlib import Path
import sys
import time
import urllib.request


def nav_of(value):
    """Node service reports 'simulation'; the Kotlin NavAuthority reports 'nav'."""
    return value.get("nav") or value["simulation"]


def linear_of(value):
    nav = nav_of(value)
    return nav["command"]["linear"] if "command" in nav else nav["linearMps"]

async def exercise(url, token_file):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(route, body=None):
        headers = {"Authorization": "Bearer " + "a" * 64}
        if body is not None:
            headers.update({"Content-Type": "application/json", "X-Robot-Request": "1"})
        req = urllib.request.Request(url + route, headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
        with opener.open(req, timeout=3) as response:
            return json.load(response)

    params = StdioServerParameters(command=sys.executable, args=[
        "-I", "-B", str(Path(__file__).with_name("nav_mcp.py")),
        "--url", url, "--token-file", token_file])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            assert {tool.name for tool in tools.tools} == {
                "get_navigation_state", "propose_navigation_goal", "stop_navigation"}

            async def call(name, arguments=None):
                result = await session.call_tool(name, arguments or {})
                assert not result.isError, result
                return json.loads(next(item.text for item in result.content if item.type == "text"))

            initial = await call("get_navigation_state")
            assert initial["navigation"]["hardwareEnabled"] is False
            proposed = await call("propose_navigation_goal", {"x": 2, "y": 1})
            assert proposed["status"] == "pending_human_approval"
            assert proposed["navigation"]["state"] == "LOCKED"
            goal_id = proposed["navigation"]["pendingGoal"]["id"]
            lease = request("/api/lease", {"owner": "integration-test-human"})
            sequence = 0

            def control(action, args=None):
                nonlocal sequence
                sequence += 1
                return request("/api/control", {"bootId": lease["bootId"],
                    "leaseId": lease["leaseId"], "sequence": sequence,
                    "action": action, "args": args or []})

            control("clearFaults")
            ready = control("acceptGoal", [goal_id])
            deadline = time.monotonic() + 10
            while nav_of(ready)["state"] == "PLANNING" and time.monotonic() < deadline:
                time.sleep(0.1)
                ready = control("heartbeat")
            assert nav_of(ready)["state"] == "READY"
            assert linear_of(ready) == 0
            started = nav_of(control("start"))["state"]
            deadline = time.monotonic() + 5
            while started == "STARTING" and time.monotonic() < deadline:
                time.sleep(0.1)
                control("heartbeat")
                started = nav_of(request("/api/state"))["state"]
            assert started == "RUNNING", started
            stopped = await call("stop_navigation")
            assert stopped["status"] == "simulation_locked"
            final = request("/api/state")
            assert nav_of(final)["state"] == "LOCKED"
            assert final["lease"] is None
            assert final["pendingGoal"] is None
            forbidden = await session.call_tool("start_navigation", {})
            assert forbidden.isError
            print("PASS: real MCP stdio -> HTTP -> proposal -> human plan/start -> assistant stop")


if __name__ == "__main__":
    import anyio

    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--token-file", required=True)
    args = parser.parse_args()
    anyio.run(exercise, args.url, args.token_file)
