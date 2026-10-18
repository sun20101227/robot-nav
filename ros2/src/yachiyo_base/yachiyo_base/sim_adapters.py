"""Simulation-only adapters so the simulated robot exposes the same interfaces as the real one.

sonar_ranges: Gazebo narrow gpu_lidar "sonar/<name>" (LaserScan) -> "range/<name>" (sensor_msgs/Range, ULTRASOUND).
              Nearest finite return; no return -> +inf ("nothing within range", REP 117).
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
        names = list(self.declare_parameter("names", ["FL", "FR", "BR", "BL", "RF", "LF"]).value)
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
        out.range = min(hits) if hits else math.inf
        self.pubs[name].publish(out)


class CmdVelUnstamp(Node):
    def __init__(self):
        super().__init__("cmd_vel_unstamp")
        self.pub = self.create_publisher(Twist, "cmd_vel_gz", 10)
        self.create_subscription(TwistStamped, "cmd_vel", lambda m: self.pub.publish(m.twist), 10)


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
