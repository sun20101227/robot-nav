"""Restricted navigation MCP server (official SDK, stdio only); simulation unless --allow-hardware.

Importing this module never reads credentials, opens a network connection or imports
MCP. create_server(client) is available to SDK test clients; main() owns the CLI.
The independent HTTP API lives in nav_client, not in this entry point.
"""
from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
import sys

# Isolated Python (-I) omits the script directory from sys.path. Load only the
# trusted sibling client by absolute path, not a similarly named module on PATH.
_CLIENT_PATH = Path(__file__).resolve().parents[1] / "nav_client.py"
_SPEC = importlib.util.spec_from_file_location("_robot_nav_client", _CLIENT_PATH)
_client = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_client)


def create_server(client=None):
    """Build the official SDK server without starting it. MCP is an optional import."""
    from mcp.server.fastmcp import FastMCP
    from mcp.server.fastmcp.exceptions import ToolError
    from mcp.types import ToolAnnotations
    from pydantic import Field, StrictFloat
    from typing import Annotated

    class RestrictedFastMCP(FastMCP):
        # The SDK owns protocol dispatch and error framing. Reject unknown input
        # fields before its argument conversion (Pydantic may otherwise ignore them).
        async def call_tool(self, name, arguments):
            allowed = {"get_navigation_state": set(), "propose_navigation_goal": {"x", "y"},
                       "stop_navigation": set()}
            if name not in allowed or not _client.exact(arguments if arguments is not None else {}, allowed[name]):
                raise ToolError("Unknown navigation tool or unexpected/missing arguments.")
            return await super().call_tool(name, arguments)

        async def list_tools(self):
            tools = await super().list_tools()
            for tool in tools:
                tool.inputSchema["additionalProperties"] = False
            return tools

    client = client if client is not None else _client.NavigationClient()
    server = RestrictedFastMCP("robot-navigation", instructions=(
        "Restricted navigation. Exactly three tools: read state, propose a goal for human adoption, and "
        "request software stop. Never claim proposals move a robot, never unlock/start, and never claim a "
        "failed stop succeeded. Starting always needs a person: adopt the goal, slide to start and press "
        "the button on the robot. The software stop is not a physical emergency stop."))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False))
    def get_navigation_state() -> dict:
        """Read validated navigation state; no movement or control permission is granted."""
        return client.get_navigation_state()

    # Define annotations explicitly: local Annotated/Field names must be resolvable
    # by the SDK even with postponed annotations and without module-level imports.
    def propose_navigation_goal(x, y) -> dict:
        """Propose metre coordinates for HUMAN adoption only. Never moves, plans or unlocks the robot."""
        return client.propose_navigation_goal(x, y)

    coordinate = Annotated[StrictFloat, Field(ge=-_client.COORDINATE_LIMIT, le=_client.COORDINATE_LIMIT, allow_inf_nan=False)]
    propose_navigation_goal.__annotations__.update(x=coordinate, y=coordinate)
    server.tool(annotations=ToolAnnotations(destructiveHint=False, openWorldHint=False))(propose_navigation_goal)

    @server.tool(annotations=ToolAnnotations(destructiveHint=True, openWorldHint=False))
    def stop_navigation() -> dict:
        """Request software lock-stop. Failure means stop is NOT confirmed; not a physical e-stop."""
        return client.stop_navigation()

    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description="Restricted navigation MCP server; stdio only.")
    parser.add_argument("--url", default=_client.DEFAULT_URL, help="Trusted service origin (default: loopback port 8766).")
    parser.add_argument("--token-file", type=Path, default=_client.DEFAULT_TOKEN_FILE, help="Local assistant token file; never an inline token.")
    parser.add_argument("--allow-hardware", action="store_true",
                        help="Accept a real-robot gateway (contract v2). Still only state, proposals and software stop.")
    args = parser.parse_args(argv)
    try:
        client = _client.NavigationClient(args.url, args.token_file, args.allow_hardware)
        _client.load_token(args.token_file)
        server = create_server(client)
        server.run(transport="stdio")
        return 0
    except ImportError:
        print("Official MCP SDK unavailable; install requirements-nav-mcp.txt in the dedicated environment.", file=sys.stderr)
        return 2
    except _client.NavigationError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception:
        print("Navigation MCP server failed; inspect the trusted local configuration.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
