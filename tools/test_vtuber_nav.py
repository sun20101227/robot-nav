import argparse
import asyncio
import json
from pathlib import Path
import sys
import tempfile


async def check(source, url, token_file):
    sys.path.insert(0, str(source / "src"))
    from loguru import logger
    logger.remove()
    from open_llm_vtuber.mcpp.server_registry import ServerRegistry
    from open_llm_vtuber.mcpp.tool_adapter import ToolAdapter
    from open_llm_vtuber.mcpp.mcp_client import MCPClient
    from open_llm_vtuber.mcpp.tool_manager import ToolManager
    from open_llm_vtuber.mcpp.tool_executor import ToolExecutor

    with tempfile.TemporaryDirectory(prefix="vtuber-nav-smoke-") as temporary:
        config = Path(temporary) / "mcp_servers.json"
        config.write_text(json.dumps({"mcp_servers": {"robot-navigation": {
            "command": sys.executable,
            "args": ["-I", "-B", str(Path(__file__).with_name("nav_mcp.py")),
                     "--url", url, "--token-file", token_file],
        }}}), encoding="utf-8")
        registry = ServerRegistry(config)
        info, formatted = await ToolAdapter(registry).get_server_and_tool_info(["robot-navigation"])
        assert set(formatted) == {"get_navigation_state", "propose_navigation_goal", "stop_navigation"}
        assert set(info) == {"robot-navigation"}
        async with MCPClient(registry) as client:
            executor = ToolExecutor(client, ToolManager(initial_tools_dict=formatted))
            for name, args, expected in (
                ("get_navigation_state", {}, "simulation_state"),
                ("propose_navigation_goal", {"x": 2, "y": 1}, "pending_human_approval"),
                ("stop_navigation", {}, "simulation_locked"),
            ):
                result = await executor.run_single_tool(name, "smoke-" + name, args)
                assert not result[0], result[1]
                assert expected in result[1], result[1]
            rejected = await executor.run_single_tool("start_navigation", "forbidden", {})
            assert rejected[0]
    print("PASS: upstream VTuber registry -> adapter -> executor -> MCP -> real navigation HTTP")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--url", required=True)
    parser.add_argument("--token-file", required=True)
    args = parser.parse_args()
    asyncio.run(check(args.source, args.url, args.token_file))
