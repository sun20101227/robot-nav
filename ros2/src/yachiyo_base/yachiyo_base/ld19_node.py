"""ld19: ROS 2 driver for the LDROBOT LD19 (230400 8N1 over a USB-UART adapter).

Publishes   scan (sensor_msgs/LaserScan, frame `laser`, counter-clockwise, -pi..pi, inf = no return)
            diagnostics (packets, CRC errors, dropped rotations and why)
Dropped rotations are not published, so a failing lidar shows up downstream as stale data (Nav2 stops).
"""
import math
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue

from . import ld19


class Ld19Node(Node):
    def __init__(self):
        super().__init__("ld19")
        self.port = self.declare_parameter("port", "/dev/ld19").value
        self.baud = int(self.declare_parameter("baud", 230400).value)
        self.frame = self.declare_parameter("frame_id", "laser").value
        mask = list(self.declare_parameter("mask_deg", [0.0, 0.0]).value)  # pairs [from, to, ...]; 0,0 = none
        pairs = [(mask[i], mask[i + 1]) for i in range(0, len(mask) - 1, 2) if mask[i] != mask[i + 1]]
        self.asm = ld19.Assembler(bins=int(self.declare_parameter("bins", 450).value),
                                  clockwise=bool(self.declare_parameter("clockwise", True).value),
                                  min_intensity=int(self.declare_parameter("min_intensity", 10).value),
                                  mask_deg=pairs)
        self.parser = ld19.Parser()
        self.serial = None
        self.next_open = 0.0
        self.pub = self.create_publisher(LaserScan, "scan", qos_profile_sensor_data)
        self.diag = self.create_publisher(DiagnosticArray, "diagnostics", 10)
        self.create_timer(0.005, self._tick)
        self.create_timer(1.0, self._publish_diagnostics)

    def _tick(self):
        now = time.monotonic()
        if self.serial is None:
            if now < self.next_open:
                return
            try:
                import serial
                self.serial = serial.Serial(self.port, self.baud, timeout=0)
                self.get_logger().info(f"激光雷达串口已打开：{self.port}")
            except Exception as e:  # noqa: BLE001
                self.next_open = now + 1.0
                self.get_logger().warn(f"激光雷达串口不可用：{e}", throttle_duration_sec=5.0)
                return
        try:
            data = self.serial.read(4096)
        except Exception as e:  # noqa: BLE001
            self.get_logger().error(f"激光雷达串口断开：{e}")
            self.serial = None
            self.parser.reset()
            return
        for packet in self.parser.feed(data):
            scan = self.asm.accept(packet, now)
            if scan is not None:
                self._publish(scan, now)

    def _publish(self, s: ld19.Scan, now: float):
        msg = LaserScan()
        age = max(0.0, now - s.first_time)
        msg.header.stamp = (self.get_clock().now() - rclpy.duration.Duration(seconds=age)).to_msg()
        msg.header.frame_id = self.frame
        n = len(s.ranges)
        msg.angle_min = -math.pi
        msg.angle_increment = 2 * math.pi / n
        msg.angle_max = msg.angle_min + msg.angle_increment * (n - 1)
        msg.scan_time = s.period
        msg.time_increment = s.period / n
        msg.range_min, msg.range_max = self.asm.min_range, self.asm.max_range
        msg.ranges = s.ranges
        msg.intensities = s.intensities
        self.pub.publish(msg)

    def _publish_diagnostics(self):
        d = DiagnosticStatus(name="ld19", hardware_id=self.port)
        d.level = DiagnosticStatus.OK if self.serial is not None and self.asm.scans else DiagnosticStatus.ERROR
        d.message = "正常" if d.level == DiagnosticStatus.OK else (self.asm.last_drop_reason or "无数据")
        d.values = [KeyValue(key=k, value=str(v)) for k, v in (("packets", self.parser.packets), ("crc_errors", self.parser.crc_errors),
                                                               ("scans", self.asm.scans), ("dropped", self.asm.dropped),
                                                               ("last_drop", self.asm.last_drop_reason or ""))]
        a = DiagnosticArray(); a.header.stamp = self.get_clock().now().to_msg(); a.status = [d]
        self.diag.publish(a)


def main():
    rclpy.init()
    node = Ld19Node()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
