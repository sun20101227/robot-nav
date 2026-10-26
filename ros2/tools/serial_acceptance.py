"""Real robot.launch.py against fake_esp32.py (serial pty): the N6 bench checks that need no hardware.

  python3 tools/fake_esp32.py &                                    # /tmp/fake-esp32, report /tmp/fake-esp32.json
  ros2 launch yachiyo_bringup robot.launch.py port:=/tmp/fake-esp32 nav:=false
  python3 tools/serial_acceptance.py [data_dir]                    # default ~/.local/share/yachiyo_operator

HTTP like a phone, plus the emulator's report to see what reached the "MCU". Credential files are read, never printed.
"""
import json
import math
import os
import signal
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("OPERATOR_URL", "http://127.0.0.1:8766")
REPORT = os.environ.get("FAKE_ESP32_REPORT", "/tmp/fake-esp32.json")


def call(path, body=None, token=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers.update({"Content-Type": "application/json", "X-Robot-Request": "1"})
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def mcu():
    with open(REPORT, encoding="utf-8") as f:
        return json.load(f)


class Control:
    def __init__(self, token):
        self.token = token
        st, lease = call("/api/lease", {"owner": "串口验收"}, token)
        assert st == 200, lease
        self.lease, self.seq = lease, 0

    def do(self, action, *args):
        self.seq += 1
        return call("/api/control", {"bootId": self.lease["bootId"], "leaseId": self.lease["leaseId"],
                                     "sequence": self.seq, "action": action, "args": list(args)}, self.token)

    def hold(self, seconds, action="heartbeat", *args):
        end, last = time.monotonic() + seconds, None
        while time.monotonic() < end:
            last = self.do(action, *args)
            time.sleep(0.1)
        return last


def main():
    data_dir = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~/.local/share/yachiyo_operator")
    with open(os.path.join(data_dir, "access.json"), encoding="utf-8") as f:
        controller = json.load(f)["controller"]
    results = []

    def check(name, ok, detail=""):
        results.append(bool(ok))
        print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""), flush=True)

    def nav():
        return call("/api/state", token=controller)[1]["nav"]

    def wait_for(pred, seconds, every=0.2, c=None):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if pred():
                return True
            c.hold(every) if c else time.sleep(every)
        return pred()

    t0 = time.monotonic()
    while time.monotonic() - t0 < 60:
        try:
            if call("/api/state", token=controller)[1]["nav"]["mcu"]["fresh"]:
                break
        except (urllib.error.URLError, KeyError, OSError):
            pass
        time.sleep(1)
    n, m = nav(), mcu()
    check("bridge talks to the MCU over serial", n["mcu"]["fresh"] and m["counts"]["VELOCITY"] > 0,
          f"mcu={n['mcuState']} frames={m['counts']['VELOCITY']}")
    check("power-on: everything locked", n["state"] == "LOCKED" and m["state"] == "LOCKED")

    c = Control(controller)
    c.do("clearFaults")
    check("clear reaches the MCU -> IDLE", wait_for(lambda: mcu()["state"] == "IDLE", 3, c=c), nav()["reason"])
    c.do("startManual")
    check("slide to start -> MCU ARMED", wait_for(lambda: mcu()["state"] == "ARMED", 3, c=c))
    os.kill(mcu()["pid"], signal.SIGUSR1)                         # the button on the car
    check("button on the car -> RUNNING", wait_for(lambda: nav()["mcuState"] == "RUNNING", 3, c=c))

    p0, e0, nz0 = nav()["pose"], mcu()["encoders"][0], mcu()["counts"]["nonzero"]
    c.hold(2.0, "manualDrive", 0.08, 0.0)
    m = mcu()
    p1 = nav()["pose"]
    ticks = m["encoders"][0] - e0
    check("hold-to-drive reaches the wheels", m["counts"]["nonzero"] - nz0 > 20 and ticks > 150,
          f"{m['counts']['nonzero'] - nz0} frames, {ticks} ticks, cmd {m['cmd']}")
    moved = math.dist((p0["x"], p0["y"]), (p1["x"], p1["y"])) if p0 and p1 else 0
    check("encoders -> odometry -> EKF -> pose on the page", moved > 0.08, f"moved {moved:.2f} m")
    c.hold(0.6)
    check("letting go: zero speed at the MCU", mcu()["cmd"] == [0, 0], f"cmd {mcu()['cmd']}")
    c.do("manualDrive", 0.5, 0.0)
    time.sleep(0.3)
    check("over-speed request clamped below the MCU envelope", mcu()["state"] == "RUNNING" and abs(mcu()["cmd"][0]) <= 100,
          f"cmd {mcu()['cmd']}")

    # Unplug while running: the page must show the lock; after replug (new session) nothing may move on its own.
    session = mcu()["session"]
    os.kill(mcu()["pid"], signal.SIGUSR2)
    locked = wait_for(lambda: nav()["state"] == "LOCKED", 3)
    check("cable unplugged while running -> page LOCKED", locked, nav()["reason"])
    wait_for(lambda: mcu()["plugged"] and mcu()["session"] != session, 8)
    replug = wait_for(lambda: nav()["mcu"]["fresh"], 8)
    m = mcu()
    check("replugged: new session, bridge reconnects, MCU LOCKED", replug and m["session"] != session and m["state"] == "LOCKED",
          f"mcu={nav()['mcuState']}")
    nz = m["counts"]["nonzero"]
    c = Control(controller) if call("/api/state", token=controller)[1]["lease"] is None else c
    st, _ = c.do("manualDrive", 0.08, 0.0)
    c.hold(2.0)
    check("after replug nothing moves without a person", st == 409 and mcu()["counts"]["nonzero"] == nz
          and mcu()["state"] == "LOCKED", f"manualDrive -> {st}")
    c.do("clearFaults")
    check("a person can clear again after replug", wait_for(lambda: mcu()["state"] == "IDLE", 3, c=c))

    stops = mcu()["counts"]["STOP"]
    call("/api/stop", {}, controller)
    check("lock-stop on the page sends STOP to the MCU", wait_for(lambda: mcu()["counts"]["STOP"] > stops, 2)
          and mcu()["state"] == "LOCKED")

    print(f"{sum(results)}/{len(results)} checks passed", flush=True)
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
