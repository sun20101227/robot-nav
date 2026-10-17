"""Standard-library tests: fake HTTP, temporary proc/sys files, no hardware/network."""

import contextlib
import copy
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import Mock, patch
import uuid

import m10_client as client


TOKEN = "a" * 64
BOOT = "826b0757-c381-4f99-8585-135e1883c774"


def view(node_id="M10-01"):
    return {"bootId": BOOT, "nodeId": node_id, "role": client.ROLES[node_id],
            "label": client.ROLE_LABELS[client.ROLES[node_id]], "enabled": True,
            "simulationOnly": True, "state": "LOCKED", "reason": "服务启动未授权",
            "pose": {"x": 1.0, "y": 2.0, "yaw": 0.0}, "target": [3.0, 4.0],
            "sensors": [{"id": sensor, "distanceM": 0.4, "valid": True, "ageMs": 0}
                        for sensor in client.SENSOR_LABELS], "configRevision": 0}


def ack(node_id="M10-01"):
    return {"accepted": True, "nodeId": node_id, "simulationOnly": True}


class FakeTransport:
    def __init__(self, node_id="M10-01"):
        self.calls = []
        self.node_id = node_id
        self.report_error = None
        self.view_error = None
        self.projection = view(node_id)

    def request(self, method, path, payload=None):
        self.calls.append((method, path, copy.deepcopy(payload)))
        if method == "POST":
            if self.report_error:
                raise self.report_error
            return ack(self.node_id)
        if self.view_error:
            raise self.view_error
        return copy.deepcopy(self.projection)


class FakeResponse:
    def __init__(self, body=None, status=200, headers=None):
        self.body = json.dumps(ack()).encode() if body is None else body
        self.status = status
        self.headers = {"Content-Type": "application/json", "Content-Length": str(len(self.body))}
        if headers:
            self.headers.update(headers)
        self.offset = 0
        self.read_count = 0
        self.closed = False

    def close(self):
        self.closed = True

    def getheader(self, key, default=None):
        return self.headers.get(key, default)

    def read1(self, count):
        self.read_count += 1
        result = self.body[self.offset:self.offset + count]
        self.offset += len(result)
        return result


class EndpointTests(unittest.TestCase):
    def test_literal_loopback_and_private(self):
        self.assertEqual(client.parse_server("http://127.0.0.1:8766"), client.Endpoint("http", "127.0.0.1", 8766))
        for host in ("10.0.0.1", "172.16.0.1", "172.31.255.254", "192.168.50.1"):
            self.assertEqual(client.parse_server("https://" + host).port, 443)
            self.assertEqual(client.parse_server("http://" + host, True).port, 80)

    def test_private_cleartext_requires_flag(self):
        with self.assertRaises(client.ValidationError):
            client.parse_server("http://192.168.50.1:8766")

    def test_rejects_unsafe_origins(self):
        values = ["http://8.8.8.8", "https://example.com", "http://localhost", "http://0.0.0.0",
                  "http://169.254.169.254", "http://100.64.0.1", "http://192.0.0.1", "http://224.0.0.1",
                  "http://172.32.0.1", "http://127.1", "http://2130706433", "http://0x7f000001",
                  "http://127.000.0.1", "http://[::1]", "ftp://127.0.0.1", "http://127.0.0.1:0",
                  "http://127.0.0.1:65536", "http://127.0.0.1:", "http://127.0.0.1:+80",
                  "http://127.0.0.1:080", "http://127.0.0.1/api", "http://127.0.0.1?",
                  "http://127.0.0.1#", "http://127.0.0.1?token=x", "http://u:p@127.0.0.1",
                  "http://127.0.0.1\\@8.8.8.8", "http://127.0.0.1\n", "http://%31%32%37.0.0.1"]
        for value in values:
            with self.subTest(value=value), self.assertRaises(client.ValidationError):
                client.parse_server(value, True)

    def test_finite_interval(self):
        self.assertEqual(client.interval_value("1"), 1)
        self.assertEqual(client.interval_value("1.5"), 1.5)
        for raw in ("0", "0.99", "-1", "nan", "inf", "1e400", "3601", "garbage"):
            with self.subTest(raw=raw), self.assertRaises(Exception):
                client.interval_value(raw)

    def test_cli_node_choices(self):
        for node in client.ROLES:
            options = client.parser().parse_args(["--server", "http://127.0.0.1", "--node-id", node,
                                                 "--token-file", "not-read-in-parser", "--once"])
            self.assertEqual(options.node_id, node)
            self.assertEqual(options.interval, 1)
            self.assertTrue(options.once)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            client.parser().parse_args(["--server", "http://127.0.0.1", "--node-id", "M10-09", "--token-file", "x"])


class TokenTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "node.token"

    def write(self, data):
        self.path.write_bytes(data)
        self.path.chmod(stat.S_IRUSR | stat.S_IWUSR)

    def test_valid_token_with_optional_newline(self):
        for ending in (b"", b"\n", b"\r\n"):
            self.write(TOKEN.encode() + ending)
            self.assertEqual(client.load_token(self.path), TOKEN)

    def test_bad_content_is_rejected_without_echo(self):
        for raw in (b"", b" ", b"x" * 64, TOKEN.upper().encode(), TOKEN.encode() + b"\n\n",
                    b" " + TOKEN.encode(), TOKEN.encode() + b"\r\nX: injected", b"\xef\xbb\xbf" + TOKEN.encode(),
                    b"a" * 10000, b"{\"M10-01\":\"" + TOKEN.encode() + b"\"}"):
            self.write(raw)
            with self.subTest(raw_length=len(raw)), self.assertRaises(client.ValidationError) as caught:
                client.load_token(self.path)
            self.assertNotIn(TOKEN, str(caught.exception))

    def test_missing_or_directory(self):
        for path in (self.path, self.directory.name):
            with self.assertRaises(client.ValidationError):
                client.load_token(path)

    @unittest.skipUnless(os.name == "posix", "POSIX owner/mode checks; Windows ACL must be verified at deployment")
    def test_world_readable_token_rejected(self):
        self.write(TOKEN.encode())
        self.path.chmod(0o644)
        with self.assertRaises(client.ValidationError):
            client.load_token(self.path)

    def test_symlink_and_hardlink_rejected(self):
        self.write(TOKEN.encode())
        link = Path(self.directory.name) / "link"
        try:
            os.link(self.path, link)
        except OSError:
            self.skipTest("Filesystem does not permit hard links")
        with self.assertRaises(client.ValidationError):
            client.load_token(self.path)
        link.unlink()
        try:
            link.symlink_to(self.path)
        except OSError:
            return  # Windows without symlink privilege still exercised hard-link rejection.
        with self.assertRaises(client.ValidationError):
            client.load_token(link)


class SchemaTests(unittest.TestCase):
    def test_valid_projection_all_roles(self):
        for node in client.ROLES:
            self.assertEqual(client.validate_view(view(node), node)["nodeId"], node)

    def test_invalid_projection_scalar_fields(self):
        changes = [("bootId", "not-a-uuid"), ("nodeId", "M10-02"), ("role", "mission"),
                   ("enabled", 1), ("simulationOnly", False), ("simulationOnly", 1), ("state", "FLYING"),
                   ("state", []), ("label", "x" * 41), ("label", "\x1b[2J"), ("label", "fake\nline"),
                   ("reason", "‮unsafe"), ("reason", "\ud800"), ("reason", " "),
                   ("reason", "x" * 4001), ("configRevision", True), ("configRevision", -1),
                   ("configRevision", 1.0), ("configRevision", 2 ** 53), ("role", {}), ("target", [0, True])]
        for key, value in changes:
            invalid = view()
            invalid[key] = value
            with self.subTest(key=key, value=repr(value)), self.assertRaises(client.ValidationError):
                client.validate_view(invalid, "M10-01")

    def test_exact_keys_at_every_level(self):
        for location in ((), ("pose",), ("sensors", 0)):
            for action in ("missing", "extra"):
                invalid = view()
                target = invalid
                for key in location:
                    target = target[key]
                if action == "extra":
                    target["token"] = TOKEN
                else:
                    del target[next(iter(target))]
                with self.subTest(location=location, action=action), self.assertRaises(client.ValidationError):
                    client.validate_view(invalid, "M10-01")

    def test_numbers_strictly_finite(self):
        for bad in (True, None, "2", float("nan"), float("inf"), -float("inf"), 10 ** 500):
            invalid = view()
            invalid["pose"]["x"] = bad
            with self.subTest(bad=repr(bad)), self.assertRaises(client.ValidationError):
                client.validate_view(invalid, "M10-01")
        self.assertFalse(client.finite(True))

    def test_sensor_ids_lengths_and_types(self):
        invalid_values = [None, {}, [], view()["sensors"] * 2]
        for sensors in invalid_values:
            invalid = view()
            invalid["sensors"] = sensors
            with self.assertRaises(client.ValidationError):
                client.validate_view(invalid, "M10-01")
        for key, bad in (("id", "rear"), ("id", "left"), ("id", []), ("distanceM", -1),
                         ("distanceM", float("nan")), ("valid", 1), ("ageMs", -1), ("ageMs", False)):
            invalid = view()
            invalid["sensors"][0][key] = bad
            with self.subTest(key=key), self.assertRaises(client.ValidationError):
                client.validate_view(invalid, "M10-01")

    def test_null_target_and_bounded_ack(self):
        valid = view()
        valid["target"] = None
        client.validate_view(valid, "M10-01")
        client.validate_ack(ack(), "M10-01")
        for value in ({}, None, dict(ack(), accepted=1), ack("M10-02"), dict(ack(), token=TOKEN)):
            with self.assertRaises(client.ValidationError):
                client.validate_ack(value, "M10-01")

    def test_json_rejects_duplicates_nonfinite_utf8_size_depth(self):
        invalid = [b'{"a":1,"a":2}', b'{"a": NaN}', b'{"a": Infinity}', b'{"a": 1e400}',
                   b'"\xff"', b'{}{}', b' ' * (client.MAX_RESPONSE + 1), b'[' * 30 + b'0' + b']' * 30,
                   b'[' * 2000 + b'0' + b']' * 2000]
        for raw in invalid:
            with self.subTest(length=len(raw)), self.assertRaises(client.ValidationError):
                client.decode_json(raw)
        self.assertEqual(client.decode_json(b'{"a": [1, null]}'), {"a": [1, None]})

    def test_metrics_contract_bounds(self):
        for temperature in (None, -50, 200):
            for memory in (None, 0, 1e7):
                client.validate_metrics({"cpuTempC": temperature, "freeMemoryMb": memory})
        for key, bad in (("cpuTempC", -50.01), ("cpuTempC", 200.01), ("freeMemoryMb", -1),
                         ("freeMemoryMb", 1e7 + 1), ("cpuTempC", False), ("freeMemoryMb", float("nan"))):
            metrics = {"cpuTempC": None, "freeMemoryMb": None}
            metrics[key] = bad
            with self.assertRaises(client.ValidationError):
                client.validate_metrics(metrics)
        with self.assertRaises(client.ValidationError):
            client.validate_metrics({"cpuTempC": 20, "freeMemMb": 100})


class SamplingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.proc = Path(self.directory.name) / "proc"
        self.thermal = Path(self.directory.name) / "thermal"
        self.proc.mkdir()
        self.thermal.mkdir()
        self.sampler = client.LinuxSampler(self.proc, self.thermal, platform="linux")

    def zone(self, number, label, temperature):
        path = self.thermal / ("thermal_zone" + str(number))
        path.mkdir()
        (path / "type").write_text(label, encoding="ascii")
        (path / "temp").write_text(temperature, encoding="ascii")

    def test_real_linux_file_units(self):
        (self.proc / "uptime").write_text("12345.67 24689.01\n", encoding="ascii")
        (self.proc / "meminfo").write_text("MemTotal: 819200 kB\nMemFree: 120 kB\nMemAvailable: 204800 kB\n", encoding="ascii")
        self.zone(0, "gpu_thermal", "87000")
        self.zone(1, "cpu_thermal", "42500")
        sampled = self.sampler.sample()
        self.assertEqual(sampled, client.Sample(12345.67, 42.5, 200.0))
        self.assertEqual(set(sampled.metrics()), {"cpuTempC", "freeMemoryMb"})

    def test_missing_is_null_not_fabricated(self):
        self.assertEqual(self.sampler.sample(), client.Sample(None, None, None))
        (self.proc / "meminfo").write_text("MemTotal: 1024 kB\nMemFree: 512 kB\n", encoding="ascii")
        self.zone(0, "battery", "50000")
        self.assertIsNone(self.sampler.sample().free_memory_mb)
        self.assertIsNone(self.sampler.sample().cpu_temp_c)

    def test_non_linux_never_claims_proc_is_real(self):
        self.assertEqual(client.LinuxSampler(self.proc, self.thermal, platform="win32").sample(),
                         client.Sample(None, None, None))

    def test_malformed_data_never_nonfinite(self):
        for uptime in ("NaN 1", "inf 1", "-1 1", "10000000001 1", "bad", "1" * 201):
            (self.proc / "uptime").write_text(uptime, encoding="ascii")
            self.assertIsNone(self.sampler.sample().uptime_s)
        (self.proc / "meminfo").write_text("MemAvailable: 10 kB\nMemAvailable: 20 kB\n", encoding="ascii")
        self.assertIsNone(self.sampler.sample().free_memory_mb)
        self.zone(0, "cpu-thermal", "NaN")
        self.assertIsNone(self.sampler.sample().cpu_temp_c)
        (self.thermal / "thermal_zone0" / "temp").write_text("250000", encoding="ascii")
        self.assertIsNone(self.sampler.sample().cpu_temp_c)

    def test_x86_cpu_zone(self):
        self.zone(0, "x86_pkg_temp", "55000")
        self.assertEqual(self.sampler.sample().cpu_temp_c, 55)


class TransportTests(unittest.TestCase):
    def transport(self):
        return client.HttpTransport(client.parse_server("http://127.0.0.1:8766"), TOKEN)

    def execute(self, response, method="GET", path="/api/node/view", payload=None):
        connection = Mock()
        connection.getresponse.return_value = response
        with patch.object(client.http.client, "HTTPConnection", return_value=connection) as constructor:
            result = self.transport().request(method, path, payload)
        return result, connection, constructor

    def test_headers_direct_host_and_timeout(self):
        node = client.NodeClient("M10-01", FakeTransport(), sampler=Mock(sample=lambda: client.Sample(10, None, None)))
        fake = node.transport
        node.cycle()
        report = fake.calls[1][2]
        result, connection, constructor = self.execute(FakeResponse(), "POST", "/api/node/report", report)
        self.assertEqual(result, ack())
        constructor.assert_called_once_with("127.0.0.1", 8766, timeout=2.0)
        arguments = connection.request.call_args
        self.assertEqual(arguments.args, ("POST", "/api/node/report"))
        headers = arguments.kwargs["headers"]
        self.assertEqual(headers["Authorization"], "Bearer " + TOKEN)
        self.assertEqual(headers["X-Robot-Request"], "1")
        self.assertEqual(headers["Content-Type"], "application/json")
        self.assertNotIn(TOKEN, arguments.kwargs["body"].decode())
        connection.close.assert_called_once()

    def test_cannot_request_control_routes(self):
        for method, path in (("POST", "/api/control"), ("POST", "/api/lease"), ("GET", "/api/state"),
                             ("GET", "/api/logs"), ("PUT", "/api/nodes"), ("GET", "http://8.8.8.8")):
            with self.assertRaises(client.ValidationError):
                self.transport().request(method, path)

    def test_redirect_never_followed_or_body_read(self):
        for status in (301, 302, 303, 307, 308):
            response = FakeResponse(status=status, headers={"Location": "http://8.8.8.8/"})
            with patch.object(client.http.client, "HTTPConnection") as constructor:
                constructor.return_value.getresponse.return_value = response
                with self.assertRaises(client.ClientError):
                    self.transport().request("GET", "/api/node/view")
                self.assertEqual(constructor.call_count, 1)
                self.assertEqual(response.read_count, 0)
                self.assertTrue(response.closed)
                constructor.return_value.close.assert_called_once()

    def test_error_body_or_transport_error_never_leaks_secret(self):
        response = FakeResponse(body=TOKEN.encode(), status=403)
        with patch.object(client.http.client, "HTTPConnection") as constructor:
            constructor.return_value.getresponse.return_value = response
            with self.assertRaises(client.ClientError) as error:
                self.transport().request("GET", "/api/node/view")
            self.assertNotIn(TOKEN, str(error.exception))
            self.assertEqual(response.read_count, 0)
            constructor.return_value.request.side_effect = OSError(TOKEN)
            with self.assertRaises(client.ClientError) as error:
                self.transport().request("GET", "/api/node/view")
            self.assertNotIn(TOKEN, str(error.exception))

    def test_response_limits_encoding_and_truncation(self):
        responses = [FakeResponse(headers={"Content-Length": str(client.MAX_RESPONSE + 1)}),
                     FakeResponse(headers={"Content-Length": "-1"}),
                     FakeResponse(headers={"Content-Length": "2, 3"}),
                     FakeResponse(headers={"Content-Length": "500"}),
                     FakeResponse(headers={"Content-Encoding": "gzip"}),
                     FakeResponse(headers={"Content-Type": "text/html"}),
                     FakeResponse(body=b"a" * (client.MAX_RESPONSE + 1), headers={"Content-Length": None})]
        for response in responses:
            with self.subTest(headers=response.headers), self.assertRaises(client.ValidationError):
                self.execute(response)

    def test_body_deadline(self):
        with patch.object(client.time, "monotonic", side_effect=[0.0, 3.0]), self.assertRaises(client.ClientError):
            self.execute(FakeResponse())

    def test_https_standard_verification_even_allow_insecure(self):
        transport = client.HttpTransport(client.parse_server("https://192.168.50.1:8766", True), TOKEN)
        context = client.ssl.create_default_context()
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, client.ssl.CERT_REQUIRED)
        with patch.object(client.ssl, "create_default_context", return_value=context) as context_factory, \
                patch.object(client.http.client, "HTTPSConnection") as constructor:
            constructor.return_value.getresponse.return_value = FakeResponse()
            transport.request("GET", "/api/node/view")
            context_factory.assert_called_once_with()
            self.assertIs(constructor.call_args.kwargs["context"], context)
            self.assertEqual(constructor.call_args.kwargs["timeout"], 2.0)


class ClientTests(unittest.TestCase):
    def node(self, node_id="M10-01", sample=None):
        sample = client.Sample(100, 42, 256) if sample is None else sample
        return client.NodeClient(node_id, FakeTransport(node_id), sampler=Mock(sample=lambda: sample))

    def test_report_sequence_session_and_contract(self):
        node = self.node()
        first_session = node.session
        self.assertEqual(uuid.UUID(first_session).version, 4)
        self.assertNotEqual(self.node().session, first_session)
        for _ in range(3):
            self.assertTrue(node.cycle()[0])
        reports = [payload for method, _, payload in node.transport.calls if method == "POST"]
        self.assertEqual([report["sequence"] for report in reports], [0, 1, 2])
        self.assertEqual({report["session"] for report in reports}, {first_session})
        for report in reports:
            client.validate_report(report)
            self.assertLessEqual(len(report["summary"]), 200)
            self.assertEqual(report["uptimeS"], 100)
            self.assertEqual(set(report["metrics"]), {"cpuTempC", "freeMemoryMb"})
        self.assertEqual({(method, path) for method, path, _ in node.transport.calls},
                         {("POST", "/api/node/report"), ("GET", "/api/node/view")})

    def test_lost_ack_consumes_sequence_not_session(self):
        node = self.node()
        original = node.session
        node.transport.report_error = client.ClientError("确认丢失")
        self.assertFalse(node.cycle()[0])
        node.transport.report_error = None
        self.assertTrue(node.cycle()[0])
        self.assertEqual(node.session, original)
        reports = [payload for method, _, payload in node.transport.calls if method == "POST"]
        self.assertEqual([item["sequence"] for item in reports], [0, 1])
        self.assertEqual(reports[1]["status"], "warning")

    def test_missing_uptime_skips_report_still_reads(self):
        node = self.node(sample=client.Sample(None, None, None))
        ok, output = node.cycle()
        self.assertFalse(ok)
        self.assertEqual(node.transport.calls[0][:2], ("GET", "/api/node/view"))
        self.assertEqual(len(node.transport.calls), 1)
        self.assertIn("不伪造运行时间", output)
        self.assertEqual(node.sequence, 0)

    def test_optional_metrics_are_null(self):
        node = self.node(sample=client.Sample(42, None, None))
        self.assertTrue(node.cycle()[0])
        report = node.transport.calls[1][2]
        self.assertEqual(report["metrics"], {"cpuTempC": None, "freeMemoryMb": None})
        self.assertEqual(report["status"], "warning")

    def test_roles_have_distinct_honest_projections(self):
        expected = ["仿真整车状态", "仿真任务阶段", "真实相机/AprilTag：未接入", "五路仿真测距",
                    "电池电压", "不能测真实缺包率", "不是主控聊天回复", "非主控日志"]
        outputs = []
        for node_id, fragment in zip(client.ROLES, expected):
            node = self.node(node_id)
            ok, output = node.cycle()
            self.assertTrue(ok)
            self.assertIn(fragment, output)
            self.assertIn("非实测", output)
            self.assertIn("无运动控制", output)
            outputs.append(output)
        self.assertEqual(len(set(outputs)), 8)

    def test_stale_or_invalid_views_never_render_as_current(self):
        node = self.node()
        node.cycle()
        node.transport.view_error = client.ClientError("离线")
        ok, output = node.cycle()
        self.assertFalse(ok)
        self.assertIn("投影离线/无效", output)
        self.assertNotIn("仿真整车状态", output)
        self.assertNotIn("服务启动未授权", output)
        node.transport.view_error = None
        node.transport.projection["simulationOnly"] = False
        ok, output = node.cycle()
        self.assertFalse(ok)
        self.assertNotIn("仿真整车状态", output)

    def test_reboot_retains_session_and_logs_local_change(self):
        node = self.node("M10-08")
        node.cycle()
        session = node.session
        node.transport.projection["bootId"] = str(uuid.uuid4())
        self.assertIn("bootId 已变化", node.cycle()[1])
        self.assertEqual(session, node.session)
        reports = [payload for method, _, payload in node.transport.calls if method == "POST"]
        self.assertEqual(reports[0]["bootId"], BOOT)
        self.assertEqual(reports[1]["bootId"], node.transport.projection["bootId"])
        for _ in range(100):
            node.cycle()
        self.assertEqual(len(node.events), 64)

    def test_bounded_retries_and_once(self):
        node = self.node()
        node.transport.view_error = client.ClientError("断线")
        sleeper, emit = Mock(), Mock()
        self.assertEqual(client.run(node, 1, False, emit, sleep=sleeper), 1)
        self.assertEqual(sleeper.call_args_list, [unittest.mock.call(2.0), unittest.mock.call(4.0)])
        self.assertEqual(len(node.transport.calls), 3)
        self.assertTrue(all(method == "GET" for method, _, _ in node.transport.calls))
        self.assertEqual(node.failed_cycles, 3)
        sleeper.reset_mock()
        self.assertEqual(client.run(node, 1, True, emit, sleep=sleeper), 1)
        sleeper.assert_not_called()

    def test_once_success_and_sequence_overflow(self):
        node = self.node()
        sleeper = Mock()
        self.assertEqual(client.run(node, 1, True, Mock(), sleep=sleeper), 0)
        sleeper.assert_not_called()
        node.sequence = client.MAX_SAFE_INTEGER + 1
        with self.assertRaises(client.ValidationError):
            node.cycle()

    def test_keyboard_interrupt_propagates_out_of_loop(self):
        node = self.node()
        with self.assertRaises(KeyboardInterrupt):
            client.run(node, 1, False, Mock(), sleep=Mock(side_effect=KeyboardInterrupt))

    def test_main_redacts_even_echoed_token(self):
        node = self.node()
        node.transport.projection["reason"] = "回显 " + TOKEN
        with patch.object(client, "load_token", return_value=TOKEN), \
                patch.object(client, "NodeClient", return_value=node), contextlib.redirect_stdout(io.StringIO()) as output:
            result = client.main(["--server", "http://127.0.0.1", "--node-id", "M10-01",
                                  "--token-file", "unused", "--once"])
        self.assertEqual(result, 0)
        self.assertNotIn(TOKEN, output.getvalue())
        self.assertIn("已隐藏令牌", output.getvalue())

    def test_tk_absence_falls_back_to_console(self):
        node = self.node()
        with patch.object(client, "load_token", return_value=TOKEN), \
                patch.object(client, "NodeClient", return_value=node), \
                patch.object(client, "TkView", side_effect=ImportError), \
                contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(io.StringIO()) as error:
            result = client.main(["--server", "http://127.0.0.1", "--node-id", "M10-01",
                                  "--token-file", "unused", "--once", "--tk"])
        self.assertEqual(result, 0)
        self.assertIn("完整控制台", error.getvalue())
        self.assertIn("只读辅助节点", output.getvalue())


if __name__ == "__main__":
    unittest.main()
