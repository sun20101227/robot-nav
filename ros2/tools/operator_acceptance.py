"""End-to-end checks of the operator gateway against `ros2 launch yachiyo_bringup sim.launch.py operator:=true`.

Run inside the ROS environment:  python3 operator_acceptance.py [data_dir]   (OPERATOR_URL for another port)
Uses the simulation's own credential files (never printed). Talks HTTP only, like a phone.
"""
import base64
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("OPERATOR_URL", "http://127.0.0.1:8766")   # e.g. operator_port:=18766


def blocked_point(m):
    """Centre of a lethal cell (100) of the page's grid, or None. 255 = unknown in the page encoding."""
    if "cells" not in m:
        return None
    cells, w, res = base64.b64decode(m["cells"]), m["width"], m["resolution"]
    ox, oy, oyaw = m["origin"]
    for i, v in enumerate(cells):
        if v == 100:
            gx, gy = (i % w + 0.5) * res, (i // w + 0.5) * res
            return [round(ox + gx * math.cos(oyaw) - gy * math.sin(oyaw), 2),
                    round(oy + gx * math.sin(oyaw) + gy * math.cos(oyaw), 2)]
    return None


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


class Control:
    def __init__(self, token, owner="验收脚本"):
        self.token = token
        st, lease = call("/api/lease", {"owner": owner}, token)
        assert st == 200, lease
        self.lease, self.seq = lease, 0

    def do(self, action, *args):
        self.seq += 1
        return call("/api/control", {"bootId": self.lease["bootId"], "leaseId": self.lease["leaseId"],
                                     "sequence": self.seq, "action": action, "args": list(args)}, self.token)

    def hold(self, seconds, action="heartbeat", *args, every=0.1):
        end = time.monotonic() + seconds
        last = None
        while time.monotonic() < end:
            last = self.do(action, *args)
            time.sleep(every)
        return last


def main():
    data_dir = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~/.local/share/yachiyo_operator-sim")
    with open(os.path.join(data_dir, "access.json"), encoding="utf-8") as f:
        access = json.load(f)
    controller, observer = access["controller"], access["observer"]
    results = []

    def check(name, ok, detail=""):
        results.append(bool(ok))
        print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""), flush=True)

    def nav():
        return call("/api/state", token=observer)[1]["nav"]

    # Wait for the stack: TF pose, bridge stand-in and a grid (the global costmap only publishes once Nav2 is active).
    t0 = time.monotonic()
    while time.monotonic() - t0 < 120:
        try:
            st, s = call("/api/state", token=observer)
            if st == 200 and s["nav"]["pose"] and s["nav"]["mcu"]["fresh"] and s["nav"]["mapRevision"] > 0:
                break
        except urllib.error.URLError:
            pass                                  # gateway not listening yet
        time.sleep(1)
    n = nav()
    check("gateway up: pose, MCU state and grid", n["pose"] is not None and n["mcu"]["fresh"] and n["mapRevision"] > 0,
          f"state={n['state']} mapRevision={n['mapRevision']} (0 = Nav2 not active)")
    check("starts locked", n["state"] == "LOCKED" and n["operatorLock"])
    check("observer cannot take control", call("/api/lease", {"owner": "x"}, observer)[0] == 403)

    c = Control(controller)
    st, s = c.do("startManual")
    check("start refused before clearing", st == 409, s.get("error", ""))
    c.do("clearFaults")
    time.sleep(0.8)
    check("clear -> IDLE (not moving)", nav()["state"] == "IDLE", nav()["reason"])
    p0 = nav()["pose"]
    c.do("startManual")
    c.hold(1.0)
    check("armed, waiting for the button on the car", nav()["mcuState"] == "ARMED")
    st, _ = call("/api/sim", {"name": "pressStart"}, controller)
    c.hold(1.0)
    check("button -> RUNNING", nav()["mcuState"] == "RUNNING" and st == 200)
    c.hold(3.0, "manualDrive", 0.08, 0.0)
    p1 = nav()["pose"]
    moved = math.dist((p0["x"], p0["y"]), (p1["x"], p1["y"]))
    check("hold-to-drive moves the car", moved > 0.12, f"moved {moved:.2f} m")
    c.hold(1.0)
    p2 = nav()["pose"]
    drift = math.dist((p1["x"], p1["y"]), (p2["x"], p2["y"]))
    check("letting go stops it", drift < 0.05, f"drift {drift:.3f} m")
    st, s = c.do("manualDrive", 0.05, 0.0, 0.05)
    check("lateral command refused (skid-steer)", st == 422)
    bp = blocked_point(call("/api/map", token=observer)[1])
    st, s = c.do("selectTarget", bp) if bp else (None, {})
    check("target inside an obstacle refused", st == 422, f"{bp} {s.get('error', '')}")

    # Navigation: 1 m ahead of the current heading.
    p = nav()["pose"]
    target = [round(p["x"] + math.cos(p["yaw"]), 2), round(p["y"] + math.sin(p["yaw"]), 2)]
    st_target, _ = c.do("selectTarget", target)
    st_start, _ = c.do("start")
    t0 = time.monotonic()
    while time.monotonic() - t0 < 90 and nav()["navState"] in ("IDLE", "NAVIGATING", "CANCELED"):
        c.hold(0.5)
        if nav()["navState"] == "SUCCEEDED":
            break
    n = nav()
    err = math.dist(target, (n["pose"]["x"], n["pose"]["y"]))
    check("Nav2 goal from the page reaches the target", st_target == 200 and st_start == 200 and n["navState"] == "SUCCEEDED" and err < 0.2,
          f"{n['navState']} error {err:.2f} m in {time.monotonic() - t0:.0f} s; {n['reason']}")

    st, s = c.do("setSpeed", 1.0)
    check("speed above 0.5 m/s needs the second confirmation", st == 422 and "二次确认" in s.get("error", ""), s.get("error", ""))
    st, s = c.do("setSpeed", 0.3)
    p0 = nav()["pose"]
    c.hold(2.5, "manualDrive", -0.3, 0.0)   # back towards the start, away from the goal
    p1 = nav()["pose"]
    fast = math.dist((p0["x"], p0["y"]), (p1["x"], p1["y"]))
    check("speed 0.30 m/s: hold-to-drive goes faster", st == 200 and fast > 0.40, f"moved {fast:.2f} m in 2.5 s")
    c.hold(1.0)
    c.do("setSpeed", 0.1)

    # Lease lapse: stop renewing -> locked within the 1.5 s lease (+ one poll).
    time.sleep(2.0)
    n = nav()
    check("missed heartbeats lock the car", n["state"] == "LOCKED" and "过期" in n["reason"], n["reason"])
    check("old lease is dead", c.do("heartbeat")[0] == 409)

    # Soft stop works without the lease and is never rate limited.
    c = Control(controller)
    c.do("clearFaults")
    codes = [call("/api/stop", {}, controller)[0] for _ in range(50)]
    check("lock-stop never rate limited", all(code == 200 for code in codes))
    check("lock-stop locks and drops the lease", nav()["state"] == "LOCKED" and call("/api/state", token=controller)[1]["lease"] is None)

    # Phone pairing: code from the on-board screen, approval there, token delivered once.
    c = Control(controller, "车上屏")
    code = c.do("openPairing")[1]["result"]["pairCode"]
    st, r = call("/api/pair", {"code": code, "device": "验收手机"})
    c.do("approvePairing", r["requestId"])
    st, r2 = call("/api/pair/status", {"requestId": r["requestId"]})
    phone = r2.get("token")
    check("pairing issues a phone token once", st == 200 and phone and call("/api/pair/status", {"requestId": r["requestId"]})[0] == 404)
    c.do("release")
    pc = Control(phone, "手机")
    check("phone lease is 0.5 s", pc.lease["ttlMs"] == 500)
    st, s = pc.do("start")
    check("phone start needs the slide confirmation", st == 422)
    pc.do("release")
    c = Control(controller, "车上屏")
    devices = call("/api/state", token=controller)[1]["devices"]
    for d in devices:
        c.do("revokeDevice", d["id"])
    c.do("release")
    check("revoked phone is rejected", call("/api/state", token=phone)[0] == 401)

    print(f"{sum(results)}/{len(results)} checks passed", flush=True)
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
