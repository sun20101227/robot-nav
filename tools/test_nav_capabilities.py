"""Standard-library capability negotiation and independent client import tests."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest

SPEC = importlib.util.spec_from_file_location("nav_http_tests", Path(__file__).resolve().with_name("test_nav_mcp.py"))
http_tests = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(http_tests)
nav = http_tests.nav


def capabilities():
    return {"apiVersion": "1.0", "mode": "network-simulation", "hardwareEnabled": False,
            "role": "assistant", "operations": ["get_navigation_state", "propose_navigation_goal", "stop_navigation"],
            "units": {"position": "m", "angle": "rad", "duration": "ms"},
            "limits": {"proposalTtlMs": 30000, "controlLeaseMs": 1500}, "requiresHumanApproval": True}


class CapabilityTests(http_tests.Fixture):
    def test_explicit_authenticated_capabilities_endpoint(self):
        self.server.responses = [{"value": capabilities()}]
        answer = self.client.get_capabilities()
        self.assertEqual(answer, capabilities())
        self.assertNotIn(http_tests.TOKEN, json.dumps(answer))
        self.assertEqual(len(self.server.requests), 1)
        method, path, headers, body = self.server.requests[0]
        self.assertEqual((method, path, body), ("GET", "/api/capabilities", b""))
        self.assertEqual(headers["Authorization"], "Bearer " + http_tests.TOKEN)
        self.assertNotIn("X-Robot-Request", headers)

    def test_failed_negotiation_does_not_gate_stop(self):
        for response in ({"status": 429}, {"status": 404}, {"value": {**capabilities(), "role": "operator"}}):
            with self.subTest(response=response):
                self.server.requests.clear()
                self.server.responses = [response, {}]
                with self.assertRaises(nav.NavigationError):
                    self.client.get_capabilities()
                self.assertEqual(self.client.stop_navigation()["status"], "simulation_locked")
                self.assertEqual([(item[0], item[1]) for item in self.server.requests], [
                    ("GET", "/api/capabilities"), ("POST", "/api/assistant/stop")])

    def test_capabilities_reuses_bounded_json_and_redaction(self):
        reflected = capabilities()
        reflected["role"] = http_tests.TOKEN
        raw = json.dumps(reflected).replace(http_tests.TOKEN, "\\u0061" * 64).encode()
        for response in (
            {"raw": raw}, {"status": 302, "headers": {"Location": "http://127.0.0.1:9"}},
            {"raw": b'{"apiVersion":"1.0","apiVersion":"2.0"}'},
            {"headers": {"Content-Type": "text/html"}},
            {"headers": {"Content-Length": str(nav.MAX_RESPONSE + 1)}},
            {"value": http_tests.state()},
        ):
            with self.subTest(response=response):
                self.server.requests.clear()
                self.server.responses = [response]
                with self.assertRaises(nav.NavigationError) as error:
                    self.client.get_capabilities()
                self.assertNotIn(http_tests.TOKEN, str(error.exception))
                self.assertEqual(len(self.server.requests), 1)


class CapabilityValidationTests(unittest.TestCase):
    def test_exact_shape_required_at_all_levels(self):
        for section in (None, "units", "limits"):
            original = capabilities() if section is None else capabilities()[section]
            for key in [*original, "extra"]:
                value = capabilities()
                target = value if section is None else value[section]
                if key == "extra":
                    target[key] = 0
                else:
                    del target[key]
                with self.subTest(section=section, key=key), self.assertRaises(nav.NavigationError):
                    nav.validate_capabilities(value)
        for value in (None, [], "capabilities", True):
            with self.assertRaises(nav.NavigationError):
                nav.validate_capabilities(value)

    def test_values_types_and_assistant_safety_contract(self):
        changes = {
            "apiVersion": [1, True, None, "3.0", "0.1", "1", "1.0.0", "01.0", "1.01", "1.0\n", "1.-1"],
            "mode": ["simulation", "hardware", None, []],
            "hardwareEnabled": [True, 0, None, "false"],
            "role": ["operator", "human", None, []],
            "requiresHumanApproval": [False, 1, "true", None],
            "operations": [None, {}, [], ["get_navigation_state"] * 3,
                           ["get_navigation_state", "propose_navigation_goal", "start_navigation"],
                           ["get_navigation_state", "stop_navigation", {}]],
            "units": [None, [], {"position": "cm", "angle": "rad", "duration": "ms"},
                      {"position": "m", "angle": "deg", "duration": "ms"},
                      {"position": "m", "angle": "rad", "duration": "s"}],
            "limits": [None, [], {"proposalTtlMs": 30000.0, "controlLeaseMs": 1500},
                       {"proposalTtlMs": 30000, "controlLeaseMs": 1500.0},
                       {"proposalTtlMs": True, "controlLeaseMs": 1500},
                       {"proposalTtlMs": 30001, "controlLeaseMs": 1500},
                       {"proposalTtlMs": 30000, "controlLeaseMs": 0}],
        }
        for field, values in changes.items():
            for bad in values:
                value = capabilities()
                value[field] = copy.deepcopy(bad)
                with self.subTest(field=field, bad=bad), self.assertRaises(nav.NavigationError):
                    nav.validate_capabilities(value)

    def test_hardware_needs_explicit_opt_in(self):
        hardware = {**capabilities(), "apiVersion": "2.0", "mode": "hardware", "hardwareEnabled": True}
        with self.assertRaises(nav.NavigationError):
            nav.validate_capabilities(hardware)
        self.assertEqual(nav.validate_capabilities(hardware, allow_hardware=True), hardware)
        for mode, enabled in (("hardware", False), ("network-simulation", True), ("hardware", 1)):
            with self.subTest(mode=mode, enabled=enabled), self.assertRaises(nav.NavigationError):
                nav.validate_capabilities({**hardware, "mode": mode, "hardwareEnabled": enabled}, allow_hardware=True)

    def test_major_one_and_operation_order(self):
        for version in ("1.0", "1.1", "1.123", "2.0"):
            value = capabilities()
            value["apiVersion"] = version
            value["operations"].reverse()
            self.assertEqual(nav.validate_capabilities(value), value)

    def test_normal_import_needs_no_sdk_or_io(self):
        root = Path(__file__).resolve().parents[1]
        code = (
            "import socket, sys; from unittest.mock import patch; "
            "guard = patch('builtins.open', side_effect=AssertionError('credential read')); "
            "network = patch.object(socket.socket, 'connect', side_effect=AssertionError('network')); "
            "guard.start(); network.start(); import nav_client; "
            "assert 'mcp' not in sys.modules; "
            "assert callable(nav_client.NavigationClient); "
            "assert str(nav_client.DEFAULT_TOKEN_FILE) == " + repr(str(root / "web" / ".dual-data" / "assistant.token"))
        )
        result = subprocess.run([sys.executable, "-B", "-S", "-c", code], cwd=root,
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b"")
        self.assertEqual(result.stderr, b"")


if __name__ == "__main__":
    unittest.main()
