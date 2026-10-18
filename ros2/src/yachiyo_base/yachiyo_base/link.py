"""Pi side of the ESP32 link, independent of ROS so it can be unit-tested anywhere.

The MCU owns the session: the link adopts it from STATUS and never invents one. A new session (MCU reboot or
reconnect) is counted so the caller can stay locked. Commands are quantised toward zero (never faster than asked)
and must already satisfy the outline-speed envelope; the MCU enforces it again regardless.
"""
import math
from typing import Callable, List, Optional, Tuple

from . import protocol as p


def quantize(vx: float, vy: float, w: float, envelope_radius_m: float, max_envelope_mps: float = 0.10) -> Tuple[int, int, int]:
    """m/s and rad/s -> (mm/s, mm/s, mrad/s), each truncated toward zero; raises if the result breaks the envelope."""
    if not all(math.isfinite(v) for v in (vx, vy, w)):
        raise ValueError("non-finite command")
    cap = int(max_envelope_mps * 1000)
    qx = max(-cap, min(cap, int(vx * 1000)))
    qy = max(-cap, min(cap, int(vy * 1000)))
    qw = max(-p.MAX_ANGULAR_MRADPS, min(p.MAX_ANGULAR_MRADPS, int(w * 1000)))
    if math.hypot(qx, qy) + abs(qw) / 1000.0 * envelope_radius_m * 1000 > max_envelope_mps * 1000 + 1e-6:
        raise ValueError("command exceeds the outline-speed envelope")
    return qx, qy, qw


class Esp32Link:
    def __init__(self, write: Callable[[bytes], bool], envelope_radius_m: float, status_freshness_s: float = 0.2):
        self._write = write
        self.envelope_radius_m = envelope_radius_m
        self.status_freshness_s = status_freshness_s
        self._parser = p.FrameParser()
        self.session: Optional[int] = None
        self._next_sequence = 0
        self._last_status_sequence = -1
        self.last_status: Optional[p.Status] = None
        self.last_status_time: Optional[float] = None
        self.session_epoch = 0
        self.last_error: Optional[str] = None

    def feed(self, data: bytes, now: float) -> List[p.Status]:
        out = []
        for frame in self._parser.feed(data):
            status = p.decode_status(frame)
            if status is None:
                continue
            if status.session != self.session:
                self.session = status.session
                self._next_sequence = 0
                self._last_status_sequence = -1
                self.session_epoch += 1
            if status.sequence <= self._last_status_sequence:
                continue  # replayed or reordered report
            self._last_status_sequence = status.sequence
            self.last_status = status
            self.last_status_time = now
            out.append(status)
        return out

    def disconnect(self):
        self.session = None
        self.last_status = None
        self.last_status_time = None
        self._parser.reset()
        self.session_epoch += 1

    def status_fresh(self, now: float) -> bool:
        t = self.last_status_time
        return self.last_status is not None and t is not None and 0 <= now - t < self.status_freshness_s

    def _send(self, frame_for: Callable[[int, int], p.Frame]) -> bool:
        if self.session is None:
            self.last_error = "尚未收到下位机状态，无会话"
            return False
        if self._next_sequence > 0xFFFFFFFF:
            self.last_error = "会话序号耗尽，需要下位机新会话"
            return False
        frame = frame_for(self._next_sequence, self.session)
        self._next_sequence += 1
        ok = self._write(p.encode(frame))
        if not ok:
            self.last_error = "串口写入失败"
        return ok

    def send_stop(self) -> bool:
        return self._send(lambda q, s: p.Frame(p.STOP, q, s))

    def send_arm(self) -> bool:
        return self._send(lambda q, s: p.Frame(p.ARM_REQUEST, q, s))

    def send_clear(self) -> bool:
        return self._send(lambda q, s: p.Frame(p.CLEAR_REQUEST, q, s))

    def send_velocity(self, vx: float, vy: float, w: float) -> bool:
        qx, qy, qw = quantize(vx, vy, w, self.envelope_radius_m)
        return self._send(lambda q, s: p.velocity(q, s, qx, qy, qw))
