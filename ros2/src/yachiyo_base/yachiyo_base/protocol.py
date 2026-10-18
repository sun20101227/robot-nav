"""Serial protocol v2 between the Pi and the ESP32 (docs/protocol-v2.md). Pure Python, no ROS.

Byte layout and rules mirror firmware/esp32/lib/robot_core/src/protocol.cpp and the Kotlin WireProtocol;
all three are pinned to the same golden vectors (firmware/esp32/tests/check_vectors.py).
"""
from dataclasses import dataclass, field
import struct
from typing import List, Optional

MAGIC = b"\xA5\x5A"
VERSION = 2
MAX_PAYLOAD = 48
STOP, ARM_REQUEST, VELOCITY, STATUS, CLEAR_REQUEST, START_REQUEST = 1, 2, 3, 4, 5, 6
VELOCITY_SIZE = 6
STATUS_SIZE = 48
MAX_AXIS_MMPS = 150
MAX_ANGULAR_MRADPS = 300
ULTRASONIC_COUNT = 8   # channel order below; front is covered by the lidar (plan v8.1)
WHEEL_COUNT = 4        # FL, FR, RL, RR
# Rear four (left corner, left, right, right corner) and two per side; channel i fires together with i+4, so each
# pair faces well apart: BLC/RF, BL/RB, BR/LB, BRC/LF.
ULTRASONIC_NAMES = ("BLC", "BL", "BR", "BRC", "RF", "RB", "LB", "LF")

STATE_LOCKED, STATE_IDLE, STATE_ARMED, STATE_RUNNING = 0, 1, 2, 3
FLAG_REMOTE_START_KEY, FLAG_ESTOP_RX_ONLINE, FLAG_ESTOP_RELEASED = 1, 2, 4
FLAG_DRIVE_FAULT, FLAG_HAL_READY, FLAG_IMU_VALID = 8, 16, 32

# Firmware Fault bits (safety.hpp), in bit order, explained for operators.
FAULT_TEXT = ("上电锁定", "会话变化", "收到停止命令", "控制指令超时", "测距无效或过期", "净距不足", "硬件未就绪",
              "急停按下", "驱动故障", "串口协议错误", "速度越限", "遥控启动钥匙关闭", "无线急停接收器离线", "碰撞开关触发",
              "车体倾斜或姿态传感器失效")


def crc16(data: bytes) -> int:
    """CRC16-CCITT-FALSE (poly 0x1021, init 0xFFFF), the same as the firmware."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def supported_header(kind: int, length: int) -> bool:
    if kind in (STOP, ARM_REQUEST, CLEAR_REQUEST, START_REQUEST):
        return length == 0
    if kind == VELOCITY:
        return length == VELOCITY_SIZE
    if kind == STATUS:
        return length == STATUS_SIZE
    return False


@dataclass(frozen=True)
class Frame:
    kind: int
    sequence: int
    session: int
    payload: bytes = b""

    def valid(self) -> bool:
        return (0 <= self.sequence <= 0xFFFFFFFF and 1 <= self.session <= 0xFFFFFFFF
                and supported_header(self.kind, len(self.payload)))


def encode(frame: Frame) -> bytes:
    if not frame.valid():
        raise ValueError("invalid or reserved frame")
    body = struct.pack("<BBHII", VERSION, frame.kind, len(frame.payload), frame.sequence, frame.session) + frame.payload
    return MAGIC + body + struct.pack("<H", crc16(body))


def decode(data: bytes) -> Optional[Frame]:
    if len(data) < 16 or data[:2] != MAGIC or data[2] != VERSION:
        return None
    length = struct.unpack_from("<H", data, 4)[0]
    if length > MAX_PAYLOAD or len(data) != length + 16:
        return None
    if crc16(data[2:-2]) != struct.unpack_from("<H", data, len(data) - 2)[0]:
        return None
    _, kind, _, sequence, session = struct.unpack_from("<BBHII", data, 2)
    frame = Frame(kind, sequence, session, bytes(data[14:-2]))
    return frame if frame.valid() else None


def _axis_ok(vx: int, vy: int, w: int) -> bool:
    return (-MAX_AXIS_MMPS <= vx <= MAX_AXIS_MMPS and -MAX_AXIS_MMPS <= vy <= MAX_AXIS_MMPS
            and -MAX_ANGULAR_MRADPS <= w <= MAX_ANGULAR_MRADPS)


def velocity(sequence: int, session: int, vx_mmps: int, vy_mmps: int, w_mradps: int) -> Frame:
    if not _axis_ok(vx_mmps, vy_mmps, w_mradps):
        raise ValueError("velocity out of protocol range")
    return Frame(VELOCITY, sequence, session, struct.pack("<hhh", vx_mmps, vy_mmps, w_mradps))


class FrameParser:
    """Bounded sliding parser: resynchronises after noise, bad CRC, unsupported headers or partial frames."""

    def __init__(self):
        self._buf = bytearray()

    def reset(self):
        self._buf.clear()

    def feed(self, data: bytes) -> List[Frame]:
        out: List[Frame] = []
        for byte in data:
            self._buf.append(byte)
            while len(self._buf) >= 2:
                if self._buf[0] != 0xA5 or self._buf[1] != 0x5A:
                    del self._buf[0]
                    continue
                if len(self._buf) < 6:
                    break
                length = self._buf[4] | (self._buf[5] << 8)
                if self._buf[2] != VERSION or length > MAX_PAYLOAD or not supported_header(self._buf[3], length):
                    del self._buf[0]
                    continue
                total = 16 + length
                if len(self._buf) < total:
                    break
                frame = decode(bytes(self._buf[:total]))
                if frame is None:
                    del self._buf[0]
                else:
                    out.append(frame)
                    del self._buf[:total]
        return out


@dataclass(frozen=True)
class Status:
    session: int
    sequence: int
    state: int
    flags: int
    faults: int
    ranges_mm: tuple
    valid_mask: int
    bumper_mask: int
    encoders: tuple
    mcu_ms: int
    pitch_mrad: int = 0
    roll_mrad: int = 0
    yaw_rate_mradps: int = 0

    def flag(self, bit: int) -> bool:
        return bool(self.flags & bit)

    def range_valid(self, i: int) -> bool:
        return bool(self.valid_mask & (1 << i))

    @property
    def running(self) -> bool:
        return self.state == STATE_RUNNING

    @property
    def imu_valid(self) -> bool:
        return self.flag(FLAG_IMU_VALID)

    def fault_text(self) -> str:
        names = [FAULT_TEXT[i] for i in range(len(FAULT_TEXT)) if self.faults & (1 << i)]
        unknown = self.faults & ~((1 << len(FAULT_TEXT)) - 1)
        if unknown:
            names.append(f"未知故障位 0x{unknown:04x}")
        return "、".join(names)


_STATUS = struct.Struct("<BBH8HBB4iIhhh")


def decode_status(frame: Frame) -> Optional[Status]:
    if frame.kind != STATUS or len(frame.payload) != STATUS_SIZE:
        return None
    f = _STATUS.unpack(frame.payload)
    if f[0] > STATE_RUNNING:
        return None
    return Status(frame.session, frame.sequence, f[0], f[1], f[2], tuple(f[3:11]), f[11], f[12], tuple(f[13:17]), f[17],
                  f[18], f[19], f[20])


def encode_status(s: Status) -> Frame:
    payload = _STATUS.pack(s.state, s.flags, s.faults, *s.ranges_mm, s.valid_mask, s.bumper_mask, *s.encoders, s.mcu_ms,
                           s.pitch_mrad, s.roll_mrad, s.yaw_rate_mradps)
    return Frame(STATUS, s.sequence, s.session, payload)
