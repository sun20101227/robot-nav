"""Standard-library HTTP/validation tests; no MCP dependency or LLM calls."""
import sys
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import nav_client as nav
TOKEN = "a" * 64
BOOT = "11111111-1111-4111-8111-111111111111"
GOAL = "22222222-2222-4222-8222-222222222222"


def state():
    return {"bootId": BOOT, "configRevision": 0, "simulationOnly": True, "hardwareEnabled": False,
            "state": "LOCKED", "reason": "Simulation only", "pose": {"x": 1, "y": 1, "yaw": 0},
            "target": None, "pendingGoal": None}


def pending(target=(2, 3)):
    return {"id": GOAL, "bootId": BOOT, "configRevision": 0,
            "target": list(target), "remainingMs": 30000}


class TestHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass  # Deliberate timeout/disconnect tests should not write tracebacks.


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.handle_request()

    def do_POST(self):
        self.handle_request()

    def handle_request(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.server.requests.append((self.command, self.path, dict(self.headers), body))
        spec = self.server.responses.pop(0) if self.server.responses else {}
        if spec.get("delay"):
            time.sleep(spec["delay"])
        self.send_response(spec.get("status", 200))
        raw = spec.get("raw", json.dumps(spec.get("value", state())).encode("utf-8"))
        headers = {"Content-Type": "application/json", "Content-Length": str(len(raw))}
        headers.update(spec.get("headers", {}))
        for name, value in headers.items():
            if value is not None:
                self.send_header(name, value)
        self.end_headers()
        if spec.get("drip"):
            for byte in raw:
                self.wfile.write(bytes([byte]))
                self.wfile.flush()
                time.sleep(spec["drip"])
        else:
            self.wfile.write(raw)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.token_file = Path(self.directory.name) / "assistant.token"
        self.token_file.write_text(TOKEN, encoding="ascii")
        if os.name == "posix":
            self.token_file.chmod(0o600)
        self.server = TestHTTPServer(("127.0.0.1", 0), Handler)
        self.server.requests = []
        self.server.responses = []
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.client = nav.NavigationClient(f"http://127.0.0.1:{self.server.server_port}", self.token_file)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.directory.cleanup()


class ClientTests(Fixture):
    def test_state_fixed_endpoint_and_bearer(self):
        answer = self.client.get_navigation_state()
        self.assertEqual(answer["navigation"], state())
        method, path, headers, body = self.server.requests[0]
        self.assertEqual((method, path, body), ("GET", "/api/assistant/state", b""))
        self.assertEqual(headers["Authorization"], "Bearer " + TOKEN)
        self.assertNotIn(TOKEN, json.dumps(answer))

    def test_goal_refreshes_revision_and_only_proposes(self):
        proposed = state()
        proposed["pendingGoal"] = pending()
        self.server.responses = [{}, {"value": proposed}]
        answer = self.client.propose_navigation_goal(2, 3)
        self.assertEqual(answer["status"], "pending_human_approval")
        self.assertIn("human", answer["message"])
        self.assertEqual(len(self.server.requests), 2)
        method, path, headers, body = self.server.requests[-1]
        self.assertEqual((method, path), ("POST", "/api/assistant/goal"))
        self.assertEqual(json.loads(body), {"bootId": BOOT, "configRevision": 0, "target": [2, 3]})
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertEqual(headers["X-Robot-Request"], "1")

    def test_stop_has_no_preflight_and_requires_locked(self):
        self.assertEqual(self.client.stop_navigation()["status"], "simulation_locked")
        self.assertEqual(len(self.server.requests), 1)
        self.assertEqual(self.server.requests[0][0:2], ("POST", "/api/assistant/stop"))
        self.assertEqual(json.loads(self.server.requests[0][3]), {})
        moving = state()
        moving["state"] = "RUNNING"
        self.server.responses = [{"value": moving}]
        with self.assertRaisesRegex(nav.NavigationError, "not confirmed"):
            self.client.stop_navigation()

    def test_real_robot_only_with_opt_in_and_honest_messages(self):
        robot = {**state(), "simulationOnly": False, "hardwareEnabled": True}
        self.server.responses = [{"value": robot}]
        with self.assertRaises(nav.NavigationError):
            self.client.stop_navigation()
        client = nav.NavigationClient(f"http://127.0.0.1:{self.server.server_port}", self.token_file, allow_hardware=True)
        self.server.responses = [{"value": robot}]
        answer = client.stop_navigation()
        self.assertEqual(answer["status"], "software_locked")
        self.assertIn("not a physical emergency stop", answer["message"])
        proposed = {**robot, "pendingGoal": pending()}
        self.server.responses = [{"value": robot}, {"value": proposed}]
        answer = client.propose_navigation_goal(2, 3)
        self.assertEqual(answer["status"], "pending_human_approval")
        self.assertIn("start button on the robot", answer["message"])
        self.server.responses = [{"value": robot}]
        self.assertEqual(client.get_navigation_state()["status"], "robot_state")

    def test_bad_coordinates_fail_before_io(self):
        for value in (True, "1", None, [], float("nan"), float("inf"), -1001, 1001, 10 ** 1000):
            with self.subTest(value=type(value)), self.assertRaises(nav.NavigationError):
                self.client.propose_navigation_goal(value, 1)
        self.assertEqual(self.server.requests, [])

    def test_goal_state_failure_does_not_post(self):
        self.server.responses = [{"status": 403, "raw": TOKEN.encode()}]
        with self.assertRaises(nav.NavigationError) as error:
            self.client.propose_navigation_goal(2, 3)
        self.assertNotIn(TOKEN, str(error.exception))
        self.assertEqual(len(self.server.requests), 1)

    def test_goal_requires_matching_fresh_ack(self):
        candidates = []
        for field, value in (("pendingGoal", None), ("bootId", GOAL), ("configRevision", 1)):
            candidate = state()
            candidate["pendingGoal"] = pending()
            candidate[field] = value
            candidates.append(candidate)
        for field, value in (("remainingMs", 0), ("target", [4, 5])):
            candidate = state()
            candidate["pendingGoal"] = pending()
            candidate["pendingGoal"][field] = value
            candidates.append(candidate)
        for candidate in candidates:
            self.server.responses = [{}, {"value": candidate}]
            with self.assertRaises(nav.NavigationError):
                self.client.propose_navigation_goal(2, 3)

    def test_failures_do_not_retry_or_leak(self):
        for status in (201, 204, 301, 302, 307, 308, 400, 401, 403, 409, 422, 500, 503):
            with self.subTest(status=status):
                self.server.requests.clear()
                self.server.responses = [{"status": status, "raw": TOKEN.encode(),
                                          "headers": {"Location": "http://127.0.0.1:9/" + TOKEN}}]
                with self.assertRaises(nav.NavigationError) as error:
                    self.client.stop_navigation()
                self.assertNotIn(TOKEN, str(error.exception))
                self.assertEqual(len(self.server.requests), 1)

    def test_response_limits_types_encoding_and_truncation(self):
        cases = [
            {"headers": {"Content-Type": "text/html"}},
            {"headers": {"Content-Encoding": "gzip"}},
            {"headers": {"Content-Length": str(nav.MAX_RESPONSE + 1)}},
            {"headers": {"Content-Length": "-1"}},
            {"headers": {"Content-Length": "9999"}},
            {"raw": b"a" * (nav.MAX_RESPONSE + 1), "headers": {"Content-Length": None}},
            {"raw": b'{"error":"' + TOKEN.encode() + b'"}'},
            {"raw": b"not-json"},
        ]
        for case in cases:
            with self.subTest(case=list(case)):
                self.server.responses = [case]
                with self.assertRaises(nav.NavigationError) as error:
                    self.client.get_navigation_state()
                self.assertNotIn(TOKEN, str(error.exception))

    def test_reflected_token_rejected_even_json_escaped(self):
        value = state()
        value["reason"] = TOKEN
        raw = json.dumps(value).replace(TOKEN, "\\u0061" * 64).encode()
        self.server.responses = [{"raw": raw}]
        with self.assertRaisesRegex(nav.NavigationError, "Unsafe"):
            self.client.get_navigation_state()

    def test_proxy_environment_cannot_capture_bearer(self):
        env = {name: "http://127.0.0.1:1" for name in (
            "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")}
        env.update(NO_PROXY="", no_proxy="")
        with patch.dict(os.environ, env):
            self.assertEqual(self.client.get_navigation_state()["navigation"], state())

    def test_https_requires_default_certificate_validation_before_bearer(self):
        import ssl
        context = ssl.create_default_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        client = nav.NavigationClient(f"https://127.0.0.1:{self.server.server_port}", self.token_file)
        with patch.object(nav.ssl, "create_default_context") as factory:
            factory.return_value.wrap_socket.side_effect = ssl.SSLCertVerificationError("untrusted")
            with self.assertRaises(nav.NavigationError):
                client.stop_navigation()
            factory.assert_called_once_with()
            self.assertEqual(factory.return_value.wrap_socket.call_args.kwargs, {"server_hostname": "127.0.0.1"})
        self.assertEqual(self.server.requests, [])

    def test_network_exception_is_redacted(self):
        with patch.object(nav, "_connect_socket", side_effect=OSError(TOKEN)):
            with self.assertRaises(nav.NavigationError) as error:
                self.client.stop_navigation()
        self.assertNotIn(TOKEN, str(error.exception))

    def test_header_timeout_and_slow_body_have_total_deadline(self):
        for response in ({"delay": .6}, {"drip": .02}):
            with self.subTest(response=response), patch.object(nav, "TIMEOUT", .15):
                self.server.responses = [response]
                start = time.monotonic()
                with self.assertRaises(nav.NavigationError):
                    self.client.stop_navigation()
                self.assertLess(time.monotonic() - start, .5)

    def test_dns_timeout_cannot_send_late_write(self):
        original_resolver = socket.getaddrinfo

        def slow_resolution(*args, **kwargs):
            time.sleep(.3)
            return original_resolver("127.0.0.1", 9, type=socket.SOCK_STREAM)
        with patch.object(nav, "TIMEOUT", .05), patch.object(nav.socket, "getaddrinfo", side_effect=slow_resolution):
            with self.assertRaises(nav.NavigationError):
                self.client.stop_navigation()
        self.assertEqual(self.server.requests, [])

    def test_token_symlink_and_hardlink_are_rejected(self):
        link = Path(self.directory.name) / "linked-token"
        try:
            os.link(self.token_file, link)
        except OSError:
            self.skipTest("Hard links unavailable on this filesystem")
        with self.assertRaises(nav.NavigationError):
            nav.load_token(link)
        link.unlink()
        try:
            link.symlink_to(self.token_file)
        except OSError:
            return  # Windows may not permit unprivileged symlink creation.
        try:
            with self.assertRaises(nav.NavigationError):
                nav.load_token(link)
        finally:
            link.unlink(missing_ok=True)

    def test_token_is_reloaded_not_cached(self):
        self.client.get_navigation_state()
        self.token_file.write_text("b" * 64, encoding="ascii")
        self.client.get_navigation_state()
        self.assertEqual(self.server.requests[-1][2]["Authorization"], "Bearer " + "b" * 64)


class ValidationTests(unittest.TestCase):
    def test_safe_origins(self):
        for url in ("http://127.0.0.1:8766", "http://[::1]:8766/", "https://example.org", "https://192.168.1.2:443"):
            with self.subTest(url=url):
                nav.parse_url(url)

    def test_unsafe_origins(self):
        urls = ("http://localhost:8766", "http://192.168.1.1", "http://example.org", "file:///tmp/x",
                "http://2130706433", "http://127.1", "http://127.0.0.1@evil.test", "https://host.test/x",
                "https://host.test?x", "https://host.test#x", "https://host.test:", "https://host.test:0",
                "https://host.test:65536", " https://host.test", "https://host.test\n", "https://host.test\\evil",
                "https://a_b.test", "http://[::ffff:127.0.0.1]", "http://127.0.0.1/%2f")
        for url in urls:
            with self.subTest(url=url), self.assertRaises(nav.NavigationError):
                nav.parse_url(url)

    def test_invalid_state_fields(self):
        changes = [("bootId", "wrong"), ("configRevision", True), ("configRevision", -1),
                   ("configRevision", 2 ** 53), ("simulationOnly", 1), ("simulationOnly", False),
                   ("hardwareEnabled", 0), ("hardwareEnabled", True), ("state", "FAILED"), ("state", []),
                   ("reason", "a\n"), ("reason", "a" * 4001), ("pose", {"x": 0, "y": 0, "yaw": float("nan")}),
                   ("pose", {"x": 1001, "y": 0, "yaw": 0}), ("target", [True, 0]), ("target", [0, 1001]),
                   ("pendingGoal", {}), ("pendingGoal", {**pending(), "configRevision": True}),
                   ("pendingGoal", {**pending(), "remainingMs": 30001}), ("extra", "bad")]
        for field, bad in changes:
            value = state()
            value[field] = bad
            with self.subTest(field=field, bad=bad), self.assertRaises(nav.NavigationError):
                nav.validate_state(value)
        for field in state():
            value = state()
            del value[field]
            with self.assertRaises(nav.NavigationError):
                nav.validate_state(value)
        self.assertEqual(nav.validate_state(state()), state())
        unlocalised = {**state(), "pose": None}
        self.assertEqual(nav.validate_state(unlocalised), unlocalised)

    def test_gateway_states_and_hardware_opt_in(self):
        for name in ("ARMED", "NAVIGATING", "MANUAL"):
            value = {**state(), "state": name}
            self.assertEqual(nav.validate_state(value), value)
        robot = {**state(), "simulationOnly": False, "hardwareEnabled": True}
        with self.assertRaises(nav.NavigationError):
            nav.validate_state(robot)
        self.assertEqual(nav.validate_state(robot, allow_hardware=True), robot)
        for sim, hw in ((False, False), (True, True), (0, True), (False, 1)):
            with self.subTest(sim=sim, hw=hw), self.assertRaises(nav.NavigationError):
                nav.validate_state({**state(), "simulationOnly": sim, "hardwareEnabled": hw}, allow_hardware=True)

    def test_json_rejects_duplicates_nonfinite_and_deep_nesting(self):
        for raw in (b'{"x":1,"x":2}', b'NaN', b'Infinity', b'1e9999', b'"\xff"', b'{}{}',
                    b'[' * 30 + b'0' + b']' * 30, b'a' * (nav.MAX_RESPONSE + 1)):
            with self.subTest(raw=raw[:40]), self.assertRaises(nav.NavigationError):
                nav.decode_json(raw)

    def test_token_file_rules_and_redaction(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "token"
            for raw in (TOKEN.encode(), (TOKEN + "\n").encode(), (TOKEN + "\r\n").encode()):
                file.write_bytes(raw)
                if os.name == "posix":
                    file.chmod(0o600)
                self.assertEqual(nav.load_token(file), TOKEN)
            for raw in (b"", (TOKEN + "\n\n").encode(), b" " + TOKEN.encode(), b"x" * 129,
                        b"not-a-token", (TOKEN + "\r\nInjected: yes").encode()):
                file.write_bytes(raw)
                with self.assertRaises(nav.NavigationError) as error:
                    nav.load_token(file)
                self.assertNotIn(TOKEN, str(error.exception))
            for path in (directory, Path(directory) / "missing", "https://example.org/token", "\\\\server\\share\\token"):
                with self.assertRaises(nav.NavigationError):
                    nav.load_token(path)


if __name__ == "__main__":
    unittest.main()
