"""Generate a standalone Open-LLM-VTuber MCP config; never edit live config.

Token files are referenced by absolute path only, never opened or embedded.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import sys

_SCRIPT = Path(__file__).resolve().with_name("nav_mcp.py")
_SPEC = importlib.util.spec_from_file_location("_robot_nav_client", _SCRIPT.parent.parent / "nav_client.py")
_client = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_client)


def build_config(python, url, token_file, allow_hardware=False):
    """Resolve launch paths independently of the consumer's working directory."""
    _client.parse_url(url)
    # Do not resolve symlinks here: a venv's bin/python is a symlink to the system interpreter, and resolving it
    # would drop the venv's site-packages (where the MCP SDK is installed). Only make the path absolute.
    python = Path(python).expanduser().absolute()
    token_file = Path(token_file).expanduser().resolve()
    return {"mcp_servers": {"robot-navigation": {
        "command": str(python),
        "args": ["-I", "-B", str(_SCRIPT), "--url", url, "--token-file", str(token_file),
                 *(["--allow-hardware"] if allow_hardware else [])],
    }}}


def main(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False, description="Generate a navigation MCP config without reading credentials or changing live config.")
    parser.add_argument("--python", required=True, type=Path, help="Path to the Python executable with the official MCP SDK.")
    parser.add_argument("--url", required=True, help="Trusted service origin: literal loopback HTTP or verified HTTPS.")
    parser.add_argument("--token-file", required=True, type=Path, help="Local assistant token file path, not its contents; need not exist yet.")
    parser.add_argument("--allow-hardware", action="store_true",
                        help="For the real robot's gateway (on the Pi). Still only state, proposals and software stop.")
    parser.add_argument("--output", type=Path, help="Create this new UTF-8 JSON file exclusively; default: stdout.")
    args = parser.parse_args(argv)
    try:
        config = build_config(args.python, args.url, args.token_file, args.allow_hardware)
        # ASCII escapes keep stdout valid JSON even on legacy Windows consoles.
        text = json.dumps(config, ensure_ascii=True, indent=2) + "\n"
        if args.output is None:
            sys.stdout.write(text)
        else:
            output = args.output.expanduser().absolute()
            if output.resolve() == args.token_file.expanduser().resolve():
                raise ValueError
            # 'x' is Python's atomic equivalent of wx/O_EXCL: no truncation,
            # no merging and no overwriting an existing file or symlink.
            with output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
        return 0
    except FileExistsError:
        print("Output already exists; refusing to overwrite it.", file=sys.stderr)
    except _client.NavigationError as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, ValueError, RuntimeError):
        print("Cannot generate configuration; check local paths and choose a new output file distinct from the token file.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
