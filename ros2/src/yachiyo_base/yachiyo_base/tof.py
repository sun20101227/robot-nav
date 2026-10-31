"""EP ToF distance sensors as a last-line speed veto in the base controller. Pure Python (no ROS).

The EP reports up to four ToF readings (mm) in the order of its sensor ports. Which ports are fitted, and where, is
configuration (`tof_layout`), so an unfitted port can never block the car. For every fitted sensor the speed
*towards* it is capped so the car can still stop in front of what it sees:

    stop distance(v) = margin + v * latency + v^2 / (2 * decel)

Moving away is never limited. A fitted sensor that reads nothing valid, or nothing recent, blocks motion towards its
side only (fail safe without trapping the car).
"""
from dataclasses import dataclass
import math
from typing import List, Optional, Sequence, Tuple

MIN_M, MAX_M = 0.05, 10.0          # EP ToF measuring range (about 0.1-10 m); outside it a reading is not trusted
STALE_S = 0.5


@dataclass(frozen=True)
class Slot:
    port: int          # index in the SDK's distance[4]
    name: str          # e.g. "rear" -> topic range/tof_rear, frame tof_rear
    x: float
    y: float
    yaw: float         # rad, facing direction in base_link


def parse_layout(text: str) -> List[Slot]:
    """"name:x:y:yaw_deg" per SDK port, comma separated; "-" or "" skips a port. Example (one ToF on port 2, rear):
    "-,rear:-0.16:0:180". Raises ValueError on anything malformed so a typo cannot silently disable protection."""
    slots: List[Slot] = []
    if not text.strip():
        return slots
    parts = [p.strip() for p in text.split(",")]
    if len(parts) > 4:
        raise ValueError("tof_layout: the EP has at most 4 ToF ports")
    names = set()
    for port, part in enumerate(parts):
        if part in ("", "-"):
            continue
        f = part.split(":")
        if len(f) != 4 or not f[0].isidentifier() or f[0] in names:
            raise ValueError(f"tof_layout entry {port + 1} must be name:x:y:yaw_deg with a unique name, got {part!r}")
        x, y, yaw = (float(v) for v in f[1:])
        if not all(math.isfinite(v) for v in (x, y, yaw)):
            raise ValueError(f"tof_layout entry {port + 1} has a non-finite number")
        names.add(f[0])
        slots.append(Slot(port, f[0], x, y, math.radians(yaw)))
    return slots


@dataclass
class Veto:
    margin_m: float = 0.25
    latency_s: float = 0.3
    decel_mps2: float = 1.0        # conservative until the EP's braking is measured

    def stop_distance(self, v: float) -> float:
        v = max(0.0, v)
        return self.margin_m + v * self.latency_s + v * v / (2 * self.decel_mps2)

    def max_approach(self, distance: float) -> float:
        """Largest approach speed whose stop distance still fits in `distance`."""
        room = distance - self.margin_m
        if room <= 0:
            return 0.0
        a, l = self.decel_mps2, self.latency_s
        return a * (-l + math.sqrt(l * l + 2 * room / a))

    def limit(self, vx: float, slots: Sequence[Slot], readings: Sequence[Tuple[Optional[float], float]],
              now: float) -> Tuple[float, str]:
        """Caps forward/backward speed vx (m/s). readings[i] = (metres or None, time) for slots[i].
        Returns (vx allowed, reason or "")."""
        allowed, reason = vx, ""
        for slot, (dist, t) in zip(slots, readings):
            towards = vx * math.cos(slot.yaw)          # speed component towards what this sensor faces
            if towards <= 1e-3:
                continue
            valid = dist is not None and MIN_M <= dist <= MAX_M and 0 <= now - t < STALE_S
            cap = self.max_approach(dist) if valid else 0.0
            if towards > cap:
                scaled = cap / abs(math.cos(slot.yaw))
                if abs(scaled) < abs(allowed):
                    allowed = math.copysign(scaled, vx)
                    reason = (f"ToF {slot.name} {dist:.2f} m：限速 {scaled:.2f} m/s" if valid
                              else f"ToF {slot.name} 无有效读数：不许朝该方向走")
        return allowed, reason


def to_metres(mm) -> Optional[float]:
    """SDK reading (mm) -> metres, or None when it is not a usable number."""
    try:
        v = float(mm) / 1000.0
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) and v > 0 else None
