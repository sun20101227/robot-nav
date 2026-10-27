"""Gateway-level simulation without Gazebo: the real operator_gateway + robomaster_base (fake SDK).

Runs on an isolated ROS domain and a second HTTP port, so it never touches the live stack. Exercises the
HTTP start rule end to end: lease -> clearFaults -> IDLE -> startManual -> ARMED -> pressStart -> RUNNING ->
stop -> LOCKED, plus the refusal of pressStart outside ARMED.

  PYTHONPATH=ros2/tools/fake_robomaster python3 ros2/tools/gateway_sim_acceptance.py

Prints PASS/FAIL and exits 1 on failure.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

DOMAIN = os.environ.get("BASE_TEST_DOMAIN", "98")
PORT = int(os.environ.get("GW_TEST_PORT", "18766"))
DATA = os.environ.get("GW_TEST_DATA", "/tmp/gw-sim")
BASE_URL = f"http://127.0.0.1:{PORT}"
fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail else ""), flush=True)
    if not ok:
        fails.append(name)


def call(path, body=None, token=None):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers.update({"Content-Type": "application/json", "X-Robot-Request": "1"})
    req = urllib.request.Request(BASE_URL + path, data=data, headers=headers,
                                 method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


class Session:
    def __init__(self, token):
        self.token, self.seq = token, 0
        st, lease = call("/api/lease", {"owner": "网关模拟验收"}, token)
        assert st == 200, lease
        self.lease = lease

    def do(self, action, *args):
        self.seq += 1
        return call("/api/control", {"bootId": self.lease["bootId"], "leaseId": self.lease["leaseId"],
                                     "sequence": self.seq, "action": action, "args": list(args)}, self.token)


def wait_page(deadline):
    while time.time() < deadline:
        try:
            st, _ = call("/api/capabilities")
            if st in (200, 401):
                return True
        except (urllib.error.URLError, ConnectionError, OSError):
            pass
        time.sleep(0.3)
    return False


def main():
    fake = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_robomaster")
    env = dict(os.environ)
    env["PYTHONPATH"] = fake + os.pathsep + env.get("PYTHONPATH", "")
    env["ROS_DOMAIN_ID"] = str(DOMAIN)
    # A previous run may have left its nodes behind; they would hold the port and the data dir.
    subprocess.run(["pkill", "-f", f"operator_gateway.*port:={PORT}"], check=False)
    subprocess.run(["pkill", "-f", "robomaster_base.*-p conn_type:=rndis"], check=False)
    time.sleep(0.5)
    shutil.rmtree(DATA, ignore_errors=True)
    log = open("/tmp/gw-sim.log", "wb")
    procs = [
        subprocess.Popen(["ros2", "run", "yachiyo_base", "robomaster_base", "--ros-args",
                          "-p", "conn_type:=rndis"],
                         env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True),
        subprocess.Popen(["ros2", "run", "yachiyo_operator", "operator_gateway", "--ros-args",
                          "-p", "simulation:=false", "-p", "bind:=127.0.0.1", "-p", f"port:={PORT}",
                          "-p", f"allowed_hosts:=127.0.0.1:{PORT}", "-p", f"data_dir:={DATA}",
                          "-p", "bridge:=base"],
                         env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True),
    ]
    try:
        check("gateway page up", wait_page(time.time() + 25))
        if not wait_page(time.time() + 1):
            return 1
        with open(os.path.join(DATA, "access.json"), encoding="utf-8") as f:
            token = json.load(f)["controller"]
        st, caps = call("/api/capabilities", token=token)
        check("controller role", st == 200 and caps.get("role") == "controller", str(caps)[:80])

        fresh = False
        deadline = time.time() + 10
        while time.time() < deadline:
            st, snap = call("/api/state", token=token)
            if st == 200 and snap.get("nav", {}).get("mcu", {}).get("fresh"):
                fresh = True
                break
            time.sleep(0.3)
        check("base diagnostics fresh", fresh)
        check("starts LOCKED", st == 200 and snap.get("nav", {}).get("mcuState") == "LOCKED",
              str(snap.get("nav", {}).get("mcuState")))

        # Acquire only now: the controller lease is 1.5 s and the wait above takes longer than that.
        s = Session(token)
        def wait_mcu(expected, timeout=4.0):
            # Diagnostics arrive at 2 Hz; keep the 1.5 s controller lease alive while waiting.
            end = time.time() + timeout
            last = None
            while time.time() < end:
                st_, snap_ = call("/api/state", token=token)
                last = snap_.get("nav", {}).get("mcuState")
                if st_ == 200 and last == expected:
                    return True, last, snap_.get("nav", {}).get("reason")
                time.sleep(0.3)
                s.do("heartbeat")
            return False, last, None

        st, out = s.do("clearFaults")
        ok, mcu, reason = wait_mcu("IDLE")
        check("clearFaults -> IDLE", st == 200 and ok, f"http={st} mcu={mcu} msg={out.get('nav', {}).get('reason')}")

        st, out = s.do("startManual")
        ok, mcu, reason = wait_mcu("ARMED")
        check("startManual -> ARMED", st == 200 and ok, f"http={st} mcu={mcu} msg={out.get('nav', {}).get('reason')}")

        st, out = s.do("pressStart")
        ok, mcu, reason = wait_mcu("RUNNING")
        check("pressStart -> RUNNING", st == 200 and ok, f"http={st} mcu={mcu} msg={out.get('nav', {}).get('reason')}")

        st, out = s.do("stop")
        ok, mcu, reason = wait_mcu("LOCKED")
        check("stop -> LOCKED", st == 200 and ok, f"http={st} mcu={mcu}")

        st, out = s.do("pressStart")
        check("pressStart refused outside ARMED", st == 409, f"http={st}")
    finally:
        for p in procs:
            try:
                os.killpg(os.getpgid(p.pid), signal.SIGINT)
            except ProcessLookupError:
                pass
        time.sleep(2)
        for p in procs:
            try:
                os.killpg(os.getpgid(p.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
        for p in procs:
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
        log.close()

    print(f"\n{len(fails)} failure(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
