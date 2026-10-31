"""RoboMaster EP base controller on the Orange Pi 5 Plus.

Replaces the ESP32 bridge: the chassis link, the LOCKED/IDLE/ARMED/RUNNING interlock,
the velocity veto and /odom + /imu/data all live here. Nav2 remains the navigation base;
this node only turns /cmd_vel (TwistStamped) into EP wheel commands.

The EP's own controller stops the motors if no drive_speed arrives for the timeout we pass,
so a dead node/Pi does not leave the chassis driving.
"""
import math
import threading
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data, QoSProfile, DurabilityPolicy, ReliabilityPolicy
from geometry_msgs.msg import TwistStamped
from nav2_msgs.msg import SpeedLimit
from nav_msgs.msg import Odometry
from sensor_msgs.msg import Imu, Range
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from geometry_msgs.msg import TransformStamped
from std_srvs.srv import Trigger
from tf2_ros import StaticTransformBroadcaster

from .rm_safety import SafetyState, TEXT, RUNNING
from .tof import Veto, parse_layout, to_metres, MAX_M


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _wrap_deg(d):
    while d > 180.0:
        d -= 360.0
    while d < -180.0:
        d += 360.0
    return d


class EpLink:
    """Owns the RoboMaster SDK connection in a background thread and caches the last telemetry."""

    def __init__(self, log, conn_type, sn):
        self._log = log
        self.conn_type = conn_type
        self.sn = sn or None
        self._lock = threading.Lock()
        self._robot = None
        self._chassis = None
        self._connected = False
        self._error = ""
        self._last_data = 0.0
        self._pos = (0.0, 0.0, 0.0)
        self._atti = (0.0, 0.0, 0.0)
        self._imu = (0.0,) * 6
        self._tof = ((None,) * 4, -100.0)
        self._stop = False
        self._logged_error = False
        self._thread = threading.Thread(target=self._run, name="ep-link", daemon=True)
        self._thread.start()

    # SDK callbacks (SDK threads)
    def _on_pos(self, x, y, z):
        with self._lock:
            self._pos = (float(x), float(y), float(z))
            self._last_data = time.monotonic()

    def _on_atti(self, yaw, pitch, roll):
        with self._lock:
            self._atti = (float(yaw), float(pitch), float(roll))
            self._last_data = time.monotonic()

    def _on_tof(self, distance, *args):
        with self._lock:
            self._tof = (tuple(to_metres(d) for d in list(distance)[:4]), time.monotonic())

    def _on_imu(self, ax, ay, az, gx, gy, gz):
        with self._lock:
            self._imu = (ax, ay, az, gx, gy, gz)
            self._last_data = time.monotonic()

    def _run(self):
        while not self._stop:
            try:
                from robomaster import robot as rm_robot
                r = rm_robot.Robot()
                if not r.initialize(conn_type=self.conn_type, sn=self.sn):
                    raise RuntimeError("SDK initialize 返回失败")
                r.chassis.sub_position(cs=0, freq=20, callback=self._on_pos)
                r.chassis.sub_attitude(freq=20, callback=self._on_atti)
                r.chassis.sub_imu(freq=20, callback=self._on_imu)
                try:
                    # Fitted ToF sensors only matter if tof_layout lists them; an EP without any just never reports.
                    r.sensor.sub_distance(freq=20, callback=self._on_tof)
                except Exception as e:
                    self._log.warn(f"ToF 订阅失败：{e}", throttle_duration_sec=30.0)
                with self._lock:
                    self._robot, self._chassis = r, r.chassis
                    self._connected, self._error, self._last_data = True, "", time.monotonic()
                    self._logged_error = False
                self._log.info(f"RoboMaster EP 已连接（{self.conn_type}）")
                while not self._stop:
                    with self._lock:
                        age = time.monotonic() - self._last_data
                        lost = not self._connected
                    if lost:
                        raise RuntimeError("底盘链路已断开")
                    if age > 1.0:
                        raise RuntimeError("底盘遥测超时")
                    time.sleep(0.1)
            except Exception as e:                       # one message per outage, then retry
                with self._lock:
                    was = self._connected or not self._logged_error
                    self._connected, self._error = False, str(e)[:160]
                    self._logged_error = True
                    robot, self._robot, self._chassis = self._robot, None, None
                if was:
                    self._log.warn(f"RoboMaster EP 连接中断：{self._error}；2 s 后重试")
                try:
                    if robot is not None:
                        robot.close()
                except Exception:
                    pass
                if not self._stop:
                    time.sleep(2.0)

    def connected(self):
        with self._lock:
            return self._connected

    def status(self):
        with self._lock:
            return self._connected, self._error, time.monotonic() - self._last_data

    def tof(self):
        with self._lock:
            return self._tof

    def snapshot(self):
        with self._lock:
            return self._pos, self._atti, self._imu

    def alive(self, max_age=0.5):
        with self._lock:
            return self._connected and (time.monotonic() - self._last_data) < max_age

    def drive(self, vx, wz):
        with self._lock:
            chassis = self._chassis
        if chassis is None:
            return
        try:
            # timeout: the EP stops by itself if this node stops sending (dead Pi / dead process).
            chassis.drive_speed(x=vx, y=0.0, z=math.degrees(wz), timeout=0.5)
        except Exception as e:
            with self._lock:
                self._connected, self._error = False, f"下发速度失败：{e}"
                self._chassis = None

    def close(self):
        self._stop = True
        with self._lock:
            robot, self._robot = self._robot, None
            self._chassis, self._connected = None, False
        try:
            if robot is not None:
                robot.close()
        except Exception:
            pass
        self._thread.join(timeout=3.0)


class RmBase(Node):
    def __init__(self):
        super().__init__("base")
        # Ceiling: the EP SDK's drive_speed range (3.5 m/s, 600 deg/s). The operator picks the working limit on the
        # page (speed_limit topic, absolute m/s); without a fresh one the default applies.
        self.max_speed = min(3.5, float(self.declare_parameter("max_speed_mps", 3.5).value))
        self.max_yaw = min(math.radians(600.0), float(self.declare_parameter("max_yaw_radps", math.radians(600.0)).value))
        self.default_speed = min(self.max_speed, float(self.declare_parameter("default_speed_mps", 0.10).value))
        self._speed = (self.default_speed, -100.0)
        self.radius = float(self.declare_parameter("envelope_radius_m", 0.35).value)
        self.cmd_timeout = float(self.declare_parameter("cmd_timeout_s", 0.30).value)
        self.idle_rate = float(self.declare_parameter("idle_rate_hz", 5.0).value)
        rate = float(self.declare_parameter("rate_hz", 20.0).value)
        conn = str(self.declare_parameter("conn_type", "rndis").value)
        sn = str(self.declare_parameter("sn", "").value)
        # Fitted EP ToF sensors per SDK port, "name:x:y:yaw_deg,..." ("-" skips a port), e.g. "-,rear:-0.16:0:180".
        # A typo stops the node instead of silently dropping protection.
        self.tof_slots = parse_layout(str(self.declare_parameter("tof_layout", "").value))
        self.tof_veto = Veto()
        self.tof_reason = ""

        self.conn_type = conn
        self.safety = SafetyState()
        self.link = EpLink(self.get_logger(), conn, sn)
        self._cmd = (0.0, 0.0, -10.0)
        self._cmd_lock = threading.Lock()
        self._vel_ref = None
        self._twist = (0.0, 0.0, 0.0)
        self._last_zero = -10.0

        self.odom_pub = self.create_publisher(Odometry, "odom", 10)
        self.imu_pub = self.create_publisher(Imu, "imu/data", qos_profile_sensor_data)
        self.diag_pub = self.create_publisher(DiagnosticArray, "diagnostics", 10)
        self.tof_pubs = {s.name: self.create_publisher(Range, f"range/tof_{s.name}", qos_profile_sensor_data)
                         for s in self.tof_slots}
        if self.tof_slots:
            self._tf_static = StaticTransformBroadcaster(self)
            self._tf_static.sendTransform([self._tof_frame(s) for s in self.tof_slots])
        self.create_subscription(TwistStamped, "cmd_vel", self._on_cmd, 10)
        self.create_subscription(SpeedLimit, "speed_limit", self._on_speed, QoSProfile(
            depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE))
        self.create_service(Trigger, "~/clear", self._srv_clear)
        self.create_service(Trigger, "~/arm", self._srv_arm)
        self.create_service(Trigger, "~/stop", self._srv_stop)
        self.create_service(Trigger, "~/press_start", self._srv_press_start)
        self.create_timer(1.0 / max(1.0, rate), self._tick)
        self.create_timer(0.5, self._publish_diag)

    # ---------- inputs ----------
    def _on_cmd(self, msg):
        vx = float(msg.twist.linear.x)
        wz = float(msg.twist.angular.z)
        if not (math.isfinite(vx) and math.isfinite(wz)):
            return
        with self._cmd_lock:
            self._cmd = (vx, wz, time.monotonic())

    def _on_speed(self, msg):
        v = float(msg.speed_limit)
        if msg.percentage or not math.isfinite(v) or v <= 0.0:
            return                                    # only absolute limits from the gateway are accepted
        self._speed = (min(v, self.max_speed), time.monotonic())

    def speed_limit(self):
        """The operator's limit while the gateway keeps sending it (1 Hz); the default after 3 s of silence."""
        v, t = self._speed
        return v if time.monotonic() - t < 3.0 else self.default_speed

    def _srv_clear(self, req, res):
        ok, msg = self.safety.clear(self.link.alive())
        res.success, res.message = ok, msg
        return res

    def _srv_arm(self, req, res):
        ok, msg = self.safety.arm(self.link.alive())
        res.success, res.message = ok, msg
        return res

    def _srv_stop(self, req, res):
        ok, msg = self.safety.stop("控制端锁停")
        res.success, res.message = ok, msg
        return res

    def _srv_press_start(self, req, res):
        ok, msg = self.safety.press_start(self.link.alive())
        if ok:
            self.get_logger().info("车上屏启动：RUNNING")
        res.success, res.message = ok, msg
        return res

    # ---------- 20 Hz ----------
    def _tick(self):
        link_ok = self.link.alive()
        if self.safety.tick(link_ok):
            self.get_logger().warn(self.safety.message)

        if self.safety.state == RUNNING and link_ok:
            with self._cmd_lock:
                vx, wz, t = self._cmd
            if time.monotonic() - t > self.cmd_timeout:
                vx, wz = 0.0, 0.0
            limit = self.speed_limit()
            vx = _clamp(vx, -limit, limit)
            wz = _clamp(wz, -self.max_yaw, self.max_yaw)
            envelope = abs(vx) + abs(wz) * self.radius
            if envelope > limit:
                scale = limit / envelope
                vx, wz = vx * scale, wz * scale
            vx, self.tof_reason = self.tof_veto.limit(vx, self.tof_slots, self._tof_readings(), time.monotonic())
            self.link.drive(vx, wz)
        elif link_ok:
            # Idle/locked: keep the EP's own drive timeout refreshed without creating a timer on every tick.
            now = time.monotonic()
            if now - self._last_zero >= 1.0 / max(1.0, self.idle_rate):
                self.link.drive(0.0, 0.0)
                self._last_zero = now

        self._publish_odom()
        self._publish_imu()
        self._publish_tof()

    # ---------- outputs ----------
    def _publish_odom(self):
        if not self.link.alive(1.0):
            return
        (x, y, _), (yaw_deg, _, _), _ = self.link.snapshot()
        yaw = math.radians(yaw_deg)
        now = time.monotonic()
        # The EP reports position/attitude at 10-20 Hz; differentiate over a 0.2 s window so the twist does
        # not alternate between zero and a spike on ticks that fall between two telemetry updates.
        if self._vel_ref is None:
            self._vel_ref = (x, y, yaw, yaw_deg, now)
        elif now - self._vel_ref[4] >= 0.2:
            lx, ly, lyaw, lyaw_deg, lt = self._vel_ref
            dt = now - lt
            dx, dy = x - lx, y - ly
            c, s = math.cos(lyaw), math.sin(lyaw)
            self._twist = ((dx * c + dy * s) / dt,            # world -> base frame
                           (-dx * s + dy * c) / dt,
                           math.radians(_wrap_deg(yaw_deg - lyaw_deg)) / dt)
            self._vel_ref = (x, y, yaw, yaw_deg, now)
        vx, vy, wz = self._twist

        m = Odometry()
        m.header.stamp = self.get_clock().now().to_msg()
        m.header.frame_id = "odom"
        m.child_frame_id = "base_link"
        m.pose.pose.position.x = x
        m.pose.pose.position.y = y
        m.pose.pose.orientation.z = math.sin(yaw / 2.0)
        m.pose.pose.orientation.w = math.cos(yaw / 2.0)
        m.twist.twist.linear.x = vx
        m.twist.twist.linear.y = vy
        m.twist.twist.angular.z = wz
        for i in range(6):
            m.pose.covariance[i * 7] = 1e3
        m.twist.covariance[0] = 0.01
        m.twist.covariance[7] = 0.02          # EP mecanum wheels: lateral slip is real but noisy (we never command it)
        # The yaw rate here is differentiated from the EP's attitude, the same source as /imu/data's orientation;
        # the EKF takes heading from the IMU only (ekf.yaml), so this value is informational.
        m.twist.covariance[35] = 0.01
        self.odom_pub.publish(m)

    def _publish_imu(self):
        if not self.link.alive(1.0):
            return
        _, (yaw_deg, pitch_deg, roll_deg), _ = self.link.snapshot()
        yaw, pitch, roll = (math.radians(v) for v in (yaw_deg, pitch_deg, roll_deg))
        cy, sy = math.cos(yaw / 2.0), math.sin(yaw / 2.0)
        cp, sp = math.cos(pitch / 2.0), math.sin(pitch / 2.0)
        cr, sr = math.cos(roll / 2.0), math.sin(roll / 2.0)
        m = Imu()
        m.header.stamp = self.get_clock().now().to_msg()
        m.header.frame_id = "imu_link"
        m.orientation.x = sr * cp * cy - cr * sp * sy
        m.orientation.y = cr * sp * cy + sr * cp * sy
        m.orientation.z = cr * cp * sy - sr * sp * cy
        m.orientation.w = cr * cp * cy + sr * sp * sy
        # Orientation only: the EP fuses its gyro on board and reports attitude (degrees). Re-deriving a rate from
        # that attitude and fusing it as well would count the same measurement twice; the raw gyro's unit is not
        # documented by the SDK, so it is not published until it is checked on the real EP.
        for i in range(3):
            m.orientation_covariance[i * 3 + i] = 0.01
        m.angular_velocity_covariance[0] = -1.0       # not provided
        m.linear_acceleration_covariance[0] = -1.0    # not provided
        self.imu_pub.publish(m)

    def _tof_readings(self):
        values, t = self.link.tof()
        return [(values[s.port], t) for s in self.tof_slots]

    def _tof_frame(self, s):
        m = TransformStamped()
        m.header.stamp = self.get_clock().now().to_msg()
        m.header.frame_id, m.child_frame_id = "base_link", f"tof_{s.name}"
        m.transform.translation.x, m.transform.translation.y = s.x, s.y
        m.transform.rotation.z, m.transform.rotation.w = math.sin(s.yaw / 2), math.cos(s.yaw / 2)
        return m

    def _publish_tof(self):
        if not self.tof_slots:
            return
        values, t = self.link.tof()
        if time.monotonic() - t > 0.5:
            return
        stamp = self.get_clock().now().to_msg()
        for s in self.tof_slots:
            r = Range()
            r.header.stamp = stamp
            r.header.frame_id = f"tof_{s.name}"
            r.radiation_type = Range.INFRARED
            r.field_of_view = math.radians(20.0)
            r.min_range, r.max_range = 0.05, MAX_M
            d = values[s.port]
            r.range = d if d is not None else float("nan")
            self.tof_pubs[s.name].publish(r)

    def _publish_diag(self):
        connected, error, age = self.link.status()
        st = DiagnosticStatus()
        st.name = self.get_name()                 # the operator gateway matches this exact string ("base")
        st.hardware_id = self.conn_type
        st.level = DiagnosticStatus.OK if self.safety.state == RUNNING else DiagnosticStatus.WARN
        if not connected:
            st.level = DiagnosticStatus.ERROR
        st.message = f"{TEXT[self.safety.state]}：{self.safety.message}"
        st.values = [
            KeyValue(key="state", value=self.safety.state),
            # No e-stop input is wired to the EP or the board yet: say so instead of claiming "released".
            KeyValue(key="estop_released", value="unknown"),
            KeyValue(key="estop_present", value="False"),
            KeyValue(key="imu_valid", value=str(self.link.alive(1.0))),
            KeyValue(key="faults", value=hex(self.safety.faults)),
            KeyValue(key="faults_text", value=self.safety.message if self.safety.faults else ""),
            KeyValue(key="connected", value=str(connected)),
            KeyValue(key="link_error", value=error),
            KeyValue(key="telemetry_age_s", value=f"{age:.2f}"),
            KeyValue(key="speed_limit_mps", value=f"{self.speed_limit():.2f}"),
            KeyValue(key="tof", value=self._tof_text()),
            KeyValue(key="tof_limit", value=self.tof_reason if self.safety.state == RUNNING else ""),
            # For the bench check (ep_bench.py): the SDK's raw gyro z (unit undocumented) next to the yaw rate
            # derived from the attitude (rad/s); their ratio while the car is turned tells the gyro's unit.
            KeyValue(key="gyro_z_raw", value=f"{self.link.snapshot()[2][5]:.4f}"),
            KeyValue(key="yaw_rate_attitude", value=f"{self._twist[2]:.4f}"),
        ]
        arr = DiagnosticArray()
        arr.header.stamp = self.get_clock().now().to_msg()
        arr.status = [st]
        self.diag_pub.publish(arr)

    def _tof_text(self):
        if not self.tof_slots:
            return ""
        values, t = self.link.tof()
        fresh = time.monotonic() - t < 0.5
        return "，".join(f"{s.name} {values[s.port]:.2f} m" if fresh and values[s.port] is not None else f"{s.name} 无数据"
                         for s in self.tof_slots)

    def shutdown(self):
        try:
            self.safety.stop("服务正在关闭")
            self.link.drive(0.0, 0.0)
        finally:
            self.link.close()


def main(args=None):
    rclpy.init(args=args)
    node = RmBase()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.shutdown()
        node.destroy_node()
        rclpy.try_shutdown()
