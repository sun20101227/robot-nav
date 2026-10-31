"""Guided first-contact checks with the real RoboMaster EP, through the operator gateway (HTTP, like the on-board screen).

  python3 ep_bench.py --token-file <access.json> [--url http://127.0.0.1:8766] [--speeds 0.1,0.2,0.3,0.5]
                      [--steps link,yaw,tof,wheels,stop] [--report bench.md]

It goes through every safety layer (lease, clear, slide, start, speed limit, collision monitor, base veto). Rules:
  * every motion step needs a typed confirmation at this terminal; that confirmation stands in for the person
    pressing "车上启动", so whoever types it must see the car;
  * between steps the lease is handed back, so the car is LOCKED while you read and answer;
  * "q" at any prompt, Ctrl+C or any error -> lock-stop.
Credential files are read, never printed. Writes a Markdown report.
"""
import argparse
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request


class Abort(Exception):
    pass


class Gateway:
    def __init__(self, url, token):
        self.url, self.token = url.rstrip("/"), token
        self.lease, self.seq = None, 0

    def call(self, path, body=None):
        headers = {"Accept": "application/json", "Authorization": "Bearer " + self.token}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers.update({"Content-Type": "application/json", "X-Robot-Request": "1"})
        req = urllib.request.Request(self.url + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def state(self):
        st, s = self.call("/api/state")
        if st != 200:
            raise Abort(f"读状态失败：{s.get('error', st)}")
        return s

    def acquire(self):
        st, lease = self.call("/api/lease", {"owner": "台架检查"})
        if st != 200:
            raise Abort(f"拿不到控制权：{lease.get('error', st)}（车上屏或手机正在控制？）")
        self.lease, self.seq = lease, 0

    def do(self, action, *args):
        self.seq += 1
        return self.call("/api/control", {"bootId": self.lease["bootId"], "leaseId": self.lease["leaseId"],
                                          "sequence": self.seq, "action": action, "args": list(args)})

    def must(self, action, *args):
        st, s = self.do(action, *args)
        if st != 200:
            raise Abort(f"{action} 被拒：{s.get('error', st)}")
        return s

    def hold(self, seconds, action="heartbeat", *args):
        end, last = time.monotonic() + seconds, None
        while time.monotonic() < end:
            last = self.do(action, *args)
            time.sleep(0.1)
        return last

    def release(self):
        if self.lease:
            self.do("release")
            self.lease = None

    def stop(self):
        self.call("/api/stop", {})
        self.lease = None


def ask(prompt, want=None):
    """want=None: just Enter. want="START": the exact word. Returns the answer; "q" aborts."""
    while True:
        answer = input(prompt + " ").strip()
        if answer.lower() == "q":
            raise Abort("操作者中止")
        if want is None or answer == want:
            return answer
        print(f"  请输入 {want}（或 q 中止）")


def yes(prompt):
    while True:
        a = ask(prompt + " [y/n]").lower()
        if a in ("y", "n"):
            return a == "y"


def wait_state(gw, key, value, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if gw.state()["nav"][key] == value:
            return True
        gw.hold(0.2)
    return gw.state()["nav"][key] == value


def arm_and_start(gw, why):
    """Typed confirmation (the car stays LOCKED meanwhile) -> lease -> clear -> manual start (ARMED) -> pressStart."""
    ask(f"\n{why}\n确认后输入 START 启动（这等于在车上屏按“车上启动”）：", "START")
    gw.acquire()
    gw.must("clearFaults")
    if not wait_state(gw, "mcuState", "IDLE", 3):
        raise Abort("清锁后底盘没有进入 IDLE（底盘在线吗？）")
    gw.must("startManual")
    if not wait_state(gw, "mcuState", "ARMED", 3):
        raise Abort("底盘没有进入 ARMED")
    gw.must("pressStart")
    if not wait_state(gw, "mcuState", "RUNNING", 3):
        raise Abort("按启动后底盘没有进入 RUNNING")


def pose(gw):
    p = gw.state()["nav"]["pose"]
    if p is None:
        raise Abort("没有位姿（EKF / TF 未就绪）")
    return p


# ---------- steps ----------

def step_link(gw, out):
    s = gw.state()
    nav, mcu = s["nav"], s["nav"]["mcu"]
    vals = mcu.get("values", {})
    rows = [("模式", s["mode"]), ("底盘在线", mcu["fresh"]), ("状态", nav["state"]),
            ("遥测延迟 s", vals.get("telemetry_age_s", "?")), ("连接方式", vals.get("connected", "?")),
            ("姿态有效", mcu["imuValid"]), ("速度上限", s["speed"]["limitMps"]), ("急停", "未接" if mcu.get("estopPresent") is False else mcu["estopReleased"])]
    out.append("## 1. 连接\n\n| 项 | 值 |\n| --- | --- |\n" + "".join(f"| {k} | {v} |\n" for k, v in rows))
    for k, v in rows:
        print(f"  {k}: {v}")
    if not mcu["fresh"]:
        raise Abort("底盘不在线：检查 EP 电源、USB（usb0 192.168.42.x）和 RM_CONN")


def step_yaw(gw, out):
    print("\n[2] 航向与陀螺仪单位：车保持锁定，你用手把整车在地上逆时针转大约 90°。")
    ask("准备好后按 Enter，开始后 6 秒内转完：")
    y0 = pose(gw)["yaw"]
    max_gyro = max_att = 0.0
    end = time.monotonic() + 6
    while time.monotonic() < end:
        v = gw.state()["nav"]["mcu"].get("values", {})
        try:
            g, a = float(v.get("gyro_z_raw", "nan")), float(v.get("yaw_rate_attitude", "nan"))
        except ValueError:
            g = a = float("nan")
        if math.isfinite(g) and abs(g) > abs(max_gyro):
            max_gyro = g
        if math.isfinite(a) and abs(a) > abs(max_att):
            max_att = a
        time.sleep(0.1)
    turned = math.degrees(math.atan2(math.sin(pose(gw)["yaw"] - y0), math.cos(pose(gw)["yaw"] - y0)))
    sign_ok = turned > 30
    ratio = max_gyro / max_att if abs(max_att) > 0.1 else float("nan")
    unit = ("deg/s" if 40 < abs(ratio) < 80 else "rad/s" if 0.7 < abs(ratio) < 1.4 else "无法判断") if math.isfinite(ratio) else "无数据"
    print(f"  航向变化 {turned:+.0f}°（逆时针应为正）{'✓' if sign_ok else '✗ 方向反了或没转到'}")
    print(f"  陀螺仪 z 峰值 {max_gyro:.3f}，姿态求导峰值 {max_att:.3f} rad/s，比值 {ratio:.1f} → 单位 {unit}")
    out.append(f"## 2. 航向与陀螺仪\n\n- 手动逆时针转动，航向变化 {turned:+.0f}°：{'正确' if sign_ok else '**错误：改 rm_base_node.py 的 yaw 符号**'}\n"
               f"- 陀螺仪 z 原始峰值 {max_gyro:.3f}，姿态求导峰值 {max_att:.3f} rad/s，比值 {ratio:.1f}，判断单位：**{unit}**\n")


def step_tof(gw, out):
    print("\n[3] ToF：把每个 ToF 前面 1 m 内清空（或对着空旷处）。")
    ask("好了按 Enter：")
    text = gw.state()["nav"]["mcu"].get("tofText", "")
    print(f"  ToF 读数：{text or '（TOF_LAYOUT 为空，没有配置 ToF）'}")
    note = ask("前方实际情况（例：后 1 m 内无物 / 对着墙 0.5 m），回车跳过：")
    out.append(f"## 3. ToF\n\n- 读数：{text or '未配置'}\n- 现场：{note or '—'}\n"
               "- 若空旷时读数为“无数据”，说明 EP 用 0 表示无目标，需改 `tof.py` 的判断。\n")


def step_wheels(gw, out):
    print("\n[4] 车轮方向（车轮悬空，速度 0.10 m/s）")
    rows = []
    try:
        arm_and_start(gw, "请把车架空、四个车轮离地，周围无人。")
        for name, vx, w in (("前进", 0.1, 0.0), ("后退", -0.1, 0.0), ("左转", 0.0, 0.25), ("右转", 0.0, -0.25)):
            gw.must("setSpeed", 0.1)
            gw.hold(1.5, "manualDrive", vx, w)
            gw.hold(0.6)
            gw.release()                                  # locked while answering
            ok = yes(f"  刚才是{name}：四个轮子转的方向对吗？")
            rows.append((name, "正确" if ok else "**不对**"))
            if not ok:
                break
            if name != "右转":
                arm_and_start(gw, "车轮仍悬空、周围无人？")
    finally:                                              # results so far are kept even after an abort
        gw.stop()
        out.append("## 4. 车轮方向（悬空）\n\n| 动作 | 结果 |\n| --- | --- |\n" + "".join(f"| {a} | {b} |\n" for a, b in rows))


def drive_and_stop(gw, v, run_m):
    """Drive straight at v until about run_m, release, return (top speed, stop distance after release)."""
    gw.must("setSpeed", v, "high-speed-confirmed") if v > 0.5 else gw.must("setSpeed", v)
    p0, top = pose(gw), 0.0
    end = time.monotonic() + run_m / v + 3.0
    while time.monotonic() < end:
        st, s = gw.do("manualDrive", v, 0.0)
        if st != 200:
            raise Abort(f"行驶中被拒：{s.get('error', st)}")
        top = max(top, abs(s["nav"]["command"]["linear"]))
        p = s["nav"]["pose"]
        if p and math.dist((p0["x"], p0["y"]), (p["x"], p["y"])) >= run_m:
            break
        time.sleep(0.1)
    st, s = gw.do("manualDrive", 0.0, 0.0)               # release: explicit zero
    pr = s["nav"]["pose"] if st == 200 else pose(gw)
    last, still = pr, 0.0
    end = time.monotonic() + 5.0
    while time.monotonic() < end and still < 0.5:
        time.sleep(0.1)
        _, s = gw.do("heartbeat")
        p = s["nav"]["pose"]
        still = still + 0.1 if math.dist((last["x"], last["y"]), (p["x"], p["y"])) < 0.003 else 0.0
        last = p
    return top, math.dist((pr["x"], pr["y"]), (last["x"], last["y"])), math.dist((p0["x"], p0["y"]), (last["x"], last["y"]))


def step_stop(gw, out, speeds, run_m):
    print("\n[5] 停车距离：车在地面上，前方直线至少 " + f"{run_m + 2:.1f} m 空旷，周围无人。")
    rows = []
    try:
        for v in speeds:
            extra = "超过 0.5 m/s：确认有人随时能关 EP 电源。" if v > 0.5 else ""
            arm_and_start(gw, f"速度 {v:.2f} m/s：车放在起点，前方 {run_m + 2:.1f} m 内无人无物。{extra}")
            top, stop_m, total = drive_and_stop(gw, v, run_m)
            gw.stop()
            print(f"  {v:.2f} m/s：实际最高 {top:.2f} m/s，松手后滑行 {stop_m:.2f} m（里程计），总行程 {total:.2f} m")
            tape = ask("  用卷尺量的总行程（m，回车跳过）：")
            rows.append((v, top, stop_m, total, tape or "—"))
            ask("  把车放回起点后按 Enter（q 结束）：")
    finally:
        gw.stop()
        out.append("## 5. 停车距离（地面直线）\n\n| 设定 m/s | 实际最高 m/s | 松手后滑行 m（里程计） | 总行程 m（里程计） | 卷尺 m |\n"
                   "| --- | --- | --- | --- | --- |\n" + "".join(f"| {a:.2f} | {b:.2f} | {c:.2f} | {d:.2f} | {e} |\n" for a, b, c, d, e in rows))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default=os.environ.get("OPERATOR_URL", "http://127.0.0.1:8766"))
    ap.add_argument("--token-file", required=True, help="access.json of the gateway (its controller token is used)")
    ap.add_argument("--steps", default="link,yaw,tof,wheels,stop")
    ap.add_argument("--speeds", default="0.1,0.2,0.3,0.5")
    ap.add_argument("--run", type=float, default=1.0, help="metres driven before releasing, per speed step")
    ap.add_argument("--report", default=time.strftime("ep-bench-%Y%m%d-%H%M%S.md"))
    ap.add_argument("--allow-sim", action="store_true", help="also run against the simulation (for testing this tool)")
    args = ap.parse_args()
    with open(args.token_file, encoding="utf-8") as f:
        gw = Gateway(args.url, json.load(f)["controller"])
    speeds = [float(v) for v in args.speeds.split(",") if v.strip()]
    steps = [s.strip() for s in args.steps.split(",") if s.strip()]
    out = [f"# EP 台架检查 {time.strftime('%Y-%m-%d %H:%M')}\n"]
    code = 0
    try:
        mode = gw.state()["mode"]
        if mode != "hardware" and not args.allow_sim:
            raise Abort("网关是仿真模式；真车检查请连真车的网关（测试本工具时加 --allow-sim）")
        out.append(f"- 网关：{args.url}（{'实车' if mode == 'hardware' else '仿真'}）\n")
        for name in steps:
            {"link": lambda: step_link(gw, out), "yaw": lambda: step_yaw(gw, out), "tof": lambda: step_tof(gw, out),
             "wheels": lambda: step_wheels(gw, out), "stop": lambda: step_stop(gw, out, speeds, args.run)}[name]()
    except (Abort, KeyboardInterrupt, EOFError) as e:
        print(f"\n中止：{e or '操作者中止'}；已锁停。")
        out.append(f"\n**中止：{e or '操作者中止'}**\n")
        code = 1
    except Exception as e:                                    # never leave the car running on a bug
        print(f"\n出错：{e}；已锁停。")
        out.append(f"\n**出错：{e}**\n")
        code = 2
    finally:
        try:
            gw.stop()
        except Exception:
            pass
        with open(args.report, "w", encoding="utf-8") as f:
            f.write("\n".join(out))
        print(f"报告：{args.report}")
    return code


if __name__ == "__main__":
    sys.exit(main())
