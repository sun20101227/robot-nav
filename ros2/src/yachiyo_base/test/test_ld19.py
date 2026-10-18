"""LD19 parser and rotation assembler (pure Python). Run: python test/test_ld19.py"""
import math
import unittest

from yachiyo_base import ld19


def bitwise_crc8(data: bytes) -> int:
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0x4D) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def feed_rotation(asm, packets, t0, period=0.1):
    out = []
    for k, pkt in enumerate(packets):
        p = ld19.decode(pkt)
        r = asm.accept(p, t0 + period * k / len(packets))
        if r is not None:
            out.append(r)
    return out


def left_object(a):
    """An object 1 m away on the robot's left (+90 deg, ROS convention), 3 m everywhere else."""
    return 1.0 if abs(math.atan2(math.sin(a - math.pi / 2), math.cos(a - math.pi / 2))) < 0.1 else 3.0


class Ld19Tests(unittest.TestCase):
    def test_crc_table_head_and_oracle(self):
        for i, v in enumerate((0x00, 0x4D, 0x9A, 0xD7, 0x79, 0x34, 0xE3, 0xAE)):
            self.assertEqual(ld19.crc8(bytes([i])), v)
        data = bytes(range(46))
        self.assertEqual(ld19.crc8(data), bitwise_crc8(data))

    def test_roundtrip_and_wrap(self):
        pts = [(1000 + i, 100 + i) for i in range(12)]
        p = ld19.decode(ld19.encode(3600, 35500, 400, 123, pts))
        self.assertAlmostEqual(p.start_deg, 355.0); self.assertAlmostEqual(p.points[11][0], 4.0)
        self.assertAlmostEqual(p.points[7][0], (35500 + 900 / 11 * 7 - 36000) / 100)
        self.assertEqual([q[1] for q in p.points], list(range(1000, 1012)))
        bad = bytearray(ld19.encode(3600, 100, 200, 0, pts)); bad[10] ^= 1
        self.assertIsNone(ld19.decode(bytes(bad)))
        self.assertIsNone(ld19.decode(ld19.encode(3600, 0, 9000, 0, pts)))  # 90 deg packet is corrupt

    def test_parser_resync_and_splits(self):
        pts = [(500, 50)] * 12
        a, b = ld19.encode(3600, 0, 860, 1, pts), ld19.encode(3600, 947, 1807, 2, pts)
        corrupt = bytearray(a); corrupt[20] ^= 1
        stream = bytes([0x54, 0x00, 0x12, 0x54, 0x2C]) + bytes(corrupt) + a + b
        for split in range(len(stream) + 1):
            parser = ld19.Parser()
            got = parser.feed(stream[:split]) + parser.feed(stream[split:])
            self.assertEqual([p.timestamp_ms for p in got], [1, 2], f"split {split}")

    def test_rotation_direction_and_bins(self):
        rot = ld19.simulate_rotation(left_object)
        asm = ld19.Assembler()
        self.assertEqual(feed_rotation(asm, rot, 0.0), [])
        scans = feed_rotation(asm, rot, 0.1)
        self.assertEqual(len(scans), 1)
        s = scans[0]
        left = int(round((math.pi / 2 + math.pi) / (2 * math.pi) * asm.bins)) % asm.bins
        right = int(round((-math.pi / 2 + math.pi) / (2 * math.pi) * asm.bins)) % asm.bins
        self.assertAlmostEqual(min(s.ranges[left - 2:left + 3]), 1.0, places=3)
        self.assertAlmostEqual(min(s.ranges[right - 2:right + 3]), 3.0, places=3)
        self.assertAlmostEqual(s.first_time, 0.0)
        # A wrong direction setting mirrors the scan: the object appears on the right.
        wrong = ld19.Assembler(clockwise=False)
        feed_rotation(wrong, rot, 0.0)
        m = feed_rotation(wrong, rot, 0.1)[0]
        self.assertAlmostEqual(min(m.ranges[right - 2:right + 3]), 1.0, places=3)

    def test_loss_speed_gap_and_mask(self):
        asm = ld19.Assembler()
        feed_rotation(asm, ld19.simulate_rotation(left_object), 0.0)
        self.assertEqual(len(feed_rotation(asm, ld19.simulate_rotation(left_object, drop=(5, 6, 7)), 0.1)), 1)
        self.assertEqual(feed_rotation(asm, ld19.simulate_rotation(left_object), 0.2), [])
        self.assertIn("不完整", asm.last_drop_reason)
        slow = ld19.Assembler()
        feed_rotation(slow, ld19.simulate_rotation(left_object, speed=1000), 0.0)
        self.assertEqual(feed_rotation(slow, ld19.simulate_rotation(left_object, speed=1000), 0.36), [])
        self.assertIn("转速", slow.last_drop_reason)
        gap = ld19.Assembler()
        rot = ld19.simulate_rotation(left_object)
        for k, pkt in enumerate(rot):
            gap.accept(ld19.decode(pkt), k * 0.1 / len(rot) + (0.06 if k >= 19 else 0.0))
        self.assertEqual(feed_rotation(gap, rot, 0.17), [])
        self.assertIn("间隔", gap.last_drop_reason)
        masked = ld19.Assembler(mask_deg=[(80, 100)])
        feed_rotation(masked, ld19.simulate_rotation(left_object), 0.0)
        s = feed_rotation(masked, ld19.simulate_rotation(left_object), 0.1)[0]
        left = int(round((math.pi / 2 + math.pi) / (2 * math.pi) * masked.bins)) % masked.bins
        self.assertTrue(all(math.isinf(r) for r in s.ranges[left - 2:left + 3]))


if __name__ == "__main__":
    unittest.main()
