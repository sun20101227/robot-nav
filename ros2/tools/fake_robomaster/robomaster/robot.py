"""Minimal stand-in for the RoboMaster SDK, used by base_acceptance.py (no EP hardware).

Only the surface the node touches: initialize/close, the chassis subscriptions and drive_speed, and the ToF
subscription. Every drive_speed call is written to a JSON report so the test can see what reached the "EP".
A control file (FAKE_RM_CONTROL, default /tmp/fake-rm-control.json) lets the test change the world while it runs:
  {"tof": [mm, mm, mm, mm]}   ToF readings per port (0 = nothing valid)
  {"disconnect": true}        the link drops: callbacks stop, drive_speed raises, initialize fails
"""
import json
import os
import threading
import time

CONTROL = os.environ.get("FAKE_RM_CONTROL", "/tmp/fake-rm-control.json")


def _control():
    try:
        with open(CONTROL, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


class _Chassis:
    def __init__(self, report):
        self.report_path = report
        self._cb = {}
        self._speed = (0.0, 0.0, 0.0)
        self._calls = 0
        self._x = self._y = self._yaw = 0.0
        self._lock = threading.Lock()
        self.alive = True
        threading.Thread(target=self._emit, daemon=True).start()

    def sub_position(self, cs=0, freq=5, callback=None, *args, **kw):
        self._cb["pos"] = callback

    def sub_attitude(self, freq=5, callback=None, *args, **kw):
        self._cb["atti"] = callback

    def sub_imu(self, freq=5, callback=None, *args, **kw):
        self._cb["imu"] = callback

    def drive_speed(self, x=0.0, y=0.0, z=0.0, timeout=None):
        if _control().get("disconnect"):
            raise ConnectionError("fake EP link down")
        with self._lock:
            self._speed = (float(x), float(y), float(z))
            self._calls += 1
            self._write()

    def _write(self):
        try:
            with open(self.report_path, "w", encoding="utf-8") as f:
                json.dump({"speed": list(self._speed), "calls": self._calls, "time": time.time()}, f)
        except OSError:
            pass

    def _emit(self):
        while self.alive:
            time.sleep(0.2)
            ctl = _control()
            if ctl.get("disconnect"):
                continue                                   # a dead link sends nothing
            with self._lock:
                x, y, z = self._speed
                self._x += x * 0.2
                self._y += y * 0.2
                self._yaw += z * 0.2
                pos, atti, imu = self._x, self._y, self._yaw
            if self._cb.get("pos"):
                self._cb["pos"](pos, atti, 0.0)
            if self._cb.get("atti"):
                self._cb["atti"](imu % 360.0, 0.0, 0.0)
            if self._cb.get("imu"):
                self._cb["imu"](0.0, 0.0, 0.0, 0.0, 0.0, z)
            if self._cb.get("tof"):
                self._cb["tof"](list(ctl.get("tof", [0, 0, 0, 0])))


class _Sensor:
    def __init__(self, chassis):
        self._chassis = chassis

    def sub_distance(self, freq=5, callback=None, *args, **kw):
        self._chassis._cb["tof"] = callback
        return True


class Robot:
    def __init__(self, report="/tmp/fake-rm.json"):
        self.chassis = _Chassis(report)
        self.sensor = _Sensor(self.chassis)
        self.initialized = False

    def initialize(self, conn_type="rndis", proto_type="udp", sn=None):
        if _control().get("disconnect"):
            return False
        self.initialized = True
        return True

    def close(self):
        self.initialized = False
        self.chassis.alive = False
