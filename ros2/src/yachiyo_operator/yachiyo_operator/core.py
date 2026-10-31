"""Operating rules for the robot, independent of ROS and HTTP (ported from the Kotlin NavAuthority).

Identities: controller token (on-board screen / PC), observer token (read-only), assistant token (voice assistant,
propose and stop only), and paired phones (token issued once, only its hash kept). One control lease at a time:
controller 1.5 s, phone 0.5 s; a lease that is not renewed locks the robot. Any controller or phone can lock-stop
without holding the lease. Starting always ends with the physical start button on the robot.

The `robot` object is the ROS side (operator_gateway): stop/unlock/clear/arm/teleop/navigate/cancel and snapshot().
"""
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import math
import os
import secrets
import threading
import uuid
from typing import Callable, Dict, List, Optional

HEX64_CHARS = set("0123456789abcdef")


class AuthorityError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def is_hex64(s) -> bool:
    return isinstance(s, str) and len(s) == 64 and set(s) <= HEX64_CHARS


def new_token() -> str:
    return secrets.token_hex(32)


def sha256(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


@dataclass(frozen=True)
class Credentials:
    controller: str
    observer: str
    assistant: str

    def __post_init__(self):
        tokens = (self.controller, self.observer, self.assistant)
        if not all(is_hex64(t) for t in tokens) or len(set(tokens)) != 3:
            raise ValueError("凭据无效或重复")

    @staticmethod
    def _write_new(path: str, text: str):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # never overwrite
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)

    @classmethod
    def load_or_create(cls, data_dir: str) -> "Credentials":
        """access.json {controller, observer} and assistant.token; created once, never printed or replaced."""
        access, assistant = os.path.join(data_dir, "access.json"), os.path.join(data_dir, "assistant.token")
        if not os.path.exists(access):
            cls._write_new(access, json.dumps({"controller": new_token(), "observer": new_token()}, indent=2) + "\n")
        if not os.path.exists(assistant):
            cls._write_new(assistant, new_token() + "\n")
        try:
            with open(access, encoding="utf-8") as f:
                o = json.load(f)
            if set(o) != {"controller", "observer"}:
                raise ValueError
            with open(assistant, encoding="utf-8") as f:
                return cls(o["controller"], o["observer"], f.read().strip())
        except Exception as e:  # noqa: BLE001
            raise RuntimeError("凭据文件损坏，拒绝启动；请保留文件并人工恢复") from e


@dataclass(frozen=True)
class Identity:
    role: str          # controller | remote | observer | assistant
    key: str
    device_id: Optional[str] = None


@dataclass
class Lease:
    id: str
    owner: str
    role: str
    device_id: Optional[str]
    ttl_ms: int
    expires: int
    sequence: int = 0


@dataclass
class PairRequest:
    id: str
    device: str
    created: int
    approved: Optional[str] = None
    denied: bool = False


@dataclass
class Device:
    id: str
    name: str
    token_hash: str
    last_seen: int


@dataclass
class PendingGoal:
    id: str
    target: List[float]
    expires: int


def _str(v, what="字段") -> str:
    if not isinstance(v, str):
        raise AuthorityError(422, f"{what}应为字符串")
    return v


def _num(v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise AuthorityError(422, "字段应为有限数字")
    return float(v)


def _point(v) -> Optional[List[float]]:
    if not isinstance(v, list) or len(v) != 2:
        return None
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and abs(x) <= 1000 for x in v):
        return None
    return [float(v[0]), float(v[1])]


def _exact(body, keys, required=None):
    if not isinstance(body, dict):
        raise AuthorityError(422, "请求体应为对象")
    required = keys if required is None else required
    if any(k not in keys for k in body) or any(k not in body for k in required):
        raise AuthorityError(422, "请求字段缺失或包含未知字段")


class Authority:
    # Speed limit (outline speed |v| + |w|*R, m/s) chosen on the page within [MIN, ceiling]. Every boot starts at the
    # default; above HIGH the page must send a second confirmation. The base controller enforces it again.
    MIN_SPEED_MPS = 0.05
    HIGH_SPEED_MPS = 0.50
    ENVELOPE_RADIUS_M = 0.35
    TELEOP_RADPS = (0.30, 1.50)       # joystick turn rate: limit/R, kept within this range

    def __init__(self, robot, credentials: Credentials, now_ms: Callable[[], int], local_lease_ms: int = 1500,
                 remote_lease_ms: int = 500, simulation: bool = False, speed_default_mps: float = 0.10,
                 speed_ceiling_mps: float = 3.5):
        self.robot = robot
        if not 0 < speed_default_mps <= speed_ceiling_mps:
            raise ValueError("speed_default_mps must be in (0, speed_ceiling_mps]")
        self.speed_default, self.speed_ceiling = float(speed_default_mps), float(speed_ceiling_mps)
        self.speed = self.speed_default
        robot.set_speed_limit(self.speed)
        self.cred = credentials
        self.now = now_ms
        self.local_lease_ms, self.remote_lease_ms = local_lease_ms, remote_lease_ms
        self.simulation = simulation
        self.boot_id = str(uuid.uuid4())
        self.lock = threading.RLock()
        self.lease: Optional[Lease] = None
        self.pending_goal: Optional[PendingGoal] = None
        self.target: Optional[List[float]] = None
        self.target_yaw: Optional[float] = None
        self.start_pending = False        # slide done, waiting for the physical button, then navigate
        self.pair_code: Optional[str] = None
        self.pair_expires = 0
        self.pair_failures = 0
        self.pair_cooldown_until = 0
        self.pair_requests: Dict[str, PairRequest] = {}
        self.devices: Dict[str, Device] = {}
        self.rates: Dict[str, List[int]] = {}
        self.events: List[dict] = []
        self.message = "服务启动，保持锁停；请申请控制并人工清锁"
        self.prev_mcu: Optional[str] = None
        self.prev_nav: Optional[str] = None
        self.stop_requested = False       # our own stop explains the next MCU lock (until the next clear)

    # ---------- identity and rate limit ----------
    def identify(self, token) -> Optional[Identity]:
        if not is_hex64(token):
            return None
        with self.lock:
            if same(token, self.cred.controller):
                return Identity("controller", "controller")
            if same(token, self.cred.observer):
                return Identity("observer", "observer")
            if same(token, self.cred.assistant):
                return Identity("assistant", "assistant")
            h = sha256(token)
            for d in self.devices.values():
                if same(d.token_hash, h):
                    d.last_seen = self.now()
                    return Identity("remote", "device:" + d.id, d.id)
        return None

    def rate_limit(self, key: str, per_second: int):
        with self.lock:
            now = self.now()
            r = self.rates.get(key)
            if r is None or now - r[0] > 1000:
                self.rates[key] = [now, 1]
            elif r[1] + 1 > per_second:
                raise AuthorityError(429, "请求过于频繁")
            else:
                r[1] += 1

    # ---------- housekeeping ----------
    def _log(self, kind: str, message: str):
        self.events.append({"atMs": self.now(), "type": kind, "message": message})
        del self.events[:-200]

    def _stop(self, reason: str):
        self.start_pending = False
        self.stop_requested = True
        self.message = reason
        self.robot.stop(reason)

    def check(self) -> int:
        """Expire leases, proposals and pairing; also turns a pending start into navigation once the MCU runs."""
        now = self.now()
        if self.lease and now >= self.lease.expires:
            who = "手机" if self.lease.role == "remote" else "控制端"
            self._stop(f"控制租约已过期（{who}失联或停止续期），保持锁停")
            self.lease = None
            self.pending_goal = None
            self._log("lease-expired", "控制端失联，服务锁停")
        if self.pending_goal and now >= self.pending_goal.expires:
            self.pending_goal = None
        if self.pair_code and now >= self.pair_expires:
            self.pair_code = None
        for k in [k for k, r in self.pair_requests.items() if now - r.created > 120_000]:
            del self.pair_requests[k]
        s = self.robot.snapshot()
        mcu, nav = s.get("mcuState"), s.get("navState")
        if self.prev_mcu == "RUNNING" and mcu != "RUNNING":
            # The MCU locked on its own (ultrasonic, bumper, tilt, e-stop, link loss): drop the Nav2 goal so the car
            # does not resume when someone clears it.
            self.robot.cancel()
            self.start_pending = False
            if not self.stop_requested:
                self.message = f"下位机已停止运行（{s.get('mcuText') or mcu}）；需人工清锁、滑动启动并在车上屏按启动"
                self._log("mcu-lock", self.message)
        if self.prev_nav is not None and nav != self.prev_nav:
            if nav == "SUCCEEDED":
                self.message = "已到达目标"
            elif nav == "ABORTED":
                self.message = "导航失败：Nav2 无法到达目标，请重新选择目标或检查障碍"
            if nav in ("SUCCEEDED", "ABORTED"):
                self._log("navigate", self.message)
        self.prev_mcu, self.prev_nav = mcu, nav
        if self.start_pending and mcu == "RUNNING":
            self.start_pending = False
            if self.target is not None:
                self.robot.navigate(self.target[0], self.target[1], self.target_yaw)
                self.message = "已在车上屏启动，开始导航"
                self._log("navigate", "开始导航")
            else:
                self.message = "已启动，可按住摇杆遥控"
        return now

    def tick(self):
        with self.lock:
            self.check()

    # ---------- control ----------
    def acquire(self, ident: Identity, body) -> dict:
        if ident.role not in ("controller", "remote"):
            raise AuthorityError(403, "该身份不能申请控制")
        _exact(body, {"owner"})
        owner = _str(body["owner"]).strip()
        if not owner or len(owner) > 40 or any(ord(c) < 32 for c in owner):
            raise AuthorityError(422, "控制端名称须为1至40字符")
        with self.lock:
            now = self.check()
            if self.lease is not None:
                raise AuthorityError(409, "已有控制者，请等待释放或到期")
            self._stop("新控制租约已建立，仍需人工清锁")
            ttl = self.remote_lease_ms if ident.role == "remote" else self.local_lease_ms
            self.lease = Lease(str(uuid.uuid4()), owner, ident.role, ident.device_id, ttl, now + ttl)
            self._log("lease", f"{'手机' if ident.role == 'remote' else '控制端'}已建立控制租约，未授权运动")
            return {"bootId": self.boot_id, "leaseId": self.lease.id, "nextSequence": 1, "ttlMs": ttl}

    def command(self, ident: Identity, body) -> dict:
        if ident.role not in ("controller", "remote"):
            raise AuthorityError(403, "该身份不能控制")
        _exact(body, {"bootId", "leaseId", "sequence", "action", "args"}, {"bootId", "leaseId", "sequence", "action"})
        with self.lock:
            now = self.check()
            l = self.lease
            if body["bootId"] != self.boot_id or l is None or body["leaseId"] != l.id or l.role != ident.role or l.device_id != ident.device_id:
                raise AuthorityError(409, "控制会话已失效，请重新申请")
            seq = body["sequence"]
            if isinstance(seq, bool) or not isinstance(seq, (int, float)) or seq != int(seq) or seq <= l.sequence or seq <= 0:
                raise AuthorityError(409, "命令序号重复或乱序")
            l.sequence = int(seq)
            action = _str(body["action"], "action")
            args = body.get("args", [])
            if not isinstance(args, list):
                raise AuthorityError(422, "args必须为数组")

            def no_args():
                if args:
                    raise AuthorityError(422, "该操作不接受参数")
            if action in ("openPairing", "approvePairing", "denyPairing", "revokeDevice") and ident.role != "controller":
                raise AuthorityError(403, "只有车上屏可以管理配对")
            extra = None
            snap = self.robot.snapshot()
            if action == "heartbeat":
                no_args(); l.expires = now + l.ttl_ms
            elif action == "release":
                no_args(); self._stop("控制端主动释放"); self.lease = None
            elif action == "stop":
                no_args(); self._stop("操作者软件锁停，不是实体急停")
            elif action == "clearFaults":
                no_args()
                self.stop_requested = False
                self.robot.unlock()
                ok, msg = self.robot.clear()
                self.message = "已请求清锁（仍未启动）" if ok else f"清锁失败：{msg}"
            elif action == "selectTarget":
                if not 1 <= len(args) <= 2:
                    raise AuthorityError(422, "目标应为坐标及可选朝向")
                p = _point(args[0])
                if p is None:
                    raise AuthorityError(422, "目标应为两个有限坐标")
                self._require_clear(p, 422)
                self.target, self.target_yaw = p, (_num(args[1]) if len(args) == 2 else None)
                self.message = "目标已选择；滑动启动后在车上屏按启动"
            elif action in ("plan", "start"):
                # The old page sends plan then a slide start; both lead to "arm, then the physical button".
                if action == "start" and ident.role == "remote" and args != ["slide-confirmed"]:
                    raise AuthorityError(422, "手机启动需要滑动确认")
                if action == "start" and ident.role == "controller":
                    no_args()
                if action == "plan":
                    no_args()
                    if self.target is None:
                        raise AuthorityError(409, "请先在地图上选择目标")
                    self.message = "目标已就绪；滑动启动后在车上屏按启动"
                else:
                    if snap.get("mcuState") == "RUNNING":
                        if self.target is None:
                            raise AuthorityError(409, "请先在地图上选择目标")
                        self.robot.navigate(self.target[0], self.target[1], self.target_yaw)
                        self.message = "开始导航"
                    else:
                        ok, msg = self.robot.arm()
                        if not ok:
                            raise AuthorityError(409, f"下位机拒绝：{msg}")
                        self.start_pending = True
                        self.message = "请在车上屏按启动（只能在车上启动）"
            elif action == "startManual":
                no_args()
                if snap.get("mcuState") != "RUNNING":
                    ok, msg = self.robot.arm()
                    if not ok:
                        raise AuthorityError(409, f"下位机拒绝：{msg}")
                    self.target = None
                    self.start_pending = True
                    self.message = "请在车上屏按启动，然后按住摇杆遥控"
                else:
                    self.message = "可按住摇杆遥控"
            elif action == "pressStart":
                # The EP has no physical button; the on-board screen (controller role) is the start input.
                no_args()
                if ident.role != "controller":
                    raise AuthorityError(403, "只有车上屏可以启动")
                if snap.get("mcuState") != "ARMED":
                    raise AuthorityError(409, "当前不是待启动状态")
                ok, msg = self.robot.press_start()
                if not ok:
                    raise AuthorityError(409, f"启动失败：{msg}")
                self.message = "已启动"
            elif action == "manualDrive":
                if len(args) not in (2, 3) or (len(args) == 3 and _num(args[2]) != 0.0):
                    raise AuthorityError(422, "手动指令应为 [前后速度, 角速度]；四驱不能横移")
                vx, w = _num(args[0]), _num(args[1])
                if snap.get("mcuState") != "RUNNING":
                    raise AuthorityError(409, "下位机未运行：请先清锁、滑动启动并在车上屏按启动")
                self.robot.cancel()
                vmax, wmax = self._teleop_limits()
                self.robot.teleop(max(-vmax, min(vmax, vx)), max(-wmax, min(wmax, w)))
                l.expires = now + l.ttl_ms
            elif action == "setSpeed":
                if len(args) not in (1, 2) or (len(args) == 2 and args[1] != "high-speed-confirmed"):
                    raise AuthorityError(422, "速度指令应为 [m/s] 或 [m/s, \"high-speed-confirmed\"]")
                v = round(_num(args[0]), 2)
                if not self.MIN_SPEED_MPS <= v <= self.speed_ceiling:
                    raise AuthorityError(422, f"速度应在 {self.MIN_SPEED_MPS:.2f}–{self.speed_ceiling:.2f} m/s 之间")
                if v > self.HIGH_SPEED_MPS and len(args) != 2:
                    raise AuthorityError(422, f"超过 {self.HIGH_SPEED_MPS:.1f} m/s 需要在页面上二次确认")
                self.speed = v
                self.robot.set_speed_limit(v)
                self.message = f"速度上限已设为 {v:.2f} m/s"
                self._log("speed", self.message)
            elif action == "pause":
                no_args(); self.robot.cancel(); self.start_pending = False; self.message = "已暂停（导航已取消）"
            elif action == "acceptGoal":
                g = self.pending_goal
                if len(args) != 1 or g is None or args[0] != g.id:
                    raise AuthorityError(409, "目标提案已失效")
                self.pending_goal = None
                self._require_clear(g.target, 409)       # the map may have changed since the proposal
                self.target, self.target_yaw = list(g.target), None
                self.message = "已采纳助手提案；滑动启动后在车上屏按启动"
            elif action == "openPairing":
                no_args()
                if now < self.pair_cooldown_until:
                    raise AuthorityError(429, "配对尝试过多，请稍后再开放配对")
                self.pair_code = "".join(str(secrets.randbelow(10)) for _ in range(6))
                self.pair_expires, self.pair_failures = now + 60_000, 0
                extra = {"pairCode": self.pair_code, "expiresInMs": 60_000}
                self._log("pairing", "已开放手机配对 60 秒")
            elif action in ("approvePairing", "denyPairing"):
                r = self.pair_requests.get(args[0] if len(args) == 1 and isinstance(args[0], str) else "")
                if r is None:
                    raise AuthorityError(404, "配对请求不存在或已过期")
                if r.approved is not None or r.denied:
                    raise AuthorityError(409, "配对请求已处理")
                if action == "denyPairing":
                    r.denied = True
                else:
                    token = new_token()
                    d = Device(str(uuid.uuid4()), r.device, sha256(token), now)
                    self.devices[d.id] = d
                    r.approved, self.pair_code = token, None
                self._log("pairing", f"已{'拒绝' if r.denied else '允许'}手机 {r.device}")
            elif action == "revokeDevice":
                d = self.devices.pop(args[0] if len(args) == 1 and isinstance(args[0], str) else "", None)
                if d is None:
                    raise AuthorityError(404, "设备不存在")
                if self.lease and self.lease.device_id == d.id:
                    self._stop("已撤销正在控制的手机"); self.lease = None
            else:
                raise AuthorityError(422, "不允许的控制操作")
            if action not in ("heartbeat", "manualDrive"):
                self._log("control", action)
            st = self.state(ident)
            if extra:
                st["result"] = extra
            return st

    def soft_stop(self, ident: Identity, body) -> dict:
        """Any controller or phone may lock-stop at any time, without holding the lease."""
        if ident.role not in ("controller", "remote"):
            raise AuthorityError(403, "该身份不能锁停")
        _exact(body, set())
        with self.lock:
            self.check()
            self.pending_goal = None
            self.lease = None
            self._stop("手机请求软件锁停；不是实体急停" if ident.role == "remote" else "控制端软件锁停；不是实体急停")
            self._log("stop", "软件锁停并撤销控制租约")
            return self.state(ident)

    # ---------- pairing (unauthenticated; the transport rate-limits it globally) ----------
    def pair_request(self, body) -> dict:
        _exact(body, {"code", "device"})
        device = _str(body["device"]).strip()
        if not device or len(device) > 40 or any(ord(c) < 32 for c in device):
            raise AuthorityError(422, "设备名称须为1至40字符")
        with self.lock:
            now = self.check()
            if now < self.pair_cooldown_until:
                raise AuthorityError(429, "配对尝试过多，请稍后再试")
            code = self.pair_code
            if code is None or not same(_str(body["code"]), code):
                if code is not None:
                    self.pair_failures += 1
                    if self.pair_failures >= 5:
                        self.pair_code, self.pair_cooldown_until = None, now + 60_000
                raise AuthorityError(403, "配对码无效或已过期")
            if len(self.pair_requests) >= 8:
                raise AuthorityError(429, "待处理的配对请求过多")
            r = PairRequest(str(uuid.uuid4()), device, now)
            self.pair_requests[r.id] = r
            return {"requestId": r.id}

    def pair_status(self, body) -> dict:
        """The issued token is delivered exactly once, then forgotten (only its hash is kept)."""
        _exact(body, {"requestId"})
        with self.lock:
            self.check()
            r = self.pair_requests.get(_str(body["requestId"]))
            if r is None:
                raise AuthorityError(404, "配对请求不存在或已过期")
            if r.denied:
                del self.pair_requests[r.id]
                return {"status": "denied"}
            if r.approved is not None:
                del self.pair_requests[r.id]
                return {"status": "approved", "token": r.approved}
            return {"status": "pending"}

    # ---------- assistant (contract of tools/nav_client.py) ----------
    def assistant_state(self) -> dict:
        with self.lock:
            self.check()
            s = self.robot.snapshot()
            return {"bootId": self.boot_id, "configRevision": 0, "simulationOnly": self.simulation,
                    "hardwareEnabled": not self.simulation, "state": s.get("state", "LOCKED"), "reason": self.message,
                    "pose": s.get("pose"), "target": self.target, "pendingGoal": self._goal_view()}

    def propose_goal(self, body) -> dict:
        _exact(body, {"bootId", "configRevision", "target"})
        with self.lock:
            now = self.check()
            if body["bootId"] != self.boot_id:
                raise AuthorityError(409, "目标提案版本已失效")
            t = _point(body["target"])
            if t is None:
                raise AuthorityError(422, "目标须为有限坐标")
            self._require_clear(t, 422)
            self.pending_goal = PendingGoal(str(uuid.uuid4()), t, now + 30_000)
            self._log("goal-proposed", "收到助手目标提案，等待人工采纳；未授权运动")
        return self.assistant_state()

    def assistant_stop(self) -> dict:
        with self.lock:
            self.pending_goal = None
            self.lease = None
            self._stop("助手请求软件锁停；不是实体急停")
        return self.assistant_state()

    def _teleop_limits(self):
        lo, hi = self.TELEOP_RADPS
        return self.speed, max(lo, min(hi, self.speed / self.ENVELOPE_RADIUS_M))

    def _require_clear(self, point, status):
        """Every goal, picked on a page or proposed by the assistant, must leave room for the car on the map."""
        problem = self.robot.check_goal(point[0], point[1])
        if problem:
            raise AuthorityError(status, f"目标不可用：{problem}")

    # ---------- views ----------
    def _goal_view(self):
        g = self.pending_goal
        if g is None:
            return None
        return {"id": g.id, "bootId": self.boot_id, "configRevision": 0, "target": g.target,
                "remainingMs": max(0, g.expires - self.now())}

    def state(self, ident: Identity) -> dict:
        with self.lock:
            now = self.check()
            s = self.robot.snapshot()
            nav = dict(s)
            nav["reason"] = self.message
            nav["target"] = self.target
            nav["targetYaw"] = self.target_yaw
            nav["startPending"] = self.start_pending
            out = {"bootId": self.boot_id, "mode": "network-simulation" if self.simulation else "hardware",
                   "hardwareEnabled": not self.simulation, "nav": nav, "pendingGoal": self._goal_view(),
                   "you": {"role": ident.role, **({"deviceId": ident.device_id} if ident.device_id else {})},
                   "lease": None,
                   "speed": {"limitMps": self.speed, "defaultMps": self.speed_default, "ceilingMps": self.speed_ceiling,
                             "minMps": self.MIN_SPEED_MPS, "confirmAboveMps": self.HIGH_SPEED_MPS,
                             "teleopRadps": self._teleop_limits()[1]}}
            if self.lease:
                out["lease"] = {"owner": self.lease.owner, "role": self.lease.role,
                                "remainingMs": max(0, self.lease.expires - now),
                                "yours": self.lease.role == ident.role and self.lease.device_id == ident.device_id}
            if ident.role == "controller":
                out["pairing"] = {"requests": [{"id": r.id, "device": r.device} for r in self.pair_requests.values()
                                               if r.approved is None and not r.denied]}
                if self.pair_code:
                    out["pairing"].update({"code": self.pair_code, "remainingMs": max(0, self.pair_expires - now)})
                out["devices"] = [{"id": d.id, "name": d.name, "lastSeenAgoMs": now - d.last_seen} for d in self.devices.values()]
            return out

    def logs(self) -> dict:
        with self.lock:
            return {"logs": list(self.events), "nowMs": self.now()}   # same clock as atMs, for "n s ago"

    def capabilities(self, ident: Identity) -> dict:
        ops = {"assistant": ["get_navigation_state", "propose_navigation_goal", "stop_navigation"],
               "observer": ["read_state", "read_map"]}.get(ident.role, ["read_state", "read_map", "acquire_control", "control"])
        return {"apiVersion": "2.0", "mode": "network-simulation" if self.simulation else "hardware",
                "hardwareEnabled": not self.simulation, "role": ident.role, "operations": ops,
                "units": {"position": "m", "angle": "rad", "duration": "ms"},
                "limits": {"proposalTtlMs": 30000,
                           "controlLeaseMs": self.remote_lease_ms if ident.role == "remote" else self.local_lease_ms},
                "requiresHumanApproval": True}

    def shutdown(self):
        with self.lock:
            self.lease = None
            self._stop("服务正在关闭")
