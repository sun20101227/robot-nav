"""Chassis state machine for the Orange Pi base controller.

The ESP32 owned these transitions; on the EP the Pi owns them. Pure Python so it can be unit-tested
without ROS or hardware.
"""

LOCKED, IDLE, ARMED, RUNNING = "LOCKED", "IDLE", "ARMED", "RUNNING"
TEXT = {LOCKED: "锁定", IDLE: "已清锁未启动", ARMED: "等待车上启动", RUNNING: "运行"}


class SafetyState:
    def __init__(self):
        self.state = LOCKED
        self.message = "上电锁定；请先人工清锁"
        self.faults = 0

    def clear(self, link_ok):
        if not link_ok:
            return False, "底盘未连接，不能清锁"
        if self.state != LOCKED:
            return False, f"当前状态：{TEXT[self.state]}，不能清锁"
        self.faults = 0
        self.state = IDLE
        self.message = "已清锁，未启动"
        return True, "清锁成功"

    def arm(self, link_ok):
        if not link_ok:
            return False, "底盘未连接，不能布防"
        if self.state != IDLE:
            return False, f"当前状态：{TEXT[self.state]}，不能布防"
        self.state = ARMED
        self.message = "已布防；请在车上屏按启动"
        return True, "布防成功；请在车上屏按启动"

    def press_start(self, link_ok):
        if not link_ok:
            return False, "底盘未连接，不能启动"
        if self.state != ARMED:
            return False, f"当前状态：{TEXT[self.state]}，不能启动"
        self.state = RUNNING
        self.message = "运行中"
        return True, "已启动"

    def stop(self, reason="操作员锁停", faults=0):
        self.state = LOCKED
        self.message = reason
        self.faults = faults
        return True, "已锁停"

    def lock(self, reason, faults=0):
        self.state = LOCKED
        self.message = reason
        self.faults = faults

    def tick(self, link_ok):
        # Any state, not only RUNNING: after the EP reconnects (new session, like the ESP32's) a person must clear,
        # arm and press start again; an ARMED state must never survive a link loss and be started blind.
        if self.state != LOCKED and not link_ok:
            was = TEXT[self.state]
            self.lock(f"底盘连接断开（原状态：{was}），已锁停；重连后需重新清锁")
            return True
        return False
