"""Simulation-only adapters so the simulated robot exposes the same interfaces as the real one.

sonar_ranges: Gazebo narrow gpu_lidar "sonar/<name>" (LaserScan) -> "range/<name>" (sensor_msgs/Range, ULTRASOUND).
              Nearest finite return; no return -> max_range ("nothing within range"). +inf is avoided on purpose:
              Nav2's collision monitor treats an out-of-range reading as invalid data and stops the robot.
cmd_vel_unstamp: "cmd_vel" (TwistStamped, after collision_monitor) -> "cmd_vel_gz" (Twist) for ros_gz_bridge.
"""
import math

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from geometry_msgs.msg import Twist, TwistStamped
from sensor_msgs.msg import LaserScan, Range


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
        self.pub = self.create_publisher(Twist, "cmd_vel_gz", 10)
        self.last = None
        self.last_time = None
        self.create_subscription(TwistStamped, "cmd_vel", self._on_cmd, 10)
        self.create_timer(0.05, self._tick)

    def _on_cmd(self, m):
        self.last = m.twist
        self.last_time = self.get_clock().now()

    def _tick(self):
        out = Twist()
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
