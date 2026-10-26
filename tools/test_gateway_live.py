"""Live check: real MCP stdio (nav_mcp.py) -> ROS 2 operator gateway (contract v2) in simulation.

Needs `ros2 launch yachiyo_bringup sim.launch.py operator:=true` running and reachable from here.
Credential files are read, never printed. No model calls: this drives the three MCP tools directly.

  python -I -B tools/test_gateway_live.py [--url http://127.0.0.1:18766] --access-file <sim access.json> --token-file <sim assistant.token>
"""
import argparse
import base64
import json
import math
from pathlib import Path
import sys
import time
import urllib.error
import urllib.request



def blocked_point(m):
    """Centre of a lethal cell (100) of the page's grid, or None."""
    if "cells" not in m:
        return None
    cells, w, res = base64.b64decode(m["cells"]), m["width"], m["resolution"]
    ox, oy, oyaw = m["origin"]
    for i, v in enumerate(cells):
        if v == 100:
            gx, gy = (i % w + 0.5) * res, (i // w + 0.5) * res
            return [round(ox + gx * math.cos(oyaw) - gy * math.sin(oyaw), 2),
                    round(oy + gx * math.sin(oyaw) + gy * math.cos(oyaw), 2)]
    return None


async def exercise(url, access_file, token_file):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    controller = json.loads(Path(access_file).read_text(encoding="utf-8"))["controller"]
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(route, body=None):
        headers = {"Authorization": "Bearer " + controller, "Accept": "application/json"}
        if body is not None:
            headers.update({"Content-Type": "application/json", "X-Robot-Request": "1"})
        req = urllib.request.Request(url + route, headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
        try:
            with opener.open(req, timeout=5) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            raise AssertionError(f"{route} -> {e.code} {json.loads(e.read() or b'{}').get('error', '')}") from None

    params = StdioServerParameters(command=sys.executable, args=[
        "-I", "-B", str(Path(__file__).with_name("nav_mcp.py")), "--url", url, "--token-file", token_file])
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
            nav = initial["navigation"]
            assert initial["status"] == "simulation_state" and nav["hardwareEnabled"] is False
            assert nav["state"] == "LOCKED", nav["state"]
            print("PASS state via MCP: LOCKED, simulation")

            blocked = blocked_point(request("/api/map"))
            assert blocked, "no obstacle in the grid yet"
            refused = await session.call_tool("propose_navigation_goal", {"x": blocked[0], "y": blocked[1]})
            assert refused.isError, refused
            assert request("/api/state")["pendingGoal"] is None
            print(f"PASS proposal inside an obstacle {blocked} refused")

            pose = nav["pose"]
            x, y = round(pose["x"] + math.cos(pose["yaw"]), 2), round(pose["y"] + math.sin(pose["yaw"]), 2)
            proposed = await call("propose_navigation_goal", {"x": x, "y": y})
            assert proposed["status"] == "pending_human_approval"
            assert proposed["navigation"]["state"] == "LOCKED", "a proposal moves nothing"
            goal_id = proposed["navigation"]["pendingGoal"]["id"]
            print(f"PASS proposal ({x}, {y}) pending human approval, car still LOCKED")

            lease = request("/api/lease", {"owner": "联测-人工"})
            sequence = 0

            def control(action, args=None):
                nonlocal sequence
                sequence += 1
                return request("/api/control", {"bootId": lease["bootId"], "leaseId": lease["leaseId"],
                                                "sequence": sequence, "action": action, "args": args or []})

            def hold(seconds):
                end = time.monotonic() + seconds
                while time.monotonic() < end:
                    control("heartbeat")
                    time.sleep(0.1)

            control("clearFaults")
            hold(0.8)
            adopted = control("acceptGoal", [goal_id])
            assert adopted["nav"]["target"] == [x, y] and adopted["pendingGoal"] is None
            control("start")
            hold(0.8)
            state = request("/api/state")["nav"]
            assert state["mcuState"] == "ARMED" and state["state"] == "ARMED", state["state"]
            print("PASS human adopted, slid to start: ARMED, waiting for the button on the car")

            request("/api/sim", {"name": "pressStart"})
            deadline = time.monotonic() + 10
            while request("/api/state")["nav"]["state"] != "NAVIGATING" and time.monotonic() < deadline:
                hold(0.2)
            during = await call("get_navigation_state")
            assert during["navigation"]["state"] == "NAVIGATING", during["navigation"]["state"]
            hold(1.5)
            print("PASS button pressed: Nav2 navigating; the assistant sees NAVIGATING")

            stopped = await call("stop_navigation")
            assert stopped["status"] == "simulation_locked", stopped
            final = request("/api/state")
            assert final["nav"]["state"] == "LOCKED" and final["lease"] is None and final["pendingGoal"] is None
            assert final["nav"]["navState"] != "NAVIGATING"
            print("PASS assistant stop: LOCKED, lease dropped, Nav2 goal cancelled")

            forbidden = await session.call_tool("start_navigation", {})
            assert forbidden.isError
            print("PASS unknown tool start_navigation refused")
            print("PASS: MCP stdio -> gateway v2 -> proposal -> human adopt/slide/button -> assistant stop")


if __name__ == "__main__":
    import anyio

    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8766")
    parser.add_argument("--access-file", required=True)
    parser.add_argument("--token-file", required=True)
    args = parser.parse_args()
    anyio.run(exercise, args.url, args.access_file, args.token_file)
