"""RoboMaster EP base controller on the Orange Pi 5 Plus.

Owns the chassis link, the LOCKED/IDLE/ARMED/RUNNING interlock,
the velocity veto and /odom + /imu/data all live here. Nav2 remains the navigation base;
this node only turns /cmd_vel (TwistStamped) into EP wheel commands.

The EP's own controller stops the motors if no drive_speed arrives for the timeout we pass,
so a dead node/Pi does not leave the chassis driving.
"""
import math
import os
import socket
import threading
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from geometry_msgs.msg import TwistStamped
from nav_msgs.msg import Odometry
from sensor_msgs.msg import BatteryState, Imu, Range
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from std_srvs.srv import Trigger

from .rm_safety import SafetyState, TEXT, RUNNING, LOCKED
from .rm_util import (battery_low, battery_stale, calibrate, choose_conn, gyro_z_radps, limit_envelope,
                      tilt_exceeded, tof_m)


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

    def __init__(self, log, conn_type, sn, ip="", tof=True):
        self._log = log
        self.conn_type = conn_type
        self.sn = sn or None
        self.ip = ip or None
        self.tof_enabled = tof
        self._lock = threading.Lock()
        self._robot = None
        self._chassis = None
        self._connected = False
        self._error = ""
        self._last_data = 0.0
        self._last_pos = 0.0
        self._last_atti = 0.0
        self._pos = (0.0, 0.0, 0.0)
        self._atti = (0.0, 0.0, 0.0)
        self._imu = (0.0,) * 6
        self._last_imu = 0.0
        self._tof = [0] * 4
        self._last_tof = 0.0
        self._bat = -1.0
        self._last_bat = 0.0
        self._version = ""
        self._stop = False
        self._logged_error = False
        self._thread = threading.Thread(target=self._run, name="ep-link", daemon=True)
        self._thread.start()

    # SDK callbacks (SDK threads). The SDK calls callback(subject.data_info(), *args), where data_info()
    # returns one tuple — so each callback takes a single tuple, not unpacked values.
    def _on_pos(self, pos):
        x, y, z = pos
        with self._lock:
            self._pos = (float(x), float(y), float(z))
            self._last_pos = time.monotonic()
            self._last_data = time.monotonic()

    def _on_atti(self, atti):
        yaw, pitch, roll = atti
        with self._lock:
            self._atti = (float(yaw), float(pitch), float(roll))
            self._last_atti = time.monotonic()
            self._last_data = time.monotonic()

    def _on_imu(self, imu):
        ax, ay, az, gx, gy, gz = imu
        with self._lock:
            self._imu = (ax, ay, az, gx, gy, gz)
            self._last_imu = time.monotonic()
            self._last_data = time.monotonic()

    def _on_tof(self, distance):
        try:
            values = [int(v) for v in distance][:4]
        except (TypeError, ValueError):
            return
        if len(values) != 4:
            return
        with self._lock:
            self._tof = values
            self._last_tof = time.monotonic()

    def _on_battery(self, percent):
        with self._lock:
            self._bat = float(percent)
            self._last_bat = time.monotonic()

    @staticmethod
    def _ap_reachable(timeout=0.5):
        try:
            s = socket.create_connection(("192.168.2.1", 20020), timeout=timeout)
            s.close()
            return True
        except OSError:
            return False

    def _run(self):
        while not self._stop:
            try:
                from robomaster import robot as rm_robot
                from robomaster import conn as rm_conn
                from robomaster import config as rm_config
                if not self.ip:
                    # The EP broadcasts its address on UDP 45678; discover before choosing a local address.
                    found = rm_conn.scan_robot_ip(timeout=3.0)
                    if found:
                        self.ip = found
                if self.ip:
                    # STA discovery can be blocked on some networks; a fixed IP skips it.
                    rm_config.ROBOT_IP_STR = self.ip
                conn_type = self.conn_type
                if conn_type == "auto":
                    conn_type = choose_conn(os.path.exists("/sys/class/net/usb0"), self._ap_reachable())
                    self._log.info(f"RM_CONN=auto -> {conn_type}")
                r = rm_robot.Robot()
                # The SDK compares conn_type with `is`; a ROS parameter string is a different object, so map it
                # to the SDK's own constants or every branch falls through (proxy_addr unbound).
                selected = {"ap": rm_conn.CONNECTION_WIFI_AP,
                            "sta": rm_conn.CONNECTION_WIFI_STA,
                            "rndis": rm_conn.CONNECTION_USB_RNDIS}.get(conn_type, conn_type)
                if not r.initialize(conn_type=selected, sn=self.sn):
                    raise RuntimeError("SDK initialize 返回失败")
                ok_pos = r.chassis.sub_position(cs=0, freq=10, callback=self._on_pos)
                ok_atti = r.chassis.sub_attitude(freq=10, callback=self._on_atti)
                self._log.info(f"订阅 position={ok_pos} attitude={ok_atti}")
                try:
                    ok_imu = r.chassis.sub_imu(freq=10, callback=self._on_imu)
                    self._log.info(f"订阅 imu={ok_imu}")
                except Exception as e:                       # optional: yaw still comes from the attitude feed
                    self._log.warn(f"IMU 订阅失败：{e}")
                if self.tof_enabled:
                    try:
                        ok_tof = r.sensor.sub_distance(freq=10, callback=self._on_tof)
                        self._log.info(f"订阅 tof={ok_tof}")
                    except Exception as e:                   # optional: firmware may not expose the ToF module
                        self._log.warn(f"ToF 订阅失败：{e}")
                try:
                    r.battery.sub_battery_info(freq=1, callback=self._on_battery)
                except Exception as e:
                    self._log.warn(f"电池订阅失败：{e}")
                try:
                    version = r.get_version()
                except Exception:
                    version = ""
                with self._lock:
                    now = time.monotonic()
                    self._robot, self._chassis = r, r.chassis
                    self._connected, self._error, self._last_data = True, "", now
                    # A fresh connection gives every feed its full timeout window before it is called stale.
                    self._last_pos = self._last_atti = self._last_imu = now
                    self._last_tof = self._last_bat = now
                    self._logged_error = False
                    self._version = version
                self._log.info(f"RoboMaster EP 已连接（{self.conn_type}，固件 {version or '未知'}）")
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

    def snapshot(self):
        with self._lock:
            return self._pos, self._atti, self._imu

    def tof(self):
        with self._lock:
            return list(self._tof), time.monotonic() - self._last_tof

    def imu(self):
        with self._lock:
            return self._imu, time.monotonic() - self._last_imu

    def battery(self):
        with self._lock:
            return self._bat, time.monotonic() - self._last_bat

    def version(self):
        with self._lock:
            return self._version

    def alive(self, max_age=0.5):
        with self._lock:
            return self._connected and (time.monotonic() - self._last_data) < max_age

    def attitude(self):
        """Attitude plus its own age. The link can be alive on the IMU feed while attitude is frozen."""
        with self._lock:
            return self._atti, time.monotonic() - self._last_atti

    def position(self):
        with self._lock:
            return self._pos, time.monotonic() - self._last_pos

    def drive(self, vx, vy, wz):
        with self._lock:
            chassis = self._chassis
        if chassis is None:
            return
        try:
            # timeout: the EP stops by itself if this node stops sending (dead Pi / dead process).
            chassis.drive_speed(x=vx, y=vy, z=math.degrees(wz), timeout=0.5)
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
        self.max_speed = float(self.declare_parameter("max_speed_mps", 0.10).value)
        self.max_yaw = float(self.declare_parameter("max_yaw_radps", 0.30).value)
        self.radius = float(self.declare_parameter("envelope_radius_m", 0.35).value)
        self.cmd_timeout = float(self.declare_parameter("cmd_timeout_s", 0.30).value)
        self.idle_rate = float(self.declare_parameter("idle_rate_hz", 5.0).value)
        rate = float(self.declare_parameter("rate_hz", 20.0).value)
        conn = str(self.declare_parameter("conn_type", "rndis").value)
        sn = str(self.declare_parameter("sn", "").value)
        self.robot_ip = str(self.declare_parameter("robot_ip", "").value)
        self.tof_names = [s.strip() for s in str(self.declare_parameter("tof_names", "RF,RB,LF,LB").value).split(",") if s.strip()][:4]
        self.tof_fov = float(self.declare_parameter("tof_fov_rad", 0.10).value)
        self.tof_min = float(self.declare_parameter("tof_min_m", 0.02).value)
        self.tof_max = float(self.declare_parameter("tof_max_m", 4.0).value)
        # Calibration: flip if the EP's axes run opposite to ROS; scale the published twist.
        self.invert_vx = bool(self.declare_parameter("invert_vx", False).value)
        self.invert_wz = bool(self.declare_parameter("invert_wz", False).value)
        self.odom_vx_scale = float(self.declare_parameter("odom_vx_scale", 1.0).value)
        self.odom_vy_scale = float(self.declare_parameter("odom_vy_scale", 1.0).value)
        self.odom_wz_scale = float(self.declare_parameter("odom_wz_scale", 1.0).value)
        # The vendored SDK does not document the gyro unit or axis sign; these are calibrated on the car.
        self.gyro_sign = float(self.declare_parameter("imu_gyro_z_sign", 1.0).value)
        self.gyro_scale = float(self.declare_parameter("imu_gyro_z_scale", 1.0).value)
        self.gyro_bias = float(self.declare_parameter("imu_gyro_z_bias", 0.0).value)
        self.min_battery = float(self.declare_parameter("min_battery_percent", 15.0).value)
        self.max_tilt = float(self.declare_parameter("max_tilt_deg", 30.0).value)
        # Fail closed on a dead feed: a missing attitude or battery reading is not a healthy one.
        self.attitude_timeout = float(self.declare_parameter("attitude_timeout_s", 1.0).value)
        self.battery_timeout = float(self.declare_parameter("battery_timeout_s", 30.0).value)
        self.require_battery = bool(self.declare_parameter("require_battery", True).value)

        self.conn_type = conn
        self.safety = SafetyState()
        self.link = EpLink(self.get_logger(), conn, sn, self.robot_ip, bool(self.tof_names))
        self._cmd = (0.0, 0.0, 0.0, -10.0)
        self._cmd_lock = threading.Lock()
        self._vel_ref = None
        self._twist = (0.0, 0.0, 0.0)
        self._wz = 0.0
        self._last_zero = -10.0
        self._last_bat_pub = -10.0
        self._last_range_pub = -10.0
        self._was_alive = False
        self._last_scale_log = -10.0
        self._envelope_scale = 1.0

        self.odom_pub = self.create_publisher(Odometry, "odom", 10)
        self.imu_pub = self.create_publisher(Imu, "imu/data", qos_profile_sensor_data)
        self.tof_pubs = {n: self.create_publisher(Range, f"range/{n}", qos_profile_sensor_data) for n in self.tof_names}
        self.bat_pub = self.create_publisher(BatteryState, "battery_state", 10)
        self.diag_pub = self.create_publisher(DiagnosticArray, "diagnostics", 10)
        self.create_subscription(TwistStamped, "cmd_vel", self._on_cmd, 10)
        self.create_service(Trigger, "~/clear", self._srv_clear)
        self.create_service(Trigger, "~/arm", self._srv_arm)
        self.create_service(Trigger, "~/stop", self._srv_stop)
        self.create_service(Trigger, "~/press_start", self._srv_press_start)
        self.create_timer(1.0 / max(1.0, rate), self._tick)
        self.create_timer(0.5, self._publish_diag)

    # ---------- inputs ----------
    def _on_cmd(self, msg):
        vx = float(msg.twist.linear.x)
        vy = float(msg.twist.linear.y)
        wz = float(msg.twist.angular.z)
        if not all(math.isfinite(v) for v in (vx, vy, wz)):
            return
        with self._cmd_lock:
            self._cmd = (vx, vy, wz, time.monotonic())

    def _blocked_reason(self):
        # Per-stream freshness: the link can be alive on the IMU feed while attitude is frozen, and a
        # missing attitude/battery reading must lock, not pass as "level and charged".
        _, (_, pitch, roll), _ = self.link.snapshot()
        _, atti_age = self.link.attitude()
        if atti_age > self.attitude_timeout:
            return f"姿态数据过期（{atti_age:.1f} s）"
        if tilt_exceeded(pitch, roll, self.max_tilt):
            return f"倾斜超限（pitch {pitch:.0f}°，roll {roll:.0f}°）"
        bat, age = self.link.battery()
        if battery_low(bat, age, self.min_battery):
            return f"电量过低（{bat:.0f}%）"
        if self.require_battery and battery_stale(age, self.battery_timeout):
            return f"电池数据缺失（{age:.0f} s），不能判断电量"
        return ""

    def _srv_clear(self, req, res):
        why = self._blocked_reason()
        if why:
            res.success, res.message = False, why
            return res
        ok, msg = self.safety.clear(self.link.alive())
        res.success, res.message = ok, msg
        return res

    def _srv_arm(self, req, res):
        why = self._blocked_reason()
        if why:
            res.success, res.message = False, why
            return res
        ok, msg = self.safety.arm(self.link.alive())
        res.success, res.message = ok, msg
        return res

    def _srv_stop(self, req, res):
        ok, msg = self.safety.stop("控制端锁停")
        res.success, res.message = ok, msg
        return res

    def _srv_press_start(self, req, res):
        why = self._blocked_reason()
        if why:
            res.success, res.message = False, why
            return res
        ok, msg = self.safety.press_start(self.link.alive())
        if ok:
            self.get_logger().info("车上屏启动：RUNNING")
        res.success, res.message = ok, msg
        return res

    # ---------- 20 Hz ----------
    def _tick(self):
        link_ok = self.link.alive()
        if self._was_alive and not link_ok:
            # The EP position may continue or reset across a reconnect; never differentiate across the gap.
            self._vel_ref = None
        self._was_alive = link_ok
        if link_ok and self.safety.state != LOCKED:
            why = self._blocked_reason()
            if why:
                self.safety.lock(why)
                self.get_logger().warn(why)
        if self.safety.tick(link_ok):
            self.get_logger().warn(self.safety.message)

        if self.safety.state == RUNNING and link_ok:
            with self._cmd_lock:
                vx, vy, wz, t = self._cmd
            if time.monotonic() - t > self.cmd_timeout:
                vx = vy = wz = 0.0
            if self.invert_vx:
                vx = -vx
            if self.invert_wz:
                wz = -wz
            vx = _clamp(vx, -self.max_speed, self.max_speed)
            vy = _clamp(vy, -self.max_speed, self.max_speed)
            wz = _clamp(wz, -self.max_yaw, self.max_yaw)
            vx, vy, wz, scale = limit_envelope(vx, vy, wz, self.max_speed, self.radius)
            self._envelope_scale = scale
            if scale < 1.0:
                now = time.monotonic()
                if now - self._last_scale_log >= 5.0:
                    self._last_scale_log = now
                    self.get_logger().info(
                        f"外廓限幅：命令超出 |v|+|w|·R ≤ {self.max_speed:.2f}，执行 {scale:.0%}")
            self.link.drive(vx, vy, wz)
        elif link_ok:
            # Idle/locked: keep the EP's own drive timeout refreshed without creating a timer on every tick.
            now = time.monotonic()
            if now - self._last_zero >= 1.0 / max(1.0, self.idle_rate):
                self.link.drive(0.0, 0.0, 0.0)
                self._last_zero = now

        self._publish_odom()
        self._publish_imu()
        self._publish_ranges()
        self._publish_battery()

    # ---------- outputs ----------
    def _publish_odom(self):
        if not self.link.alive(1.0):
            return
        (x, y, _), (yaw_deg, _, _), _ = self.link.snapshot()
        _, pos_age = self.link.position()
        if pos_age > 0.5:
            # A frozen pose would publish zero twist and the EKF would conclude the car stopped.
            # Publishing nothing lets the EKF time out, which stops Nav2 instead.
            self._vel_ref = None          # do not differentiate across the gap when the feed returns
            return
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
        vx, vy, wz = calibrate(self._twist[0], self._twist[1], self._twist[2],
                               self.invert_vx, self.invert_wz,
                               self.odom_vx_scale, self.odom_vy_scale, self.odom_wz_scale)
        self._wz = wz

        # The pose below is the EP's own dead-reckoned position and is NOT the odom->base_link transform:
        # robot_localization integrates the twist instead. Pose covariance is set to 1e3 so nothing fuses it.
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
        m.twist.covariance[7] = 0.02          # mecanum: lateral motion is real but noisy
        m.twist.covariance[35] = 0.01
        self.odom_pub.publish(m)

    def _publish_imu(self):
        if not self.link.alive(1.0):
            return
        _, (yaw_deg, pitch_deg, roll_deg), _ = self.link.snapshot()
        imu, imu_age = self.link.imu()
        _, atti_age = self.link.attitude()
        gyro_ok = imu_age <= 0.5
        atti_ok = atti_age <= self.attitude_timeout
        # The gyro feed is the real rate; the /odom derivative is only a fallback when the IMU stops.
        wz = gyro_z_radps(imu[5], self.gyro_sign, self.gyro_scale, self.gyro_bias) if gyro_ok else self._wz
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
        m.angular_velocity.z = wz
        for i in range(3):
            m.orientation_covariance[i * 3 + i] = 0.01 if atti_ok else 1e6
        m.orientation_covariance[8] = 0.05          # yaw comes from the EP's fused heading: weakest axis
        for i in range(3):
            m.angular_velocity_covariance[i * 3 + i] = 1e6
        m.angular_velocity_covariance[8] = 0.01 if gyro_ok else 1e6
        for i in range(9):
            m.linear_acceleration_covariance[i] = -1.0    # not used by the EKF
        self.imu_pub.publish(m)

    def _publish_ranges(self):
        if not self.tof_pubs:
            return
        now = time.monotonic()
        if now - self._last_range_pub < 0.1:      # 10 Hz is enough for a range sensor
            return
        self._last_range_pub = now
        if not self.link.alive(1.0):
            return
        values, age = self.link.tof()
        stale = age > 0.5
        for i, name in enumerate(self.tof_names):
            raw = values[i] if i < len(values) else 0
            d = tof_m(raw, self.tof_min, self.tof_max, stale)   # invalid must not read as clear space
            m = Range()
            m.header.stamp = self.get_clock().now().to_msg()
            m.header.frame_id = f"range_{name}"
            m.radiation_type = Range.INFRARED
            m.field_of_view = self.tof_fov
            m.min_range = self.tof_min
            m.max_range = self.tof_max
            m.range = d
            self.tof_pubs[name].publish(m)

    def _publish_battery(self):
        now = time.monotonic()
        if now - self._last_bat_pub < 1.0:
            return
        self._last_bat_pub = now
        percent, age = self.link.battery()
        m = BatteryState()
        m.header.stamp = self.get_clock().now().to_msg()
        m.present = True
        m.percentage = percent / 100.0 if age < 5.0 and percent >= 0.0 else float("nan")
        m.power_supply_status = BatteryState.POWER_SUPPLY_STATUS_UNKNOWN
        self.bat_pub.publish(m)

    def _publish_diag(self):
        connected, error, age = self.link.status()
        bat, bat_age = self.link.battery()
        tof, tof_age = self.link.tof()
        imu, imu_age = self.link.imu()
        _, pos_age = self.link.position()
        _, atti_age = self.link.attitude()
        _, (_, pitch, roll), _ = self.link.snapshot()
        st = DiagnosticStatus()
        st.name = self.get_name()                 # the operator gateway matches this exact string ("base")
        st.hardware_id = self.conn_type
        st.level = DiagnosticStatus.OK if self.safety.state == RUNNING else DiagnosticStatus.WARN
        if not connected:
            st.level = DiagnosticStatus.ERROR
        st.message = f"{TEXT[self.safety.state]}：{self.safety.message}"
        st.values = [
            KeyValue(key="state", value=self.safety.state),
            KeyValue(key="estop_released", value="True"),
            KeyValue(key="imu_valid", value=str(imu_age <= 0.5)),
            KeyValue(key="attitude_age_s", value=f"{atti_age:.2f}"),
            KeyValue(key="attitude_valid", value=str(atti_age <= self.attitude_timeout)),
            KeyValue(key="position_age_s", value=f"{pos_age:.2f}"),
            KeyValue(key="position_valid", value=str(pos_age <= 0.5)),
            KeyValue(key="envelope_scale", value=f"{self._envelope_scale:.3f}"),
            KeyValue(key="motion_limited", value=str(self._envelope_scale < 0.999)),
            KeyValue(key="faults", value=hex(self.safety.faults)),
            KeyValue(key="faults_text", value=self.safety.message if self.safety.faults else ""),
            KeyValue(key="connected", value=str(connected)),
            KeyValue(key="link_error", value=error),
            KeyValue(key="telemetry_age_s", value=f"{age:.2f}"),
            KeyValue(key="battery_percent", value=f"{bat:.0f}" if bat_age < 5.0 and bat >= 0.0 else "unknown"),
            KeyValue(key="pitch_deg", value=f"{pitch:.1f}"),
            KeyValue(key="roll_deg", value=f"{roll:.1f}"),
            KeyValue(key="ep_version", value=self.link.version()),
            KeyValue(key="tof_age_s", value=f"{tof_age:.2f}"),
            KeyValue(key="tof_mm", value=",".join(str(v) for v in tof)),
            KeyValue(key="gyro_z_degps", value=f"{imu[5]:.2f}"),
            KeyValue(key="gyro_age_s", value=f"{imu_age:.2f}"),
            KeyValue(key="gyro_valid", value=str(imu_age <= 0.5)),
        ]
        arr = DiagnosticArray()
        arr.header.stamp = self.get_clock().now().to_msg()
        arr.status = [st]
        self.diag_pub.publish(arr)

    def shutdown(self):
        try:
            self.safety.stop("服务正在关闭")
            self.link.drive(0.0, 0.0, 0.0)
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
