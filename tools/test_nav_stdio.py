"""Official MCP SDK client integration tests; skipped when the SDK is unavailable.

No LLM, hardware, downloader or VTuber startup is involved. A local fake HTTP
service and a subprocess of nav_mcp.py exercise real stdio protocol framing.
"""
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

SPEC = importlib.util.spec_from_file_location("nav_http_tests", Path(__file__).resolve().with_name("test_nav_mcp.py"))
http_tests = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(http_tests)
try:
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    SDK_AVAILABLE = True
except ImportError:
    SDK_AVAILABLE = False


@unittest.skipUnless(SDK_AVAILABLE, "Official MCP SDK is not installed in this Python environment")
class StdioTests(http_tests.Fixture):
    def run_session(self, check, script=None):
        script = script or Path(__file__).resolve().with_name("nav_mcp.py")
        params = StdioServerParameters(command=sys.executable, args=[
            "-I", "-B", str(script),
            "--url", f"http://127.0.0.1:{self.server.server_port}", "--token-file", str(self.token_file)])

        async def run():
            with anyio.fail_after(20):
                async with stdio_client(params) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        await check(session)
        anyio.run(run)

    def test_discovery_and_three_tools_over_stdio(self):
        proposed = http_tests.state()
        proposed["pendingGoal"] = http_tests.pending()
        self.server.responses = [{}, {}, {"value": proposed}, {}]

        async def check(session):
            tools = (await session.list_tools()).tools
            self.assertEqual({tool.name for tool in tools}, {
                "get_navigation_state", "propose_navigation_goal", "stop_navigation"})
            for tool in tools:
                schema = tool.inputSchema
                self.assertEqual(set(schema.get("properties", {})),
                                 {"x", "y"} if tool.name == "propose_navigation_goal" else set())
                self.assertFalse(schema.get("additionalProperties", True))
            for name, args, status in (
                ("get_navigation_state", {}, "simulation_state"),
                ("propose_navigation_goal", {"x": 2, "y": 3}, "pending_human_approval"),
                ("stop_navigation", {}, "simulation_locked"),
            ):
                result = await session.call_tool(name, args)
                self.assertFalse(result.isError)
                text = "\n".join(content.text for content in result.content if content.type == "text")
                self.assertIn(status, text)
                self.assertNotIn(http_tests.TOKEN, text)
        self.run_session(check)
        self.assertEqual([(item[0], item[1]) for item in self.server.requests], [
            ("GET", "/api/assistant/state"), ("GET", "/api/assistant/state"),
            ("POST", "/api/assistant/goal"), ("POST", "/api/assistant/stop")])

    def test_argument_boundary_rejects_extra_and_invalid_coordinates(self):
        async def check(session):
            for name, args in (
                ("get_navigation_state", {"url": "https://example.org"}),
                ("stop_navigation", {"action": "start"}),
                ("stop_navigation", {"path": "/api/control"}),
                ("stop_navigation", {"token": "not-a-token"}),
                ("propose_navigation_goal", {"x": True, "y": 1}),
                ("propose_navigation_goal", {"x": "1", "y": 1}),
                ("propose_navigation_goal", {"x": 1001, "y": 1}),
                ("propose_navigation_goal", {"x": 1}),
                ("propose_navigation_goal", {"x": 1, "y": 2, "url": "https://example.org"}),
                ("start_navigation", {}),
                ("get_capabilities", {}),
            ):
                result = await session.call_tool(name, args)
                self.assertTrue(result.isError, (name, args))
        self.run_session(check)
        self.assertEqual(self.server.requests, [])

    def test_stop_failure_is_error_not_success(self):
        self.server.responses = [{"status": 503, "raw": http_tests.TOKEN.encode()}]

        async def check(session):
            result = await session.call_tool("stop_navigation", {})
            self.assertTrue(result.isError)
            text = "\n".join(content.text for content in result.content if content.type == "text")
            self.assertNotIn("simulation_locked", text)
            self.assertNotIn(http_tests.TOKEN, text)
            self.assertIn("unconfirmed", text)
        self.run_session(check)

    def test_chinese_space_path_over_isolated_stdio(self):
        project = Path(self.directory.name) / "机器人 项目"
        tools = project / "工具 目录"
        tools.mkdir(parents=True)
        source = Path(__file__).resolve().parent
        shutil.copyfile(source / "nav_mcp.py", tools / "nav_mcp.py")
        shutil.copyfile(source.parent / "nav_client.py", project / "nav_client.py")

        async def check(session):
            self.assertEqual(len((await session.list_tools()).tools), 3)
            result = await session.call_tool("stop_navigation", {})
            self.assertFalse(result.isError)
        self.run_session(check, script=tools / "nav_mcp.py")
        self.assertEqual([(item[0], item[1]) for item in self.server.requests], [
            ("POST", "/api/assistant/stop")])


class ImportTests(unittest.TestCase):
    def test_import_has_no_sdk_credential_or_io_side_effects(self):
        script = str(Path(__file__).resolve().with_name("nav_mcp.py"))
        code = (
            "import importlib.util, sys; "
            f"s=importlib.util.spec_from_file_location('nav_mcp', {script!r}); "
            "m=importlib.util.module_from_spec(s); s.loader.exec_module(m); "
            "assert 'mcp' not in sys.modules; assert callable(m.create_server); "
            "assert not hasattr(m, 'NavigationClient'); assert not hasattr(m, 'load_token')"
        )
        result = subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b"")
        self.assertEqual(result.stderr, b"")


if __name__ == "__main__":
    unittest.main()
