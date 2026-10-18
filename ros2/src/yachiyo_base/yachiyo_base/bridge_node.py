"""esp32_bridge: ROS 2 node for the ESP32 safety controller (serial protocol v2).

Subscribes  cmd_vel (geometry_msgs/TwistStamped; output of twist_mux -> collision_monitor)
Publishes   odom (nav_msgs/Odometry, wheel odometry, no TF: robot_localization owns odom->base_link)
            imu/data (sensor_msgs/Imu: gyro yaw rate only; attitude goes to diagnostics)
            range/<name> (sensor_msgs/Range for each installed ultrasonic)
            diagnostics (diagnostic_msgs/DiagnosticArray: MCU state, faults in words, link health)
Services    ~/clear, ~/arm, ~/stop (std_srvs/Trigger) — requests only; the MCU decides.

The ESP32 stays the final veto (watchdog, envelope, ultrasonic stop, tilt, e-stop). This node never invents a
session, sends all-zero commands whenever no fresh command exists (the MCU needs them to clear and arm), and
drops lateral velocity on the skid-steer base instead of letting the MCU lock on it.
"""
import math
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from geometry_msgs.msg import TwistStamped
from nav_msgs.msg import Odometry
from sensor_msgs.msg import Imu, Range
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from std_srvs.srv import Trigger

from . import protocol as p
from .link import Esp32Link
from .odometry import SkidOdometry

STATE_NAME = {p.STATE_LOCKED: "LOCKED", p.STATE_IDLE: "IDLE", p.STATE_ARMED: "ARMED", p.STATE_RUNNING: "RUNNING"}
STATE_TEXT = {p.STATE_LOCKED: "锁定", p.STATE_IDLE: "已清锁未启动", p.STATE_ARMED: "等待车上启动按钮", p.STATE_RUNNING: "运行"}


class Esp32Bridge(Node):
    def __init__(self):
        super().__init__("esp32_bridge")
        self.port = self.declare_parameter("port", "/dev/ttyUSB0").value
        self.baud = int(self.declare_parameter("baud", 115200).value)
        self.envelope_radius = float(self.declare_parameter("envelope_radius_m", 0.35).value)
        self.max_envelope = float(self.declare_parameter("max_envelope_mps", 0.10).value)
        self.cmd_timeout = float(self.declare_parameter("cmd_timeout_s", 0.3).value)
        rate = float(self.declare_parameter("rate_hz", 20.0).value)
        self.installed = list(self.declare_parameter("installed_ranges", list(p.ULTRASONIC_NAMES)).value)
        self.range_fov = float(self.declare_parameter("range_fov_rad", 0.26).value)
        self.odom = SkidOdometry(float(self.declare_parameter("ticks_per_metre", 2000.0).value),
                                 float(self.declare_parameter("track_m", 0.40).value))
        unknown = [n for n in self.installed if n not in p.ULTRASONIC_NAMES]
        if unknown:
            raise ValueError(f"unknown ultrasonic names {unknown}; use {p.ULTRASONIC_NAMES}")

        self.serial = None
        self.next_open = 0.0
        self.link = Esp32Link(self._write, self.envelope_radius)
        self.cmd = (0.0, 0.0)
        self.cmd_time = -1.0
        self.lateral_warned = 0.0

        self.odom_pub = self.create_publisher(Odometry, "odom", 10)
        self.imu_pub = self.create_publisher(Imu, "imu/data", qos_profile_sensor_data)
        self.range_pubs = {n: self.create_publisher(Range, f"range/{n}", qos_profile_sensor_data) for n in self.installed}
        self.diag_pub = self.create_publisher(DiagnosticArray, "diagnostics", 10)
        self.create_subscription(TwistStamped, "cmd_vel", self._on_cmd, 10)
        self.create_service(Trigger, "~/clear", lambda req, res: self._request(res, self.link.send_clear, "清锁请求已发送"))
        self.create_service(Trigger, "~/arm", lambda req, res: self._request(res, self.link.send_arm, "布防请求已发送；请按车上启动按钮"))
        self.create_service(Trigger, "~/stop", lambda req, res: self._request(res, self.link.send_stop, "停止已发送"))
        self.create_timer(1.0 / rate, self._tick)
        self.create_timer(0.5, self._publish_diagnostics)

    # ---------- serial ----------
    def _ensure_open(self, now):
        if self.serial is not None or now < self.next_open:
            return
        try:
            import serial  # python3-serial
            self.serial = serial.Serial(self.port, self.baud, timeout=0, write_timeout=0.05)
            self.get_logger().info(f"串口已打开：{self.port}")
        except Exception as e:  # noqa: BLE001 - any failure means "not connected"
            self.serial = None
            self.next_open = now + 1.0
            self.get_logger().warn(f"串口不可用：{e}", throttle_duration_sec=5.0)

    def _drop_serial(self, why):
        self.get_logger().error(f"串口断开：{why}；保持锁定，等待重连")
        try:
            if self.serial is not None:
                self.serial.close()
        finally:
            self.serial = None
            self.link.disconnect()
            self.odom.reset()

    def _write(self, data: bytes) -> bool:
        if self.serial is None:
            return False
        try:
            return self.serial.write(data) == len(data)
        except Exception as e:  # noqa: BLE001
            self._drop_serial(e)
            return False

    # ---------- callbacks ----------
    def _on_cmd(self, msg: TwistStamped):
        vx, vy, w = msg.twist.linear.x, msg.twist.linear.y, msg.twist.angular.z
        if not all(math.isfinite(v) for v in (vx, vy, w)):
            self.cmd_time = -1.0
            return
        if abs(vy) > 1e-3 and time.monotonic() - self.lateral_warned > 5.0:
            self.lateral_warned = time.monotonic()
            self.get_logger().warn("四驱滑移转向不能横移：已忽略 linear.y")
        self.cmd = (vx, w)
        self.cmd_time = time.monotonic()

    def _request(self, res, send, ok_text):
        res.success = bool(send())
        res.message = ok_text if res.success else (self.link.last_error or "发送失败")
        return res

    def _tick(self):
        now = time.monotonic()
        self._ensure_open(now)
        if self.serial is not None:
            try:
                data = self.serial.read(4096)
            except Exception as e:  # noqa: BLE001
                self._drop_serial(e)
                data = b""
            for status in self.link.feed(data, now):
                self._on_status(status, now)
        if self.link.session is None:
            return
        fresh = 0 <= now - self.cmd_time < self.cmd_timeout
        running = self.link.last_status is not None and self.link.last_status.running
        vx, w = self.cmd if (fresh and running) else (0.0, 0.0)
        # Scale into the outline envelope (the MCU would scale too; quantize refuses anything outside it).
        e = abs(vx) + abs(w) * self.envelope_radius
        if e > self.max_envelope:
            k = self.max_envelope / e * 0.999
            vx, w = vx * k, w * k
        self.link.send_velocity(vx, 0.0, w)

    def _on_status(self, s: p.Status, now: float):
        stamp = self.get_clock().now().to_msg()
        rate = s.yaw_rate_mradps / 1000.0 if s.imu_valid else None
        st = self.odom.feed(s.encoders, s.mcu_ms / 1000.0, rate)
        o = Odometry()
        o.header.stamp = stamp; o.header.frame_id = "odom"; o.child_frame_id = "base_link"
        o.pose.pose.position.x, o.pose.pose.position.y = st.x, st.y
        o.pose.pose.orientation.z, o.pose.pose.orientation.w = math.sin(st.yaw / 2), math.cos(st.yaw / 2)
        o.twist.twist.linear.x, o.twist.twist.angular.z = st.v, st.w
        cov = [0.0] * 36
        cov[0], cov[7], cov[35] = 0.0004, 1e-6, (0.0025 if st.gyro_used else 0.05)  # vx, vy (skid: ~0), wz
        for i in (14, 21, 28):
            cov[i] = 1e6
        o.twist.covariance = cov
        o.pose.covariance = [1e3 if i % 7 == 0 else 0.0 for i in range(36)]
        self.odom_pub.publish(o)
        if s.imu_valid:
            imu = Imu()
            imu.header.stamp = stamp; imu.header.frame_id = "imu_link"
            imu.orientation_covariance[0] = -1.0          # attitude not provided as a quaternion
            imu.linear_acceleration_covariance[0] = -1.0  # accelerations not reported
            imu.angular_velocity.z = s.yaw_rate_mradps / 1000.0
            imu.angular_velocity_covariance = [1e6, 0.0, 0.0, 0.0, 1e6, 0.0, 0.0, 0.0, 0.0004]
            self.imu_pub.publish(imu)
        for name, pub in self.range_pubs.items():
            i = p.ULTRASONIC_NAMES.index(name)
            r = Range()
            r.header.stamp = stamp; r.header.frame_id = f"range_{name}"
            r.radiation_type = Range.ULTRASOUND
            r.field_of_view = self.range_fov
            r.min_range, r.max_range = 0.02, 4.0
            # Invalid or stale -> NaN: never free space, and Nav2's collision monitor stops on invalid data.
            # Valid readings beyond the sensor's reach are clamped to max_range ("nothing within range").
            r.range = min(s.ranges_mm[i] / 1000.0, r.max_range) if s.range_valid(i) else float("nan")
            pub.publish(r)

    def _publish_diagnostics(self):
        now = time.monotonic()
        s = self.link.last_status
        d = DiagnosticStatus(name="esp32_bridge", hardware_id=self.port)
        if s is None or not self.link.status_fresh(now):
            d.level = DiagnosticStatus.ERROR
            d.message = "下位机无状态（串口未连接或无数据）"
            d.values = [KeyValue(key="state", value="OFFLINE")]
        else:
            d.level = DiagnosticStatus.OK if s.running else DiagnosticStatus.WARN
            d.message = STATE_TEXT.get(s.state, str(s.state)) + (f"：{s.fault_text()}" if s.faults else "")
            # "state" is machine-readable (operator_gateway); "faults_text" is for people.
            kv = {"state": STATE_NAME.get(s.state, "LOCKED"), "faults_text": s.fault_text() if s.faults else "",
                  "flags": f"0x{s.flags:02x}", "session": f"{s.session:08x}", "faults": f"0x{s.faults:04x}", "estop_released": str(s.flag(p.FLAG_ESTOP_RELEASED)),
                  "imu_valid": str(s.imu_valid), "pitch_deg": f"{s.pitch_mrad * 0.18 / math.pi:.1f}",
                  "roll_deg": f"{s.roll_mrad * 0.18 / math.pi:.1f}", "bumpers": f"0x{s.bumper_mask:02x}",
                  "side_mismatch": self.odom.side_mismatch() or "", "effective_track_m": f"{self.odom.effective_track() or 0:.3f}"}
            d.values = [KeyValue(key=k, value=v) for k, v in kv.items()]
        a = DiagnosticArray()
        a.header.stamp = self.get_clock().now().to_msg()
        a.status = [d]
        self.diag_pub.publish(a)


def main():
    rclpy.init()
    node = Esp32Bridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        if node.link.session is not None:
            node.link.send_velocity(0.0, 0.0, 0.0)
            node.link.send_stop()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
