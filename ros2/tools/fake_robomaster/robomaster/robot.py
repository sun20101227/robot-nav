"""Minimal stand-in for the RoboMaster SDK, used by base_acceptance.py (no EP hardware).

Only the chassis surface the node touches: initialize/close, the three subscriptions and drive_speed.
Every drive_speed call is appended to a JSON report so the test can see what reached the "EP".
"""
import json
import threading
import time


class _Chassis:
    def __init__(self, report):
        self.report_path = report
        self._cb = {}
        self._speed = (0.0, 0.0, 0.0)
        self._calls = 0
        self._x = self._y = self._yaw = 0.0
        self._lock = threading.Lock()
        threading.Thread(target=self._emit, daemon=True).start()

    def sub_position(self, cs=0, freq=5, callback=None, *args, **kw):
        self._cb["pos"] = callback

    def sub_attitude(self, freq=5, callback=None, *args, **kw):
        self._cb["atti"] = callback

    def sub_imu(self, freq=5, callback=None, *args, **kw):
        self._cb["imu"] = callback

    def drive_speed(self, x=0.0, y=0.0, z=0.0, timeout=None):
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
        while True:
            time.sleep(0.2)
            with self._lock:
                x, y, z = self._speed
                self._x += x * 0.2
                self._y += y * 0.2
                self._yaw += z * 0.2
                pos, atti, imu = self._x, self._y, self._yaw
            if self._cb.get("pos"):
                self._cb["pos"]((pos, atti, 0.0))
            if self._cb.get("atti"):
                self._cb["atti"]((imu % 360.0, 0.0, 0.0))
            if self._cb.get("imu"):
                self._cb["imu"]((0.0, 0.0, 0.0, 0.0, 0.0, z))


class _Sensor:
    """Distance sensor: four ToF values in millimetres."""

    def __init__(self):
        self._cb = None
        threading.Thread(target=self._emit, daemon=True).start()

    def sub_distance(self, freq=5, callback=None, *args, **kw):
        self._cb = callback

    def unsub_distance(self):
        self._cb = None

    def _emit(self):
        while True:
            time.sleep(0.2)
            if self._cb:
                self._cb([1000, 1200, 1400, 1600])


class _Battery:
    def __init__(self):
        self._cb = None
        threading.Thread(target=self._emit, daemon=True).start()

    def sub_battery_info(self, freq=1, callback=None, *args, **kw):
        self._cb = callback

    def unsub_battery_info(self):
        self._cb = None

    def _emit(self):
        while True:
            time.sleep(0.2)
            if self._cb:
                self._cb(87)


class Robot:
    def __init__(self, report="/tmp/fake-rm.json"):
        self.chassis = _Chassis(report)
        self.sensor = _Sensor()
        self.battery = _Battery()
        self.initialized = False

    def initialize(self, conn_type="rndis", proto_type="udp", sn=None):
        self.initialized = True
        return True

    def get_version(self):
        return "fake-0.0.0"

    def close(self):
        self.initialized = False
