"""LDROBOT LD19 (same packet as LD06): byte parser and rotation assembler. Pure Python, no ROS.

Packet (vendor development manual): 0x54 0x2C, speed u16 deg/s, start angle u16 (0.01 deg), 12 x {distance u16 mm,
intensity u8}, end angle u16, timestamp u16 ms, CRC-8 (poly 0x4D, init 0, MSB first) over the first 46 bytes.
Ported from the tested Kotlin implementation (nav-core Lidar.kt). The angle direction must be confirmed on the
delivered unit (parameter `clockwise`).

A rotation that is incomplete (lost packets leave a blind sector), spins outside the speed band or has a long gap is
dropped, never published: Nav2 then sees stale scan data and stops, which is the safe reading of "no data".
"""
from dataclasses import dataclass, field
import math
from typing import List, Optional, Sequence, Tuple

HEADER, VER_LEN, POINTS, PACKET_SIZE = 0x54, 0x2C, 12, 47
MAX_PACKET_SPAN_CDEG = 4500

_TABLE = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = ((_c << 1) ^ 0x4D) & 0xFF if _c & 0x80 else (_c << 1) & 0xFF
    _TABLE.append(_c)


def crc8(data: bytes) -> int:
    crc = 0
    for b in data:
        crc = _TABLE[(crc ^ b) & 0xFF]
    return crc


@dataclass(frozen=True)
class Packet:
    speed_deg_s: int
    start_deg: float
    end_deg: float
    timestamp_ms: int
    points: Tuple[Tuple[float, int, int], ...]  # (angle deg, distance mm, intensity)


def decode(b: bytes) -> Optional[Packet]:
    if len(b) != PACKET_SIZE or b[0] != HEADER or b[1] != VER_LEN or crc8(b[:46]) != b[46]:
        return None
    u16 = lambda o: b[o] | (b[o + 1] << 8)  # noqa: E731
    start, end = u16(4), u16(42)
    if start >= 36000 or end >= 36000:
        return None
    span = (end - start + 36000) % 36000
    if span > MAX_PACKET_SPAN_CDEG:
        return None
    step = span / (POINTS - 1)
    pts = tuple((((start + step * i) % 36000) / 100.0, u16(6 + 3 * i), b[8 + 3 * i]) for i in range(POINTS))
    return Packet(u16(2), start / 100.0, end / 100.0, u16(44), pts)


def encode(speed: int, start_cdeg: int, end_cdeg: int, timestamp: int, points: Sequence[Tuple[int, int]]) -> bytes:
    """Build a packet (simulation and tests)."""
    if len(points) != POINTS or not (0 <= start_cdeg < 36000 and 0 <= end_cdeg < 36000):
        raise ValueError("bad packet")
    b = bytearray(PACKET_SIZE)
    b[0], b[1] = HEADER, VER_LEN
    b[2:4] = speed.to_bytes(2, "little"); b[4:6] = start_cdeg.to_bytes(2, "little")
    for i, (d, q) in enumerate(points):
        b[6 + 3 * i:8 + 3 * i] = d.to_bytes(2, "little"); b[8 + 3 * i] = q
    b[42:44] = end_cdeg.to_bytes(2, "little"); b[44:46] = timestamp.to_bytes(2, "little")
    b[46] = crc8(bytes(b[:46]))
    return bytes(b)


class Parser:
    """Bounded byte-stream parser: resynchronises on the header after noise, partial packets or bad CRC."""

    def __init__(self):
        self._buf = bytearray()
        self.packets = 0
        self.crc_errors = 0

    def reset(self):
        self._buf.clear()

    def feed(self, data: bytes) -> List[Packet]:
        out = []
        for byte in data:
            self._buf.append(byte)
            while self._buf:
                if self._buf[0] != HEADER:
                    del self._buf[0]; continue
                if len(self._buf) >= 2 and self._buf[1] != VER_LEN:
                    del self._buf[0]; continue
                if len(self._buf) < PACKET_SIZE:
                    break
                p = decode(bytes(self._buf[:PACKET_SIZE]))
                if p is None:
                    self.crc_errors += 1
                    del self._buf[0]; continue
                self.packets += 1
                out.append(p)
                del self._buf[:PACKET_SIZE]
        return out


@dataclass
class Scan:
    """One rotation in ROS LaserScan form: bins counter-clockwise from -pi; inf = no return."""
    ranges: List[float]
    intensities: List[float]
    first_time: float
    period: float


class Assembler:
    def __init__(self, bins: int = 450, clockwise: bool = True, min_range: float = 0.05, max_range: float = 12.0,
                 min_intensity: int = 10, mask_deg: Sequence[Tuple[float, float]] = (), min_coverage_deg: float = 340.0,
                 speed_band: Tuple[int, int] = (1800, 4680), max_gap_s: float = 0.04):
        self.bins, self.clockwise = bins, clockwise
        self.min_range, self.max_range, self.min_intensity = min_range, max_range, min_intensity
        self.mask = [(a % 360.0, b % 360.0) for a, b in mask_deg]
        self.min_coverage, self.speed_band, self.max_gap = min_coverage_deg, speed_band, max_gap_s
        self.scans = 0
        self.dropped = 0
        self.last_drop_reason: Optional[str] = None
        self._reset_rotation()
        self._last_start = -1.0
        self._last_t: Optional[float] = None

    def _reset_rotation(self):
        self._ranges = [math.inf] * self.bins
        self._intens = [0.0] * self.bins
        self._coverage = 0.0
        self._first_t: Optional[float] = None
        self._broken = False

    def _masked(self, ros_deg: float) -> bool:
        a = ros_deg % 360.0
        return any((lo <= a <= hi) if lo <= hi else (a >= lo or a <= hi) for lo, hi in self.mask)

    def accept(self, p: Packet, t: float) -> Optional[Scan]:
        finished = None
        if self._last_start >= 0 and p.start_deg < self._last_start:
            finished = self._finish(t)
        if self._first_t is None:
            self._first_t = t
        if self._last_t is not None and (t < self._last_t or t - self._last_t > self.max_gap):
            self._broken, self.last_drop_reason = True, "雷达数据包间隔异常"
        if not (self.speed_band[0] <= p.speed_deg_s <= self.speed_band[1]):
            self._broken, self.last_drop_reason = True, f"雷达转速异常：{p.speed_deg_s}°/s"
        self._last_t, self._last_start = t, p.start_deg
        self._coverage += (p.end_deg - p.start_deg + 360) % 360 * POINTS / (POINTS - 1)
        for angle, dist_mm, q in p.points:
            r = dist_mm / 1000.0
            if dist_mm == 0 or q < self.min_intensity or r < self.min_range or r > self.max_range:
                continue
            ros = -angle if self.clockwise else angle          # ROS: counter-clockwise positive
            if self._masked(ros):
                continue
            a = math.radians(ros)
            a = math.atan2(math.sin(a), math.cos(a))           # (-pi, pi]
            i = int(round((a + math.pi) / (2 * math.pi) * self.bins)) % self.bins
            if r < self._ranges[i]:
                self._ranges[i], self._intens[i] = r, float(q)
        return finished

    def _finish(self, t: float) -> Optional[Scan]:
        ok = not self._broken and self._coverage >= self.min_coverage
        if not self._broken and not ok:
            self.last_drop_reason = f"雷达一圈不完整：{self._coverage:.0f}°"
        first = t if self._first_t is None else self._first_t
        scan = Scan(self._ranges, self._intens, first, max(1e-3, t - first)) if ok else None
        if ok:
            self.scans += 1
        else:
            self.dropped += 1
        self._reset_rotation()
        return scan


def simulate_rotation(distance_at: "callable", points_per_rotation: int = 456, speed: int = 3600, intensity: int = 200,
                      drop: Sequence[int] = (), clockwise: bool = True) -> List[bytes]:
    """Packets for one rotation; distance_at(ros_angle_rad) -> metres or None (tests and simulation)."""
    step = 36000.0 / points_per_rotation
    out = []
    for k in range(points_per_rotation // POINTS):
        pts = []
        for i in range(POINTS):
            deg = (k * POINTS + i) * step / 100.0
            ros = math.radians(-deg if clockwise else deg)
            d = distance_at(ros)
            pts.append((0 if d is None else max(1, min(65535, round(d * 1000))), intensity))
        start = round(k * POINTS * step) % 36000
        end = round((k * POINTS + POINTS - 1) * step) % 36000
        if k not in drop:
            out.append(encode(speed, start, end, (3 * k) % 30000, pts))
    return out
