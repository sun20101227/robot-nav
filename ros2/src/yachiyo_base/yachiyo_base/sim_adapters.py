"""Simulation-only adapters so the simulated robot exposes the same interfaces as the real one.

sonar_ranges: Gazebo narrow gpu_lidar "sonar/<name>" (LaserScan) -> "range/<name>" (sensor_msgs/Range, ULTRASOUND).
              Nearest finite return; no return -> max_range ("nothing within range"). +inf is avoided on purpose:
              Nav2's collision monitor treats an out-of-range reading as invalid data and stops the robot.
cmd_vel_unstamp: "cmd_vel" (TwistStamped, after collision_monitor) -> "cmd_vel_gz" (Twist) for ros_gz_bridge.
                 With emulate_mcu:=true it also plays the ESP32 for the operator gateway: the same services and
                 diagnostics as esp32_bridge (LOCKED -> clear -> IDLE -> arm -> ARMED -> start button -> RUNNING;
                 stop -> LOCKED), plus esp32_bridge/press_start standing in for the physical button. Motion is only
                 passed through while RUNNING.
"""
import math

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from geometry_msgs.msg import Twist, TwistStamped
from sensor_msgs.msg import LaserScan, Range
from std_srvs.srv import Trigger


class SonarRanges(Node):
    def __init__(self):
        super().__init__("sonar_ranges")
        names = list(self.declare_parameter("names", ["BLC", "BL", "BR", "BRC", "RF", "RB", "LB", "LF"]).value)
        self.fov = float(self.declare_parameter("field_of_view", 0.26).value)
        self.pubs = {}
        for n in names:
            self.pubs[n] = self.create_publisher(Range, f"range/{n}", qos_profile_sensor_data)
            self.create_subscription(LaserScan, f"sonar/{n}", lambda msg, n=n: self._on_scan(n, msg), qos_profile_sensor_data)

    def _on_scan(self, name, scan: LaserScan):
        hits = [r for r in scan.ranges if math.isfinite(r) and scan.range_min <= r <= scan.range_max]
        out = Range()
        out.header.stamp = scan.header.stamp
        out.header.frame_id = f"range_{name}"
        out.radiation_type = Range.ULTRASOUND
        out.field_of_view = self.fov
        out.min_range, out.max_range = 0.02, 4.0
        out.range = min(min(hits), out.max_range) if hits else out.max_range
        self.pubs[name].publish(out)


class CmdVelUnstamp(Node):
    """Stands in for esp32_bridge + ESP32 in simulation: the same 0.3 s command timeout (release = stop), lateral
    velocity dropped (skid-steer), outline-speed scaling |v| + |w|*R <= limit, and a steady 20 Hz output so the
    Gazebo drive never keeps a stale command."""

    def __init__(self):
        super().__init__("cmd_vel_unstamp")
        self.timeout = float(self.declare_parameter("cmd_timeout_s", 0.3).value)
        self.radius = float(self.declare_parameter("envelope_radius_m", 0.35).value)
        self.limit = float(self.declare_parameter("max_envelope_mps", 0.10).value)
        self.emulate = bool(self.declare_parameter("emulate_mcu", False).value)
        self.pub = self.create_publisher(Twist, "cmd_vel_gz", 10)
        self.mcu_state, self.mcu_fault = "LOCKED", "上电锁定"
        if self.emulate:
            self.diag = self.create_publisher(DiagnosticArray, "diagnostics", 10)
            for name, fn in (("clear", self._clear), ("arm", self._arm), ("stop", self._stop), ("press_start", self._press)):
                self.create_service(Trigger, f"esp32_bridge/{name}", lambda req, res, fn=fn: self._reply(res, *fn()))
            self.create_timer(0.5, self._publish_diag)
        self.last = None
        self.last_time = None
        self.create_subscription(TwistStamped, "cmd_vel", self._on_cmd, 10)
        self.create_timer(0.05, self._tick)

    def _on_cmd(self, m):
        self.last = m.twist
        self.last_time = self.get_clock().now()

    # ---------- MCU stand-in (emulate_mcu) ----------
    def _clear(self):
        if self.mcu_state != "LOCKED":
            return True, "无需清锁"
        self.mcu_state, self.mcu_fault = "IDLE", ""
        return True, "清锁请求已发送"

    def _arm(self):
        if self.mcu_state != "IDLE":
            return False, "未清锁或已在运行"
        self.mcu_state = "ARMED"
        return True, "布防请求已发送；请按车上启动按钮"

    def _stop(self):
        self.mcu_state, self.mcu_fault = "LOCKED", "收到停止命令"
        return True, "停止已发送"

    def _press(self):
        if self.mcu_state != "ARMED":
            return False, "未布防：先清锁并滑动启动"
        self.mcu_state = "RUNNING"
        return True, "仿真：已按车上启动按钮"

    @staticmethod
    def _reply(res, ok, msg):
        res.success, res.message = ok, msg
        return res

    def _publish_diag(self):
        text = {"LOCKED": "锁定", "IDLE": "已清锁未启动", "ARMED": "等待车上启动按钮", "RUNNING": "运行"}[self.mcu_state]
        d = DiagnosticStatus(name="esp32_bridge", hardware_id="simulation",
                             level=DiagnosticStatus.OK if self.mcu_state == "RUNNING" else DiagnosticStatus.WARN,
                             message=text + (f"：{self.mcu_fault}" if self.mcu_fault else ""))
        d.values = [KeyValue(key=k, value=v) for k, v in
                    {"state": self.mcu_state, "faults": self.mcu_fault, "estop_released": "True", "imu_valid": "True"}.items()]
        a = DiagnosticArray()
        a.header.stamp = self.get_clock().now().to_msg()
        a.status = [d]
        self.diag.publish(a)

    def _tick(self):
        out = Twist()
        if self.emulate and self.mcu_state != "RUNNING":
            self.pub.publish(out)
            return
        if (self.last is not None and self.last_time is not None
                and (self.get_clock().now() - self.last_time).nanoseconds < self.timeout * 1e9):
            vx, w = self.last.linear.x, self.last.angular.z
            if math.isfinite(vx) and math.isfinite(w):
                e = abs(vx) + abs(w) * self.radius
                k = self.limit / e if e > self.limit else 1.0
                out.linear.x, out.angular.z = vx * k, w * k
        self.pub.publish(out)


def _spin(node_cls):
    rclpy.init()
    node = node_cls()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


def sonar_main():
    _spin(SonarRanges)


def unstamp_main():
    _spin(CmdVelUnstamp)
