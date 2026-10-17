"""Independent wire-vector oracle for protocol v2 (docs/protocol-v2.md).
Not a replacement for native C++ execution. Standard library only.
"""
import binascii
import struct
import sys

SESSION = 0x11223344
VERSION = 2

# STATUS: state, flags, faults, 8 x clearance mm, valid mask, bumper mask, 4 x encoder, MCU clock,
# pitch mrad, roll mrad, yaw rate mrad/s (IMU).
STATUS_FIELDS = (3, 0x37, 0x0102, 1, 500, 800, 65535, 0, 1200, 4000, 250, 0xFD, 0x02, -5, 70000, -2147483648, 2147483647, 0xFFFFFFFE,
                 -175, 32767, -32768)
STATUS_PAYLOAD = struct.pack("<BBH8HBB4iIhhh", *STATUS_FIELDS)

VECTORS = (
    (1, 1, b"", "A5 5A 02 01 00 00 01 00 00 00 44 33 22 11 85 47"),
    (2, 2, b"", "A5 5A 02 02 00 00 02 00 00 00 44 33 22 11 0A F7"),
    (3, 0x01020304, struct.pack("<hhh", 150, -150, -300),
     "A5 5A 02 03 06 00 04 03 02 01 44 33 22 11 96 00 6A FF D4 FE 06 BF"),
    (5, 5, b"", "A5 5A 02 05 00 00 05 00 00 00 44 33 22 11 AF 19"),
    (6, 6, b"", "A5 5A 02 06 00 00 06 00 00 00 44 33 22 11 20 A9"),
    (4, 7, STATUS_PAYLOAD,
     "A5 5A 02 04 30 00 07 00 00 00 44 33 22 11 03 37 02 01 01 00 F4 01 20 03 FF FF 00 00 B0 04 A0 0F "
     "FA 00 FD 02 FB FF FF FF 70 11 01 00 00 00 00 80 FF FF FF 7F FE FF FF FF 51 FF FF 7F 00 80 E7 E5"),
)


def bitwise_crc(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ (0x1021 if crc & 0x8000 else 0)) & 0xFFFF
    return crc


def encode(kind, seq, payload):
    body = struct.pack("<BBHII", VERSION, kind, len(payload), seq, SESSION) + payload
    crc = binascii.crc_hqx(body, 0xFFFF)
    assert bitwise_crc(body) == crc
    return b"\xA5\x5A" + body + struct.pack("<H", crc)


def main():
    assert binascii.crc_hqx(b"123456789", 0xFFFF) == 0x29B1
    assert len(STATUS_PAYLOAD) == 48
    regenerate = "--print" in sys.argv
    for kind, seq, payload, expected in VECTORS:
        encoded = encode(kind, seq, payload)
        assert len(encoded) == 14 + len(payload) + 2 and len(encoded) <= 64
        if not regenerate:
            assert encoded == bytes.fromhex(expected), (kind, encoded.hex(" ").upper())
        print(f"PASS type={kind}: {encoded.hex(' ').upper()}")
    print("PASS: 6 independent Python wire vectors (protocol v2); C++ native tests are separate.")


if __name__ == "__main__":
    main()
