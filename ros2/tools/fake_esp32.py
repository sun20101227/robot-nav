"""Serial-level ESP32 stand-in: lets the real robot.launch.py run without hardware (pty, protocol v2).

  python3 fake_esp32.py --link /tmp/fake-esp32 --report /tmp/fake-esp32.json
  ros2 launch yachiyo_bringup robot.launch.py port:=/tmp/fake-esp32 ...

Signals: SIGUSR1 = press the start button on the car; SIGUSR2 = unplug for 3 s, then plug in again (new session).
A test double, not the firmware: LOCKED at power-on and after every new session; CLEAR (estop released) -> IDLE;
ARM (from IDLE) -> ARMED; button (ARMED) -> RUNNING; STOP -> LOCKED; no valid frame for 250 ms -> LOCKED;
a velocity outside the 0.10 m/s outline envelope -> LOCKED. STATUS at 20 Hz; encoders follow the commanded speed.
The report file (rewritten every 0.1 s) lets tests see what reached the "MCU".
"""
import argparse
import json
import os
import random
import select
import signal
import struct
import sys
import time
import tty

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "yachiyo_base"))
from yachiyo_base import protocol as p  # noqa: E402

NAMES = {p.STATE_LOCKED: "LOCKED", p.STATE_IDLE: "IDLE", p.STATE_ARMED: "ARMED", p.STATE_RUNNING: "RUNNING"}
FAULT_POWER_ON, FAULT_STOP, FAULT_TIMEOUT, FAULT_SPEED = 1, 4, 8, 1 << 10
FLAGS = (p.FLAG_REMOTE_START_KEY | p.FLAG_ESTOP_RX_ONLINE | p.FLAG_ESTOP_RELEASED | p.FLAG_HAL_READY
         | p.FLAG_IMU_VALID)
TICKS_PER_M, TRACK_M, ENVELOPE_M = 2000.0, 0.45, 0.35


class FakeEsp32:
    def __init__(self, link, report):
        self.link, self.report_path = link, report
        self.master = None
        self.unplug_until = 0.0
        self.button = False
        self.unplug_requested = False
        self.counts = {"STOP": 0, "ARM": 0, "VELOCITY": 0, "CLEAR": 0, "nonzero": 0, "sessions": 0}
        self.events = []
        self.plug()

    def log(self, text):
        self.events.append(f"{time.monotonic():.2f} {text}")
        del self.events[:-60]

    def plug(self):
        self.master, slave = os.openpty()
        tty.setraw(slave)
        name = os.ttyname(slave)
        os.close(slave)            # the bridge opens the slave by name; master side stays here
        os.set_blocking(self.master, False)
        tmp = self.link + ".tmp"
        if os.path.lexists(tmp):
            os.unlink(tmp)
        os.symlink(name, tmp)
        os.replace(tmp, self.link)
        self.session = random.randint(1, 0xFFFFFFFF)
        self.state, self.faults = p.STATE_LOCKED, FAULT_POWER_ON
        self.seq_out, self.last_in_seq, self.last_frame = 0, -1, time.monotonic()
        self.cmd = (0, 0)
        self.enc = [0.0] * 4
        self.parser = p.FrameParser()
        self.counts["sessions"] += 1
        self.log(f"plugged {name} session {self.session:08x}")

    def unplug(self):
        os.close(self.master)
        self.master = None
        if os.path.lexists(self.link):
            os.unlink(self.link)
        self.unplug_until = time.monotonic() + 3.0
        self.log("unplugged")

    def set_state(self, state, fault=0):
        if state != self.state:
            self.log(f"{NAMES[self.state]} -> {NAMES[state]}")
        self.state = state
        if state == p.STATE_LOCKED:
            self.faults |= fault
            self.cmd = (0, 0)

    def on_frame(self, f, now):
        if f.session != self.session or f.sequence <= self.last_in_seq:
            return                                    # stale session or replay: ignored, as the firmware does
        self.last_in_seq, self.last_frame = f.sequence, now
        if f.kind == p.STOP:
            self.counts["STOP"] += 1
            self.set_state(p.STATE_LOCKED, FAULT_STOP)
        elif f.kind == p.CLEAR_REQUEST:
            self.counts["CLEAR"] += 1
            if self.state == p.STATE_LOCKED:
                self.faults = 0
                self.set_state(p.STATE_IDLE)
        elif f.kind == p.ARM_REQUEST:
            self.counts["ARM"] += 1
            if self.state == p.STATE_IDLE:
                self.set_state(p.STATE_ARMED)
        elif f.kind == p.VELOCITY:
            self.counts["VELOCITY"] += 1
            vx, _vy, w = struct.unpack("<hhh", f.payload)
            if vx or w:
                self.counts["nonzero"] += 1
                if self.state != p.STATE_RUNNING:
                    self.log(f"nonzero velocity while {NAMES[self.state]}: refused")
                    return
            if abs(vx) + abs(w) * ENVELOPE_M > 100.5:
                self.set_state(p.STATE_LOCKED, FAULT_SPEED)
                return
            self.cmd = (vx, w) if self.state == p.STATE_RUNNING else (0, 0)

    def step(self, dt, now):
        if self.state != p.STATE_LOCKED and now - self.last_frame > 0.25:
            self.set_state(p.STATE_LOCKED, FAULT_TIMEOUT)
        if self.button:
            self.button = False
            if self.state == p.STATE_ARMED:
                self.set_state(p.STATE_RUNNING)
        v, w = self.cmd[0] / 1000.0, self.cmd[1] / 1000.0
        left, right = v - w * TRACK_M / 2, v + w * TRACK_M / 2
        for i, s in enumerate((left, right, left, right)):        # FL FR RL RR
            self.enc[i] += s * dt * TICKS_PER_M

    def status_frame(self, now):
        def wrap(x):
            return (int(x) + 2 ** 31) % 2 ** 32 - 2 ** 31
        s = p.Status(self.session, self.seq_out, self.state, FLAGS, self.faults, (3000,) * 8, 0xFF, 0,
                     tuple(wrap(e) for e in self.enc), int(now * 1000) % 2 ** 32, 0, 0, self.cmd[1])
        self.seq_out += 1
        return p.encode(p.encode_status(s))

    def write_report(self):
        report = {"pid": os.getpid(), "plugged": self.master is not None, "session": self.session,
                  "state": NAMES[self.state], "faults": self.faults, "cmd": list(self.cmd),
                  "encoders": [round(e) for e in self.enc], "counts": self.counts, "events": self.events}
        tmp = self.report_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False)
        os.replace(tmp, self.report_path)

    def run(self):
        last = time.monotonic()
        next_status = next_report = last
        while True:
            now = time.monotonic()
            if self.unplug_requested:
                self.unplug_requested = False
                if self.master is not None:
                    self.unplug()
            if self.master is None:
                if now >= self.unplug_until:
                    self.plug()
                else:
                    time.sleep(0.02)
                    if now >= next_report:
                        next_report = now + 0.1
                        self.write_report()
                    continue
            r, _, _ = select.select([self.master], [], [], 0.01)
            if r:
                try:
                    data = os.read(self.master, 4096)
                except (BlockingIOError, OSError):
                    data = b""
                for f in self.parser.feed(data):
                    self.on_frame(f, now)
            self.step(now - last, now)
            last = now
            if now >= next_status:
                next_status = now + 0.05
                try:
                    os.write(self.master, self.status_frame(now))
                except (BlockingIOError, OSError):
                    pass                                  # nobody reading yet: the pty buffer is full
            if now >= next_report:
                next_report = now + 0.1
                self.write_report()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--link", default="/tmp/fake-esp32")
    ap.add_argument("--report", default="/tmp/fake-esp32.json")
    args = ap.parse_args()
    dev = FakeEsp32(args.link, args.report)
    signal.signal(signal.SIGUSR1, lambda *_: setattr(dev, "button", True))
    signal.signal(signal.SIGUSR2, lambda *_: setattr(dev, "unplug_requested", True))
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        dev.run()
    finally:
        if os.path.lexists(args.link):
            os.unlink(args.link)


if __name__ == "__main__":
    main()
