"""Unit tests for the ROS-independent parts of yachiyo_base (run with pytest or `python -m unittest`)."""
import math
import struct
import unittest

from yachiyo_base import protocol as p
from yachiyo_base.link import Esp32Link, quantize
from yachiyo_base.odometry import SkidOdometry

SESSION = 0x11223344
# Copied from firmware/esp32/tests/check_vectors.py (the shared golden vectors), not generated here.
VECTORS = (
    (p.STOP, 1, b"", "A5 5A 02 01 00 00 01 00 00 00 44 33 22 11 85 47"),
    (p.ARM_REQUEST, 2, b"", "A5 5A 02 02 00 00 02 00 00 00 44 33 22 11 0A F7"),
    (p.VELOCITY, 0x01020304, struct.pack("<hhh", 150, -150, -300),
     "A5 5A 02 03 06 00 04 03 02 01 44 33 22 11 96 00 6A FF D4 FE 06 BF"),
    (p.CLEAR_REQUEST, 5, b"", "A5 5A 02 05 00 00 05 00 00 00 44 33 22 11 AF 19"),
    (p.START_REQUEST, 6, b"", "A5 5A 02 06 00 00 06 00 00 00 44 33 22 11 20 A9"),
)
STATUS_HEX = ("A5 5A 02 04 30 00 07 00 00 00 44 33 22 11 03 37 02 01 01 00 F4 01 20 03 FF FF 00 00 B0 04 A0 0F "
              "FA 00 FD 02 FB FF FF FF 70 11 01 00 00 00 00 80 FF FF FF 7F FE FF FF FF 51 FF FF 7F 00 80 E7 E5")


def status_bytes(seq, session=77, encoders=(0, 0, 0, 0), state=p.STATE_IDLE, flags=0x37, yaw_rate=0):
    s = p.Status(session, seq, state, flags, 0, (1200,) * 8, 0xFF, 0, tuple(encoders), seq * 50, 0, 0, yaw_rate)
    return p.encode(p.encode_status(s))


class ProtocolTests(unittest.TestCase):
    def test_crc_standard_check(self):
        self.assertEqual(p.crc16(b"123456789"), 0x29B1)

    def test_golden_vectors(self):
        for kind, seq, payload, hexs in VECTORS:
            golden = bytes.fromhex(hexs)
            self.assertEqual(p.encode(p.Frame(kind, seq, SESSION, payload)), golden)
            self.assertEqual(p.decode(golden), p.Frame(kind, seq, SESSION, payload))
        self.assertEqual(p.encode(p.velocity(0x01020304, SESSION, 150, -150, -300)), bytes.fromhex(VECTORS[2][3]))

    def test_status_golden_with_imu(self):
        golden = bytes.fromhex(STATUS_HEX)
        s = p.decode_status(p.decode(golden))
        self.assertEqual(s.ranges_mm, (1, 500, 800, 65535, 0, 1200, 4000, 250))
        self.assertEqual(s.encoders, (-5, 70000, -2147483648, 2147483647))
        self.assertEqual((s.pitch_mrad, s.roll_mrad, s.yaw_rate_mradps), (-175, 32767, -32768))
        self.assertTrue(s.imu_valid and s.bumper_mask == 2 and s.range_valid(0) and not s.range_valid(1))
        self.assertEqual(p.encode(p.encode_status(s)), golden)
        self.assertEqual(s.fault_text(), "会话变化、驱动故障")  # 0x0102 = bits 1 and 8

    def test_rejections(self):
        golden = bytearray(bytes.fromhex(VECTORS[0][3]))
        for i in range(len(golden)):
            for bit in range(8):
                bad = bytearray(golden); bad[i] ^= 1 << bit
                self.assertIsNone(p.decode(bytes(bad)), f"byte {i} bit {bit}")
        with self.assertRaises(ValueError):
            p.velocity(1, 1, 151, 0, 0)
        with self.assertRaises(ValueError):
            p.encode(p.Frame(p.VELOCITY, 1, 1, b"\x00" * 4))  # v1 two-wheel payload
        with self.assertRaises(ValueError):
            p.encode(p.Frame(p.STOP, 1, 0))

    def test_parser_splits_noise_and_corruption(self):
        stream = bytes.fromhex("00 FF A5 A5 00 5A 7F") + b"".join(bytes.fromhex(v[3]) for v in VECTORS)
        for split in range(len(stream) + 1):
            parser = p.FrameParser()
            frames = parser.feed(stream[:split]) + parser.feed(stream[split:])
            self.assertEqual([f.kind for f in frames], [v[0] for v in VECTORS], f"split {split}")
        bad = bytearray(bytes.fromhex(VECTORS[0][3])); bad[-1] ^= 1
        parser = p.FrameParser()
        self.assertEqual(len(parser.feed(bytes(bad) + bytes.fromhex(VECTORS[1][3]))), 1)


class LinkTests(unittest.TestCase):
    def test_quantize_toward_zero_and_envelope(self):
        self.assertEqual(quantize(0.0999, 0.0, 0.0, 0.46), (99, 0, 0))
        self.assertEqual(quantize(-0.0599, 0.0, 0.0459, 0.46), (-59, 0, 45))
        with self.assertRaises(ValueError):
            quantize(0.1, 0.0, 0.1, 0.46)
        with self.assertRaises(ValueError):
            quantize(float("nan"), 0, 0, 0.46)

    def test_session_adoption_sequences_and_reconnect(self):
        sent = []
        link = Esp32Link(lambda b: sent.extend(p.FrameParser().feed(b)) or True, 0.46)
        self.assertFalse(link.send_stop())
        link.feed(status_bytes(0), 1.0)
        self.assertEqual(link.session, 77)
        self.assertTrue(link.status_fresh(1.1) and not link.status_fresh(1.3))
        link.send_stop(); link.send_velocity(0.05, 0.0, 0.0); link.send_arm(); link.send_clear()
        self.assertEqual([f.sequence for f in sent], [0, 1, 2, 3])
        self.assertTrue(all(f.session == 77 for f in sent))
        link.feed(status_bytes(0), 1.2)
        self.assertEqual(link.last_status_time, 1.0)  # replayed STATUS ignored
        link.feed(status_bytes(1, session=78), 1.3)
        self.assertEqual((link.session, link.session_epoch), (78, 2))


class OdometryTests(unittest.TestCase):
    def test_straight_and_wrap(self):
        o = SkidOdometry(1000.0, 0.4)
        o.feed((0, 0, 0, 0), 0.0)
        for i in range(1, 11):
            o.feed((100 * i,) * 4, 0.1 * i)
        self.assertAlmostEqual(o.state.x, 1.0); self.assertAlmostEqual(o.state.y, 0.0)
        w = SkidOdometry(1000.0, 0.4); top = (2**31 - 1) - 50  # int32 max minus 50
        w.feed((top,) * 4, 0.0); w.feed((-(2**31) + 49,) * 4, 0.1)
        self.assertAlmostEqual(w.state.x, 0.1)

    def test_gyro_drives_rotation_and_track_calibration(self):
        o = SkidOdometry(1000.0, 0.4)
        o.feed((0, 0, 0, 0), 0.0, 0.5)
        # Wheels say 0.08 m differential per step (0.2 rad by geometry); the gyro says 0.05 rad (scrub).
        for i in range(1, 41):
            o.feed((-40 * i, 40 * i, -40 * i, 40 * i), 0.1 * i, 0.5)
        self.assertTrue(o.state.gyro_used)
        self.assertAlmostEqual(o.state.yaw, math.atan2(math.sin(2.0), math.cos(2.0)), places=6)
        self.assertAlmostEqual(o.effective_track(), 0.4 * 8.0 / 2.0, places=6)  # wheels turned 4x the gyro
        g = SkidOdometry(1000.0, 0.4); g.feed((0, 0, 0, 0), 0.0, 0.5); g.feed((-20, 20, -20, 20), 0.5, 0.5)
        self.assertFalse(g.state.gyro_used)  # gap over 200 ms falls back to the wheels
        self.assertAlmostEqual(g.state.yaw, 0.04 / 0.4)

    def test_side_mismatch_and_jump(self):
        o = SkidOdometry(1000.0, 0.4)
        o.feed((0, 0, 0, 0), 0.0)
        for i in range(1, 11):
            o.feed((100 * i, 100 * i, 90 * i, 100 * i), 0.1 * i)  # rear-left wheel lagging 10 %
        self.assertEqual(o.side_mismatch(), "左侧前后轮转动不一致")
        resets = o.resets
        o.feed((10**6,) * 4, 1.1)
        self.assertEqual(o.resets, resets + 1)


if __name__ == "__main__":
    unittest.main()
