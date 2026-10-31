"""Local UI preview: the real operator gateway + a fake robot, loopback only.

Run from the repository root:

    python ros2/tools/ui_preview.py

Then open http://127.0.0.1:8899/ and log in with the preview password shown on start.
This exists so the page can be reviewed and tested without ROS, Nav2 or an EP. It never
binds a non-loopback address, and its password/tokens are deliberately fake.
"""
from __future__ import annotations

import argparse
import base64
import math
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "ros2" / "src" / "yachiyo_operator"))

from yachiyo_operator.core import Authority, Credentials  # noqa: E402
from yachiyo_operator.http_api import Gateway  # noqa: E402

WEB = ROOT / "ros2" / "src" / "yachiyo_operator" / "web"
CONTROLLER = "a" * 64
OBSERVER = "b" * 64
ASSISTANT = "c" * 64
PASSWORD = "demo1234"

W, H, RES = 240, 160, 0.05
ORIGIN = (-6.0, -4.0)


def build_cells():
    """A small mapped site: unknown outside, free room, walls with doorway gaps, inflated borders."""
    cells = [-1] * (W * H)

    def wall(row, col):
        if 0 <= row < H and 0 <= col < W:
            cells[row * W + col] = 100

    # Free floor.
    for row in range(4, H - 4):
        for col in range(4, W - 4):
            cells[row * W + col] = 0

    # Outer wall.
    for col in range(4, W - 4):
        wall(4, col)
        wall(H - 5, col)
    for row in range(4, H - 4):
        wall(row, 4)
        wall(row, W - 5)

    # Vertical divider with a doorway.
    for row in range(24, 120):
        if not (66 <= row <= 78):
            wall(row, 118)

    # Horizontal divider with a doorway.
    for col in range(24, 96):
        if not (52 <= col <= 64):
            wall(96, col)

    # A block in the middle of the right room.
    for row in range(46, 62):
        for col in range(158, 176):
            wall(row, col)

    walls = [(i // W, i % W) for i, v in enumerate(cells) if v == 100]
    for row, col in walls:
        for dr in range(-3, 4):
            for dc in range(-3, 4):
                r, c = row + dr, col + dc
                if 0 <= r < H and 0 <= c < W and cells[r * W + c] >= 0:
                    k = max(abs(dr), abs(dc))
                    cost = (0, 92, 72, 48)[k]
                    if cells[r * W + c] < cost:
                        cells[r * W + c] = cost
    return cells


CELLS = build_cells()
MAP = {
    "revision": 1,
    "source": "map",
    "robot": {"lengthM": 0.32, "widthM": 0.24, "axleFromRearM": 0.16, "envelopeRadiusM": 0.35},
    "manualEnabled": True,
    "width": W,
    "height": H,
    "resolution": RES,
    "origin": [ORIGIN[0], ORIGIN[1], 0.0],
    "cells": base64.b64encode(bytes(255 if c < 0 else min(c, 100) for c in CELLS)).decode("ascii"),
}


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


class FakeRobot:
    def __init__(self):
        self.state = "LOCKED"
        self.x, self.y, self.yaw = 0.8, 0.4, 0.2
        self.nav_state = "IDLE"
        self.nav_start = 0.0
        self.nav_goal = None
        self.path = []
        self.command = (0.0, 0.0)
        self.vy = 0.0
        self.last_teleop = -10.0
        self.last_tick = time.monotonic()
        self.battery = 86

    # ---- gateway interface ----
    def stop(self, reason):
        self.state, self.nav_state, self.command = "LOCKED", "IDLE", (0.0, 0.0)
        self.path = []

    def unlock(self):
        return True

    def clear(self):
        if self.state != "LOCKED":
            return True, f"当前状态：{self.state}"
        self.state = "IDLE"
        return True, "清锁成功"

    def arm(self):
        if self.state != "IDLE":
            return False, f"当前状态：{self.state}，不能布防"
        self.state = "ARMED"
        return True, "布防成功；请在车上屏按启动"

    def press_start(self):
        if self.state != "ARMED":
            return False, f"当前状态：{self.state}，不能启动"
        self.state = "RUNNING"
        return True, "已启动"

    def teleop(self, vx, w, vy=0.0):
        self.command = (float(vx), float(w))
        self.vy = float(vy)
        self.last_teleop = time.monotonic()

    def navigate(self, x, y, yaw):
        x, y = float(x), float(y)
        if yaw is None:
            yaw = math.atan2(y - self.y, x - self.x)
        self.nav_state = "NAVIGATING"
        self.nav_start = time.monotonic()
        self.nav_goal = (x, y, float(yaw))
        self.path = self._make_path(x, y)
        self.command = (0.08, 0.0)

    def cancel(self):
        if self.nav_state == "NAVIGATING":
            self.nav_state = "IDLE"
        self.path = []
        self.command = (0.0, 0.0)

    def set_initial_pose(self, x, y, yaw):
        self.x, self.y, self.yaw = float(x), float(y), float(yaw)

    def check_goal(self, x, y):
        col = math.floor((x - ORIGIN[0]) / RES)
        row = math.floor((y - ORIGIN[1]) / RES)
        if not (0 <= col < W and 0 <= row < H):
            return "目标在地图范围之外"
        cell = CELLS[row * W + col]
        if cell < 0:
            return "目标处是未探索区域"
        if cell >= 99:
            return "目标离障碍物太近"
        return None

    # ---- simulation ----
    def _make_path(self, gx, gy):
        n = 24
        sx, sy = self.x, self.y
        return [[round(sx + (gx - sx) * i / (n - 1), 3), round(sy + (gy - sy) * i / (n - 1), 3)] for i in range(n)]

    def _integrate(self):
        now = time.monotonic()
        dt = clamp(now - self.last_tick, 0.0, 0.5)
        self.last_tick = now
        if self.state != "RUNNING":
            return
        if self.nav_state == "NAVIGATING" and self.nav_goal:
            gx, gy, gyaw = self.nav_goal
            dist = math.hypot(gx - self.x, gy - self.y)
            duration = max(3.0, dist / 0.12)
            t = (now - self.nav_start) / duration
            if t >= 1.0:
                self.x, self.y, self.yaw = gx, gy, gyaw
                self.nav_state, self.command = "SUCCEEDED", (0.0, 0.0)
            else:
                # Ease-out along the straight path for a natural stopping motion.
                k = 1 - (1 - t) ** 2
                sx, sy = self.path[0]
                self.x, self.y = sx + (gx - sx) * k, sy + (gy - sy) * k
                self.yaw = math.atan2(gy - sy, gx - sx) if dist > 0.05 else self.yaw
            return
        if now - self.last_teleop < 0.3:
            vx, w = self.command
            vy = self.vy
            c, s = math.cos(self.yaw), math.sin(self.yaw)
            self.x += (vx * c - vy * s) * dt
            self.y += (vx * s + vy * c) * dt
            self.yaw += w * dt
            self.x = clamp(self.x, -5.4, 5.4)
            self.y = clamp(self.y, -3.4, 3.4)

    def snapshot(self):
        self._integrate()
        now = time.monotonic()
        recent = now - self.last_teleop < 0.5 and self.state == "RUNNING" and self.nav_state != "NAVIGATING"
        if self.state == "LOCKED":
            state = "LOCKED"
        elif self.state in ("IDLE", "ARMED"):
            state = self.state
        elif self.nav_state == "NAVIGATING":
            state = "NAVIGATING"
        elif recent:
            state = "MANUAL"
        elif self.nav_state == "SUCCEEDED":
            state = "ARRIVED"
        else:
            state = "RUNNING"
        text = {"LOCKED": "锁定", "IDLE": "已清锁未启动", "ARMED": "等待车上启动", "RUNNING": "运行"}[self.state]
        return {
            "state": state,
            "mcuState": self.state,
            "navState": self.nav_state,
            "operatorLock": False,
            "mcuText": text,
            "mcu": {
                "fresh": True, "estopReleased": True, "imuValid": True, "faults": "0x0",
                "pitchDeg": "0.3", "rollDeg": "-0.2",
                "batteryPercent": str(self.battery), "epVersion": "01.01.1150",
            },
            "pose": {"x": round(self.x, 3), "y": round(self.y, 3), "yaw": round(self.yaw, 4)},
            "path": self.path,
            "command": {"linear": self.command[0], "angular": self.command[1]},
            "collision": "",
            "ranges": {"RF": 1.42, "RB": 2.1, "LF": 0.95, "LB": 1.8},
            "minClearanceM": 0.95,
            "mapRevision": MAP["revision"],
            "manual": self.state == "RUNNING" and self.nav_state != "NAVIGATING",
        }


def main():
    parser = argparse.ArgumentParser(description="Loopback-only UI preview for yachiyo_operator.")
    parser.add_argument("--port", type=int, default=8899)
    parser.add_argument("--password", default=PASSWORD)
    args = parser.parse_args()

    data_dir = tempfile.mkdtemp(prefix="yachiyo-ui-preview-")
    password_file = os.path.join(data_dir, "password.json")
    robot = FakeRobot()
    authority = Authority(robot, Credentials(CONTROLLER, OBSERVER, ASSISTANT),
                          lambda: int(time.monotonic() * 1000), simulation=False)
    hosts = [f"127.0.0.1:{args.port}", f"localhost:{args.port}"]
    gateway = Gateway(authority, str(WEB), hosts, lambda: MAP, None, password_file=password_file)
    gateway._set_password(args.password)
    gateway.start("127.0.0.1", args.port)

    print(f"UI preview:  http://127.0.0.1:{args.port}/")
    print(f"password:    {args.password}")
    print(f"controller:  {CONTROLLER}")
    print(f"observer:    {OBSERVER}")
    print("loopback only; fake robot, no ROS. Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        gateway.stop()
        authority.shutdown()


if __name__ == "__main__":
    main()
