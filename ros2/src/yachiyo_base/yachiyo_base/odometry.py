"""Four-wheel skid-steer odometry with gyro-aided rotation. Pure Python, no ROS.

Translation comes from the wheels (mean of each side); rotation comes from the IMU gyro when it is valid, because
a skid-steer base scrubs its tyres sideways whenever it turns and the wheel-derived angle is unreliable. The ratio
between the two gives the effective track width for calibration. Encoder counts are signed 32-bit and may wrap.
"""
from dataclasses import dataclass
import math
from typing import Optional, Sequence


def wrap_angle(a: float) -> float:
    return math.atan2(math.sin(a), math.cos(a))


def _delta(now: int, before: int) -> int:
    """Difference of two signed 32-bit counters modulo 2^32 (a wrap is an ordinary small step)."""
    d = (now - before) & 0xFFFFFFFF
    return d - (1 << 32) if d >= (1 << 31) else d


@dataclass
class OdomState:
    x: float = 0.0
    y: float = 0.0
    yaw: float = 0.0
    v: float = 0.0          # m/s, forward
    w: float = 0.0          # rad/s, as integrated (gyro when valid)
    w_wheels: float = 0.0   # rad/s, from the wheels alone (diagnostic)
    gyro_used: bool = False


class SkidOdometry:
    """Encoder order FL, FR, RL, RR (protocol v2 STATUS)."""

    def __init__(self, ticks_per_metre: float, track_m: float, max_step_m: float = 0.2, max_gap_s: float = 0.2,
                 side_mismatch_m: float = 0.05):
        if not (ticks_per_metre > 0 and track_m > 0):
            raise ValueError("ticks_per_metre and track_m must be positive")
        self.ticks_per_metre = ticks_per_metre
        self.track_m = track_m
        self.max_step_m = max_step_m
        self.max_gap_s = max_gap_s
        self.side_mismatch_m = side_mismatch_m
        self.state = OdomState()
        self.resets = 0
        self._last: Optional[Sequence[int]] = None
        self._last_t: Optional[float] = None
        self._last_rate: Optional[float] = None
        # Accumulators for diagnostics.
        self._wheel_turn = 0.0
        self._gyro_turn = 0.0
        self._front_rear = [0.0, 0.0]   # left side, right side: |front - rear| accumulated travel difference

    def reset(self):
        self.state = OdomState()
        self._last = None
        self._last_t = None
        self._last_rate = None
        self.resets += 1

    def feed(self, encoders: Sequence[int], t: float, yaw_rate: Optional[float] = None) -> OdomState:
        if len(encoders) != 4:
            raise ValueError("four encoder counts expected")
        rate = yaw_rate if yaw_rate is not None and math.isfinite(yaw_rate) else None
        prev, prev_t, prev_rate = self._last, self._last_t, self._last_rate
        self._last, self._last_t, self._last_rate = tuple(encoders), t, rate
        if prev is None or prev_t is None:
            return self.state
        dt = t - prev_t
        d = [_delta(encoders[i], prev[i]) / self.ticks_per_metre for i in range(4)]
        if dt <= 0 or any(abs(x) > self.max_step_m for x in d):
            # Clock trouble or a counter jump: restart the frame rather than integrate garbage.
            self.reset()
            self._last, self._last_t, self._last_rate = tuple(encoders), t, rate
            return self.state
        fl, fr, rl, rr = d
        left, right = (fl + rl) / 2, (fr + rr) / 2
        ds = (left + right) / 2
        dth_wheels = (right - left) / self.track_m
        gyro = rate is not None and prev_rate is not None and dt <= self.max_gap_s
        dth = (rate + prev_rate) / 2 * dt if gyro else dth_wheels
        mid = self.state.yaw + dth / 2
        s = self.state
        s.x += ds * math.cos(mid)
        s.y += ds * math.sin(mid)
        s.yaw = wrap_angle(s.yaw + dth)
        s.v, s.w, s.w_wheels, s.gyro_used = ds / dt, dth / dt, dth_wheels / dt, gyro
        if gyro:
            self._wheel_turn += dth_wheels
            self._gyro_turn += dth
        self._front_rear[0] += abs(fl - rl)
        self._front_rear[1] += abs(fr - rr)
        return s

    def effective_track(self) -> Optional[float]:
        """Track width that would make the wheels agree with the gyro (needs at least ~1 rad of turning)."""
        if abs(self._gyro_turn) < 1.0:
            return None
        return self.track_m * self._wheel_turn / self._gyro_turn

    def side_mismatch(self) -> Optional[str]:
        """Front and rear wheel of one side disagreeing by more than side_mismatch_m (a slipping or stalled wheel)."""
        names = ("左侧", "右侧")
        bad = [names[i] for i in range(2) if self._front_rear[i] > self.side_mismatch_m]
        return "、".join(bad) + "前后轮转动不一致" if bad else None

    def clear_diagnostics(self):
        self._wheel_turn = self._gyro_turn = 0.0
        self._front_rear = [0.0, 0.0]
