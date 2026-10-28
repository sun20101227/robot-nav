"""Software-in-the-loop test: the real RmBase node with fake ROS interfaces and the fake SDK.

No ROS installation and no EP hardware are needed; CI runs this too.
"""
import sys
import time
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "ros2" / "tools" / "fake_robomaster"))


# ---------- fake packages ----------
def _mod(name):
    m = types.ModuleType(name)
    sys.modules[name] = m
    return m


def _vec():
    return types.SimpleNamespace(x=0.0, y=0.0, z=0.0)


class _Stamp:
    sec = 0
    nanosec = 0


class _Clock:
    def now(self):
        return types.SimpleNamespace(to_msg=lambda: _Stamp())


class _Logger:
    def info(self, *a, **k):
        pass

    def warn(self, *a, **k):
        pass

    def warning(self, *a, **k):
        pass

    def error(self, *a, **k):
        pass


class _Param:
    def __init__(self, value):
        self.value = value


class _Publisher:
    def __init__(self):
        self.messages = []

    def publish(self, m):
        self.messages.append(m)


class _FakeNode:
    def __init__(self, name):
        self._name = name
        self._params = {}
        self.pubs = {}
        self.services = {}
        self.subs = {}

    def declare_parameter(self, name, default):
        return _Param(self._params.get(name, default))

    def create_publisher(self, typ, topic, qos):
        p = _Publisher()
        self.pubs[topic] = p
        return p

    def create_subscription(self, typ, topic, cb, qos):
        self.subs[topic] = cb

    def create_service(self, typ, name, cb):
        self.services[name] = cb

    def create_timer(self, period, cb):
        pass

    def get_logger(self):
        return _Logger()

    def get_clock(self):
        return _Clock()

    def get_name(self):
        return self._name

    def destroy_node(self):
        pass


class _Header:
    def __init__(self):
        self.stamp = None
        self.frame_id = ""


class TwistStamped:
    def __init__(self):
        self.header = _Header()
        self.twist = types.SimpleNamespace(linear=_vec(), angular=_vec())


class Odometry:
    def __init__(self):
        self.header = _Header()
        self.child_frame_id = ""
        self.pose = types.SimpleNamespace(
            pose=types.SimpleNamespace(position=_vec(),
                                       orientation=types.SimpleNamespace(x=0.0, y=0.0, z=0.0, w=1.0)),
            covariance=[0.0] * 36)
        self.twist = types.SimpleNamespace(twist=types.SimpleNamespace(linear=_vec(), angular=_vec()),
                                           covariance=[0.0] * 36)


class Imu:
    def __init__(self):
        self.header = _Header()
        self.orientation = types.SimpleNamespace(x=0.0, y=0.0, z=0.0, w=1.0)
        self.orientation_covariance = [0.0] * 9
        self.angular_velocity = _vec()
        self.angular_velocity_covariance = [0.0] * 9
        self.linear_acceleration = _vec()
        self.linear_acceleration_covariance = [0.0] * 9


class Range:
    INFRARED = 1

    def __init__(self):
        self.header = _Header()
        self.radiation_type = 0
        self.field_of_view = 0.0
        self.min_range = 0.0
        self.max_range = 0.0
        self.range = 0.0


class BatteryState:
    POWER_SUPPLY_STATUS_UNKNOWN = 0

    def __init__(self):
        self.header = _Header()
        self.percentage = 0.0
        self.present = False
        self.power_supply_status = 0


class KeyValue:
    def __init__(self, key="", value=""):
        self.key = key
        self.value = value


class DiagnosticStatus:
    OK = 0
    WARN = 1
    ERROR = 2

    def __init__(self):
        self.name = ""
        self.hardware_id = ""
        self.level = 0
        self.message = ""
        self.values = []


class DiagnosticArray:
    def __init__(self):
        self.header = _Header()
        self.status = []


class Trigger:
    class Request:
        pass

    class Response:
        def __init__(self):
            self.success = False
            self.message = ""


def _install_fakes():
    rclpy = _mod("rclpy")
    rclpy.init = lambda *a, **k: None
    rclpy.try_shutdown = lambda: None
    node_mod = _mod("rclpy.node")
    node_mod.Node = _FakeNode
    rclpy.node = node_mod
    qos_mod = _mod("rclpy.qos")
    qos_mod.qos_profile_sensor_data = object()
    rclpy.qos = qos_mod

    for pkg, classes in {
        "geometry_msgs": [TwistStamped],
        "nav_msgs": [Odometry],
        "sensor_msgs": [Imu, Range, BatteryState],
        "diagnostic_msgs": [DiagnosticArray, DiagnosticStatus, KeyValue],
        "std_srvs": [],
    }.items():
        pkg_mod = _mod(pkg)
        msg_mod = _mod(pkg + ".msg")
        pkg_mod.msg = msg_mod
        for cls in classes:
            setattr(msg_mod, cls.__name__, cls)
    srv_mod = _mod("std_srvs.srv")
    srv_mod.Trigger = Trigger
    sys.modules["std_srvs"].srv = srv_mod


_install_fakes()
from yachiyo_base.rm_base_node import RmBase  # noqa: E402
from std_srvs.srv import Trigger  # noqa: E402


def _wait_link(node, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end and not node.link.alive():
        time.sleep(0.05)


def _running(node):
    for cb in (node._srv_clear, node._srv_arm, node._srv_press_start):
        res = Trigger.Response()
        cb(None, res)
        assert res.success, res.message


def test_sil_publishes_odom_tof_battery_and_state():
    node = RmBase()
    try:
        _wait_link(node)
        for _ in range(4):
            node._tick()
            time.sleep(0.15)
        time.sleep(0.3)
        node._last_bat_pub = -10.0        # the node rate-limits battery to 1 Hz; force a fresh frame
        node._publish_battery()
        node._publish_diag()

        assert node.odom_pub.messages, "odom"
        assert node.tof_pubs["RF"].messages, "range/RF"
        assert abs(node.tof_pubs["RF"].messages[-1].range - 1.0) < 1e-6
        assert node.bat_pub.messages, "battery_state"
        assert abs(node.bat_pub.messages[-1].percentage - 0.87) < 1e-6
        diag = node.diag_pub.messages[-1].status[0]
        assert diag.name == "base"
        values = {kv.key: kv.value for kv in diag.values}
        assert values["state"] == "LOCKED"
        assert values["battery_percent"] == "87"
        assert values["attitude_valid"] == "True"
        assert values["position_valid"] == "True"
        assert values["envelope_scale"] == "1.000"
        assert values["motion_limited"] == "False"
    finally:
        node.shutdown()


def test_sil_start_drive_and_release():
    node = RmBase()
    try:
        _wait_link(node)
        _running(node)
        msg = TwistStamped()
        msg.twist.linear.x = 0.08
        msg.twist.angular.z = 0.2
        node._on_cmd(msg)
        node._tick()
        vx, _, z = node.link._robot.chassis._speed
        assert vx > 0.001, vx
        assert z > 0.1, z

        msg.twist.linear.x = 0.0
        msg.twist.angular.z = 0.0
        node._on_cmd(msg)
        node._tick()
        assert node.link._robot.chassis._speed == (0.0, 0.0, 0.0)
    finally:
        node.shutdown()


def test_sil_imu_z_comes_from_gyro_and_falls_back_to_odom():
    node = RmBase()
    try:
        _wait_link(node)
        _running(node)
        msg = TwistStamped()
        msg.twist.angular.z = 0.2
        node._on_cmd(msg)
        node._tick()
        time.sleep(0.6)                # let the fake SDK push a gyro frame at the commanded rate
        node._tick()
        assert node.imu_pub.messages, "imu/data"
        assert node.imu_pub.messages[-1].angular_velocity.z == pytest.approx(0.2, abs=0.02)

        node.link._last_imu = time.monotonic() - 5.0   # gyro goes stale
        node._publish_imu()
        assert node.imu_pub.messages[-1].angular_velocity.z == pytest.approx(node._wz)
    finally:
        node.shutdown()


def test_sil_low_battery_and_tilt_block_and_lock():
    node = RmBase()
    try:
        _wait_link(node)
        node.link.battery = lambda: (5.0, 0.1)
        assert "电量" in node._blocked_reason()
        node._tick()
        assert node.safety.state == "LOCKED"
        res = Trigger.Response()
        node._srv_clear(None, res)
        assert not res.success and "电量" in res.message

        node.link.battery = lambda: (87.0, 0.1)
        node.link.snapshot = lambda: ((0.0, 0.0, 0.0), (0.0, 45.0, 0.0), (0.0,) * 6)
        assert "倾斜" in node._blocked_reason()
    finally:
        node.shutdown()


def test_sil_stale_attitude_or_missing_battery_locks_instead_of_passing():
    node = RmBase()
    try:
        _wait_link(node)
        node.link.battery = lambda: (87.0, 0.1)
        node.link._last_atti = time.monotonic() - 5.0     # link alive on IMU, attitude frozen
        assert "姿态数据过期" in node._blocked_reason()
        node._tick()
        assert node.safety.state == "LOCKED"

        node.link._last_atti = time.monotonic()
        node.link.battery = lambda: (-1.0, 100.0)          # never received
        assert "电池数据缺失" in node._blocked_reason()

        node.require_battery = False                        # explicit opt-out still works
        assert node._blocked_reason() == ""
    finally:
        node.shutdown()
