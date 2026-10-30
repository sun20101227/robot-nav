"""Operator rules without ROS: leases, pairing, start via the physical button, teleop limits, HTTP rules."""
import json
import os
import tempfile
import unittest

from yachiyo_operator.core import Authority, AuthorityError, Credentials
from yachiyo_operator.http_api import Gateway, LocalHosts

C, O, A = "c" * 64, "d" * 64, "e" * 64   # synthetic test tokens only


class FakeRobot:
    """Stands in for the ROS side; the MCU moves LOCKED -> IDLE (clear) -> ARMED (arm) -> RUNNING (button)."""

    def __init__(self):
        self.mcu = "LOCKED"
        self.nav = "IDLE"
        self.locked = True
        self.calls = []
        self.blocked = {}              # (x, y) -> reason, stands in for the map clearance check
        self.speed = None

    def stop(self, reason):
        self.calls.append(("stop", reason)); self.locked = True; self.mcu = "LOCKED"; self.nav = "IDLE"

    def unlock(self):
        self.calls.append(("unlock",)); self.locked = False

    def clear(self):
        self.calls.append(("clear",))
        if self.mcu == "LOCKED":
            self.mcu = "IDLE"
        return True, "ok"

    def arm(self):
        self.calls.append(("arm",))
        if self.mcu != "IDLE":
            return False, "未清锁"
        self.mcu = "ARMED"
        return True, "ok"

    def press_button(self):
        if self.mcu == "ARMED":
            self.mcu = "RUNNING"

    def press_start(self):
        self.calls.append(("press_start",))
        if self.mcu != "ARMED":
            return False, "未布防"
        self.mcu = "RUNNING"
        return True, "ok"

    def teleop(self, vx, w):
        self.calls.append(("teleop", vx, w))

    def navigate(self, x, y, yaw):
        self.calls.append(("navigate", x, y, yaw)); self.nav = "NAVIGATING"

    def cancel(self):
        self.calls.append(("cancel",))
        if self.nav == "NAVIGATING":
            self.nav = "CANCELED"

    def set_speed_limit(self, v):
        self.speed = v

    def check_goal(self, x, y):
        return self.blocked.get((x, y))

    def snapshot(self):
        state = ("LOCKED" if self.locked or self.mcu == "LOCKED" else self.mcu if self.mcu in ("IDLE", "ARMED")
                 else "NAVIGATING" if self.nav == "NAVIGATING" else "RUNNING")
        return {"state": state, "mcuState": self.mcu, "mcuText": "测试", "navState": self.nav,
                "pose": {"x": 0.0, "y": 0.0, "yaw": 0.0}}

    def names(self):
        return [c[0] for c in self.calls]


class Clock:
    def __init__(self):
        self.t = 1_000_000

    def __call__(self):
        return self.t


def make():
    r, clk = FakeRobot(), Clock()
    a = Authority(r, Credentials(C, O, A), clk)
    return a, r, clk


class Session:
    def __init__(self, a, ident, owner="测试"):
        self.a, self.ident = a, ident
        lease = a.acquire(ident, {"owner": owner})
        self.boot, self.lease, self.seq = lease["bootId"], lease["leaseId"], 0

    def do(self, action, *args):
        self.seq += 1
        body = {"bootId": self.boot, "leaseId": self.lease, "sequence": self.seq, "action": action}
        if args:
            body["args"] = list(args)
        return self.a.command(self.ident, body)


class AuthorityTests(unittest.TestCase):
    def test_identities(self):
        a, _, _ = make()
        self.assertEqual(a.identify(C).role, "controller")
        self.assertEqual(a.identify(O).role, "observer")
        self.assertEqual(a.identify(A).role, "assistant")
        self.assertIsNone(a.identify("f" * 64))
        self.assertIsNone(a.identify("C" * 64))
        self.assertIsNone(a.identify(None))
        with self.assertRaises(ValueError):
            Credentials(C, C, A)

    def test_lease_single_owner_and_expiry_locks(self):
        a, r, clk = make()
        s = Session(a, a.identify(C))
        with self.assertRaises(AuthorityError) as e:
            a.acquire(a.identify(C), {"owner": "另一个"})
        self.assertEqual(e.exception.status, 409)
        s.do("clearFaults")
        self.assertFalse(r.locked)
        clk.t += 1000; s.do("heartbeat"); clk.t += 1000; a.tick()
        self.assertFalse(r.locked, "heartbeat renews the 1.5 s lease")
        clk.t += 600; a.tick()
        self.assertTrue(r.locked)
        self.assertIsNone(a.lease)
        self.assertIn("过期", a.message)
        with self.assertRaises(AuthorityError):
            s.do("heartbeat")

    def test_sequence_must_increase(self):
        a, _, _ = make()
        s = Session(a, a.identify(C))
        s.do("heartbeat")
        s.seq -= 1
        with self.assertRaises(AuthorityError) as e:
            s.do("heartbeat")
        self.assertEqual(e.exception.status, 409)

    def test_start_needs_slide_then_the_physical_button(self):
        a, r, clk = make()
        phone = self._pair(a, clk)
        s = Session(a, phone, "手机")
        s.do("clearFaults")
        s.do("selectTarget", [2.0, 1.0])
        with self.assertRaises(AuthorityError):
            s.do("start")                         # no slide confirmation
        st = s.do("start", "slide-confirmed")
        self.assertEqual(r.mcu, "ARMED")
        self.assertTrue(st["nav"]["startPending"])
        self.assertIn("车上屏按启动", st["nav"]["reason"])
        self.assertNotIn("navigate", r.names())
        clk.t += 100; s.do("heartbeat")
        r.press_button(); a.tick()
        self.assertEqual(r.calls[-1], ("navigate", 2.0, 1.0, None))
        r.nav = "SUCCEEDED"; a.tick()
        self.assertEqual(a.message, "已到达目标")

    def test_controller_press_start_only_from_armed(self):
        a, r, clk = make()
        s = Session(a, a.identify(C))
        s.do("clearFaults"); s.do("startManual")
        self.assertEqual(r.mcu, "ARMED")
        st = s.do("pressStart")
        self.assertEqual(r.mcu, "RUNNING")
        self.assertIn(("press_start",), r.calls)
        self.assertEqual(st["nav"]["mcuState"], "RUNNING")
        a.tick()
        self.assertEqual(a.message, "已启动，可按住摇杆遥控")

    def test_phone_cannot_press_start(self):
        a, r, clk = make()
        phone = self._pair(a, clk)
        s = Session(a, phone, "手机")
        s.do("clearFaults"); s.do("start", "slide-confirmed")
        self.assertEqual(r.mcu, "ARMED")
        with self.assertRaises(AuthorityError) as e:
            s.do("pressStart")
        self.assertEqual(e.exception.status, 403)

    def test_mcu_lock_cancels_navigation(self):
        a, r, _ = make()
        s = Session(a, a.identify(C))
        s.do("clearFaults"); s.do("selectTarget", [1.0, 0.0]); s.do("start")
        r.press_button(); a.tick()
        self.assertEqual(r.nav, "NAVIGATING")
        r.mcu = "LOCKED"; a.tick()                # e.g. the rear ultrasonic latched in the firmware
        self.assertEqual(r.calls[-1], ("cancel",))
        self.assertIn("下位机已停止运行", a.message)
        # Our own stop keeps its own reason, also when the MCU reports the lock a few ticks later.
        s.do("clearFaults"); s.do("start"); r.press_button(); a.tick()
        r.stop = lambda reason: r.calls.append(("stop", reason))   # MCU state lags the request
        s.do("release")
        a.tick(); a.tick()
        r.mcu = "LOCKED"; a.tick()
        self.assertEqual(a.message, "控制端主动释放")

    def test_manual_drive_limits(self):
        a, r, _ = make()
        s = Session(a, a.identify(C))
        s.do("clearFaults")
        with self.assertRaises(AuthorityError) as e:
            s.do("manualDrive", 0.05, 0.0)
        self.assertEqual(e.exception.status, 409, "not running yet")
        s.do("startManual"); r.press_button(); a.tick()
        s.do("manualDrive", 0.5, -2.0)
        self.assertEqual(r.calls[-1], ("teleop", 0.10, -0.30))
        s.do("manualDrive", 0.05, 0.1, 0)
        with self.assertRaises(AuthorityError) as e:
            s.do("manualDrive", 0.05, 0.1, 0.05)  # lateral: skid-steer cannot
        self.assertEqual(e.exception.status, 422)

    def test_speed_is_adjustable_within_the_ceiling(self):
        a, r, _ = make()
        self.assertEqual(r.speed, 0.10, "every boot starts at the default speed")
        self.assertEqual(a.state(a.identify(O))["speed"]["ceilingMps"], 3.5)
        s = Session(a, a.identify(C))
        s.do("clearFaults"); s.do("startManual"); r.press_button(); a.tick()
        s.do("setSpeed", 0.3)
        self.assertEqual(r.speed, 0.3)
        s.do("manualDrive", 5.0, -9.0)
        self.assertEqual(r.calls[-1][1], 0.3)
        self.assertAlmostEqual(r.calls[-1][2], -0.3 / 0.35)       # turn rate follows the speed
        for bad in ((0.01,), (3.6,), (float("nan"),), ("fast",), (1.0, "yes")):
            with self.subTest(bad=bad), self.assertRaises(AuthorityError) as e:
                s.do("setSpeed", *bad)
            self.assertEqual(e.exception.status, 422)
        with self.assertRaises(AuthorityError) as e:
            s.do("setSpeed", 1.0)                                  # high speed needs the page's second confirmation
        self.assertIn("二次确认", str(e.exception))
        self.assertEqual(r.speed, 0.3)
        s.do("setSpeed", 3.5, "high-speed-confirmed")
        self.assertEqual(r.speed, 3.5)
        s.do("manualDrive", 9.0, 9.0)
        self.assertEqual(r.calls[-1][1:], (3.5, 1.5))              # joystick turn rate capped at 1.5 rad/s
        with self.assertRaises(AuthorityError) as e:
            a.command(a.identify(O), {"bootId": s.boot, "leaseId": s.lease, "sequence": 99, "action": "setSpeed", "args": [0.2]})
        self.assertIn(e.exception.status, (401, 403, 409))         # only the lease holder sets the speed

    def test_soft_stop_without_lease_and_observer_cannot(self):
        a, r, _ = make()
        phone = self._pair(a, Clock())
        Session(a, a.identify(C))
        st = a.soft_stop(phone, {})
        self.assertIsNone(a.lease)
        self.assertTrue(r.locked)
        self.assertIn("手机请求软件锁停", st["nav"]["reason"])
        with self.assertRaises(AuthorityError) as e:
            a.soft_stop(a.identify(O), {})
        self.assertEqual(e.exception.status, 403)

    def test_pairing_token_once_and_cooldown(self):
        a, _, clk = make()
        s = Session(a, a.identify(C))
        code = s.do("openPairing")["result"]["pairCode"]
        req = a.pair_request({"code": code, "device": "手机"})["requestId"]
        self.assertEqual(a.pair_status({"requestId": req}), {"status": "pending"})
        s.do("approvePairing", req)
        reply = a.pair_status({"requestId": req})
        self.assertEqual(reply["status"], "approved")
        self.assertEqual(a.identify(reply["token"]).role, "remote")
        with self.assertRaises(AuthorityError):
            a.pair_status({"requestId": req})     # delivered once, then forgotten
        self.assertNotIn(reply["token"], json.dumps(a.state(a.identify(C)), ensure_ascii=False))
        s.do("openPairing")
        for _ in range(5):
            with self.assertRaises(AuthorityError):
                a.pair_request({"code": "x", "device": "猜"})
        with self.assertRaises(AuthorityError) as e:
            a.pair_request({"code": "000000", "device": "猜"})
        self.assertEqual(e.exception.status, 429)
        with self.assertRaises(AuthorityError) as e:
            s.do("openPairing")
        self.assertEqual(e.exception.status, 429)
        clk.t += 61_000                           # the lease lapsed meanwhile; the cooldown is over too
        self.assertIn("pairCode", Session(a, a.identify(C)).do("openPairing")["result"])

    def test_assistant_proposal_needs_a_human(self):
        a, r, _ = make()
        st = a.assistant_state()
        st = a.propose_goal({"bootId": st["bootId"], "configRevision": 0, "target": [3.0, 1.0]})
        self.assertIsNotNone(st["pendingGoal"])
        self.assertEqual(r.names(), [], "a proposal moves nothing")
        s = Session(a, a.identify(C))
        s.do("acceptGoal", st["pendingGoal"]["id"])
        self.assertEqual(a.target, [3.0, 1.0])
        self.assertNotIn("navigate", r.names())
        a.assistant_stop()
        self.assertIsNone(a.lease)
        self.assertEqual(a.assistant_state()["state"], "LOCKED", "the assistant sees the overall lock, not navState")

    def test_goals_need_room_for_the_car(self):
        a, r, _ = make()
        r.blocked[(3.0, 1.0)] = "0.35 m 内有障碍物"
        st = a.assistant_state()
        with self.assertRaises(AuthorityError) as e:
            a.propose_goal({"bootId": st["bootId"], "configRevision": 0, "target": [3.0, 1.0]})
        self.assertEqual(e.exception.status, 422)
        self.assertIn("障碍物", str(e.exception))
        s = Session(a, a.identify(C))
        with self.assertRaises(AuthorityError):
            s.do("selectTarget", [3.0, 1.0])
        self.assertIsNone(a.target)
        st = a.propose_goal({"bootId": st["bootId"], "configRevision": 0, "target": [2.0, 1.0]})
        r.blocked[(2.0, 1.0)] = "未探索区域"     # the map changed before a person adopted it
        with self.assertRaises(AuthorityError) as e:
            s.do("acceptGoal", st["pendingGoal"]["id"])
        self.assertEqual(e.exception.status, 409)
        self.assertIsNone(a.target)
        self.assertIsNone(a.pending_goal, "a stale proposal is dropped, not retried")

    def test_credentials_created_once_private(self):
        with tempfile.TemporaryDirectory() as d:
            c1 = Credentials.load_or_create(d)
            c2 = Credentials.load_or_create(d)
            self.assertEqual(c1, c2)
            if os.name == "posix":
                self.assertEqual(os.stat(os.path.join(d, "access.json")).st_mode & 0o777, 0o600)

    @staticmethod
    def _pair(a, clk):
        s = Session(a, a.identify(C), "车上屏")
        code = s.do("openPairing")["result"]["pairCode"]
        req = a.pair_request({"code": code, "device": "手机"})["requestId"]
        s.do("approvePairing", req)
        token = a.pair_status({"requestId": req})["token"]
        s.do("release")
        return a.identify(token)


class HttpTests(unittest.TestCase):
    HOST = "127.0.0.1:8766"

    def setUp(self):
        self.a, self.r, self.clk = make()
        self.web = tempfile.TemporaryDirectory()
        with open(os.path.join(self.web.name, "index.html"), "w", encoding="utf-8") as f:
            f.write("<!doctype html>")
        self.g = Gateway(self.a, self.web.name, [self.HOST], lambda: {"revision": 0})

    def tearDown(self):
        self.web.cleanup()

    def req(self, method, path, body=None, token=None, **extra):
        data = b"" if body is None else json.dumps(body).encode()
        h = {"host": self.HOST}
        if token:
            h["authorization"] = "Bearer " + token
        if method == "POST":
            h.update({"x-robot-request": "1", "content-type": "application/json", "content-length": str(len(data))})
        h.update(extra)
        status, ctype, out, _ = self.g.handle(method, path, h, lambda n: data[:n])
        return status, (json.loads(out) if ctype.startswith("application/json") else out)

    def test_auto_hosts_are_own_names_and_addresses(self):
        out = ("1: lo    inet 127.0.0.1/8 scope host lo\n"
               "3: wlan0    inet 192.168.1.20/24 brd 192.168.1.255 scope global dynamic wlan0\n")
        now = [0.0]
        hosts = LocalHosts(8766, ["yachiyo.lan:8766"], run=lambda *a, **k: type("R", (), {"stdout": out})(),
                           hostname=lambda: "yachiyo", clock=lambda: now[0])
        self.assertEqual(hosts(), {"localhost:8766", "127.0.0.1:8766", "yachiyo:8766", "yachiyo.local:8766",
                                   "192.168.1.20:8766", "yachiyo.lan:8766"})
        out = out.replace("192.168.1.20", "192.168.1.33")         # DHCP renewed with a new address
        now[0] = 5.0
        self.assertIn("192.168.1.20:8766", hosts(), "cached for 10 s")
        now[0] = 11.0
        self.assertEqual({"192.168.1.33:8766"} & hosts(), {"192.168.1.33:8766"})
        self.assertNotIn("192.168.1.20:8766", hosts())
        gw = Gateway(self.a, self.web.name, hosts, lambda: {})
        ok = gw.handle("GET", "/", {"host": "192.168.1.33:8766"}, lambda n: b"")[0]
        bad = gw.handle("GET", "/", {"host": "evil.example:8766"}, lambda n: b"")[0]
        self.assertEqual((ok, bad), (200, 403))

    def test_transport_rules(self):
        self.assertEqual(self.req("GET", "/")[0], 200)
        self.assertEqual(self.req("GET", "/secret.txt")[0], 404)
        self.assertEqual(self.req("GET", "/api/state", token=C, host="evil.example")[0], 403)
        self.assertEqual(self.req("GET", "/api/state", token=C, origin="http://evil.example")[0], 403)
        self.assertEqual(self.req("GET", "/api/state?x=1", token=C)[0], 400)
        self.assertEqual(self.req("GET", "/api/state")[0], 401)
        self.assertEqual(self.req("POST", "/api/lease", {"owner": "x"}, token=C, **{"x-robot-request": "0"})[0], 403)
        self.assertEqual(self.req("POST", "/api/lease", {"owner": "x"}, token=C, **{"content-length": "999999"})[0], 413)
        self.assertEqual(self.req("POST", "/api/lease", {"owner": "x"}, token=O)[0], 403)
        self.assertEqual(self.req("GET", "/api/assistant/state", token=C)[0], 403)
        self.assertEqual(self.req("GET", "/api/assistant/state", token=A)[0], 200)
        self.assertEqual(self.req("POST", "/api/sim", {"name": "pressStart"}, token=C)[0], 403, "no sim control on hardware")

    def test_rate_limit_spares_stop(self):
        for _ in range(10):
            self.assertEqual(self.req("GET", "/api/state", token=O)[0], 200)
        self.assertEqual(self.req("GET", "/api/state", token=O)[0], 429)
        for _ in range(45):
            self.req("GET", "/api/state", token=C)
        self.assertEqual(self.req("GET", "/api/state", token=C)[0], 429)
        self.assertEqual(self.req("POST", "/api/stop", {}, token=C)[0], 200, "lock-stop is never rate limited")


if __name__ == "__main__":
    unittest.main()
