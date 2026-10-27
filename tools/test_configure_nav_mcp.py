"""Standard-library config generator tests; no SDK or real credentials needed."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("configure_nav_mcp", Path(__file__).resolve().with_name("configure_nav_mcp.py"))
configure = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(configure)


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="导航 配置 ")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.project = self.root / "机器人 项目"
        tools = self.project / "tools"
        tools.mkdir(parents=True)
        source = Path(__file__).resolve().parent
        for filename in ("configure_nav_mcp.py", "nav_mcp.py"):
            shutil.copyfile(source / filename, tools / filename)
        shutil.copyfile(source.parent / "nav_client.py", self.project / "nav_client.py")
        self.generator = tools / "configure_nav_mcp.py"
        self.token = self.root / "助手 密钥.token"  # Deliberately nonexistent.
        self.base_args = ["--python", sys.executable, "--url", "http://127.0.0.1:8766",
                          "--token-file", str(self.token)]

    def run_cli(self, *extra, args=None):
        return subprocess.run([sys.executable, "-I", "-B", str(self.generator),
                               *(self.base_args if args is None else args), *extra],
                              cwd=self.root, capture_output=True, timeout=10)

    def test_stdout_chinese_space_paths_and_isolated_entry(self):
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        config = json.loads(result.stdout)
        self.assertEqual(set(config), {"mcp_servers"})
        self.assertEqual(set(config["mcp_servers"]), {"robot-navigation"})
        server = config["mcp_servers"]["robot-navigation"]
        self.assertEqual(set(server), {"command", "args"})
        self.assertEqual(server["command"], str(Path(sys.executable).absolute()))
        self.assertEqual(server["args"], ["-I", "-B", str(self.project / "tools" / "nav_mcp.py"),
                                         "--url", "http://127.0.0.1:8766", "--token-file", str(self.token)])
        # --help loads the real entry point in -I mode, without needing the SDK.
        launch = subprocess.run([server["command"], *server["args"], "--help"], cwd=self.root,
                                capture_output=True, timeout=10)
        self.assertEqual(launch.returncode, 0, launch.stderr)
        self.assertIn(b"stdio only", launch.stdout)
        self.assertFalse(self.token.exists())

    def test_allow_hardware_is_explicit_and_passed_through(self):
        result = self.run_cli("--allow-hardware")
        self.assertEqual(result.returncode, 0, result.stderr)
        args = json.loads(result.stdout)["mcp_servers"]["robot-navigation"]["args"]
        self.assertEqual(args[-1], "--allow-hardware")
        launch = subprocess.run([sys.executable, *args, "--help"], cwd=self.root, capture_output=True, timeout=10)
        self.assertEqual(launch.returncode, 0, launch.stderr)
        self.assertNotIn("--allow-hardware", json.loads(self.run_cli().stdout)["mcp_servers"]["robot-navigation"]["args"])

    def test_relative_paths_are_resolved(self):
        relative_python = os.path.join("Python 环境", "python.exe")
        relative_token = os.path.join("凭证 目录", "assistant.token")
        args = ["--python", relative_python, "--url", "https://example.org", "--token-file", relative_token]
        result = self.run_cli(args=args)
        self.assertEqual(result.returncode, 0, result.stderr)
        server = json.loads(result.stdout)["mcp_servers"]["robot-navigation"]
        self.assertEqual(server["command"], str((self.root / relative_python).absolute()))
        self.assertEqual(server["args"][-1], str((self.root / relative_token).resolve()))
        self.assertEqual(server["args"][2], str(self.project / "tools" / "nav_mcp.py"))

    def test_venv_python_symlink_is_preserved(self):
        link = self.root / ("python-link.exe" if os.name == "nt" else "python-link")
        try:
            link.symlink_to(Path(sys.executable))
        except (OSError, NotImplementedError):
            self.skipTest("cannot create symlinks here")
        args = ["--python", str(link), "--url", "http://127.0.0.1:8766", "--token-file", str(self.token)]
        result = self.run_cli(args=args)
        self.assertEqual(result.returncode, 0, result.stderr)
        command = json.loads(result.stdout)["mcp_servers"]["robot-navigation"]["command"]
        self.assertEqual(command, str(link.absolute()))
        self.assertNotEqual(command, str(Path(sys.executable).resolve()))

    def test_generation_never_reads_token_or_connects(self):
        self.token.write_text("a" * 64, encoding="ascii")
        with patch.object(Path, "open", side_effect=AssertionError("must not open token")), \
                patch.object(configure._client, "load_token", side_effect=AssertionError("must not load token")), \
                patch.object(configure._client.socket.socket, "connect", side_effect=AssertionError("must not connect")):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(configure.main(self.base_args), 0)
            self.assertNotIn("a" * 64, output.getvalue())
            self.assertEqual(json.loads(output.getvalue())["mcp_servers"]["robot-navigation"]["args"][-1], str(self.token))

    def test_output_created_exclusively_and_not_overwritten(self):
        output = self.root / "新 配置.json"
        result = self.run_cli("--output", str(output))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b"")
        original = output.read_bytes()
        self.assertEqual(json.loads(original), json.loads(self.run_cli().stdout))
        result = self.run_cli("--output", str(output))
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"refusing to overwrite", result.stderr)
        self.assertEqual(result.stdout, b"")
        self.assertEqual(output.read_bytes(), original)

    def test_output_does_not_follow_symlink(self):
        target = self.root / "existing.json"
        target.write_text("preserve", encoding="utf-8")
        link = self.root / "linked.json"
        self.addCleanup(link.unlink, missing_ok=True)
        try:
            link.symlink_to(target)
        except OSError:
            self.skipTest("Symlink creation is unavailable")
        result = self.run_cli("--output", str(link))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(target.read_text(encoding="utf-8"), "preserve")

    def test_output_cannot_create_token_file(self):
        result = self.run_cli("--output", str(self.token))
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.token.exists())
        self.assertEqual(result.stdout, b"")

    def test_invalid_url_and_unwritable_output_fail_without_json(self):
        args = list(self.base_args)
        args[3] = "http://example.org"
        output = self.root / "not-created.json"
        result = self.run_cli("--output", str(output), args=args)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")
        self.assertFalse(output.exists())
        result = self.run_cli("--output", str(self.root / "missing" / "config.json"))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")

    def test_token_value_option_and_missing_arguments_rejected(self):
        result = self.run_cli("--token", "a" * 64)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b"")
        for option in ("--python", "--url", "--token-file"):
            args = list(self.base_args)
            index = args.index(option)
            del args[index:index + 2]
            result = self.run_cli(args=args)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, b"")


if __name__ == "__main__":
    unittest.main()
