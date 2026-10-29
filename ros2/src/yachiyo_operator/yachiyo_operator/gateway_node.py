"""operator_gateway: the phone / on-board screen / voice assistant entry point on top of Nav2.

Publishes   operator_lock (std_msgs/Bool, 10 Hz heartbeat; twist_mux locks when it stops, so a dead gateway stops
            the car), cmd_vel_teleop (TwistStamped, only while a phone holds the stick)
Calls       base/clear, base/arm, base/stop, base/press_start (std_srvs/Trigger); Nav2 navigate_to_pose
Reads       diagnostics (bridge state), TF map->base_link, plan, map or global_costmap/costmap, cmd_vel,
            collision_monitor_state, range/*, scan
Serves      the web pages and the HTTP API (yachiyo_operator.http_api) on `bind`:`port`

Leases, pairing and the start rule (slide on the phone, then the physical button on the car) live in core.py.
"""
import base64
import ipaddress
import math
import os
import threading
import time

import rclpy
from rclpy.action import ActionClient
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup, ReentrantCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rclpy.time import Time
from rclpy.qos import QoSProfile, DurabilityPolicy, ReliabilityPolicy, qos_profile_sensor_data
from ament_index_python.packages import get_package_share_directory
from action_msgs.msg import GoalStatus
from diagnostic_msgs.msg import DiagnosticArray
from geometry_msgs.msg import PoseStamped, PoseWithCovarianceStamped, TwistStamped
from nav_msgs.msg import OccupancyGrid, Path
from nav2_msgs.action import NavigateToPose
from nav2_msgs.msg import CollisionMonitorState
from sensor_msgs.msg import LaserScan, Range
from std_msgs.msg import Bool
from std_srvs.srv import Trigger
import tf2_ros

from .core import Authority, Credentials
from .http_api import Gateway, LocalHosts

RANGE_NAMES = ("BLC", "BL", "BR", "BRC", "RF", "RB", "LB", "LF")
CM_ACTION = {0: "", 1: "停车", 2: "降速", 3: "接近限速", 4: "限速"}
NAV_STATUS = {GoalStatus.STATUS_SUCCEEDED: "SUCCEEDED", GoalStatus.STATUS_ABORTED: "ABORTED",
              GoalStatus.STATUS_CANCELED: "CANCELED"}
GOAL_CLEARANCE_M = 0.35   # envelope radius: the car must fit at the goal whatever its final heading
OCCUPIED = 65             # occupancy probability (%) treated as an obstacle, as map_server does
MCU_TEXT = {"OFFLINE":"下位机离线", "LOCKED": "锁定", "IDLE": "已清锁未启动", "ARMED": "等待车上启动按钮", "RUNNING": "运行"}


def yaw_of(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


def _loopback(bind):
    try:
        return ipaddress.ip_address(str(bind)).is_loopback
    except ValueError:
        return False


class OperatorGateway(Node):
    def __init__(self):
        super().__init__("operator_gateway")
        self.simulation = bool(self.declare_parameter("simulation", False).value)
        bind = self.declare_parameter("bind", "127.0.0.1").value
        port = int(self.declare_parameter("port", 8766).value)
        if not _loopback(bind):
            # The API is plain HTTP with bearer tokens: anyone on the same network can read them.
            self.get_logger().warn(
                f"操作网关绑定 {bind}:{port}，页面与令牌走明文 HTTP；仅限隔离网络，或改用 bind:=127.0.0.1 + SSH 隧道")
        # Comma-separated host:port values the pages may be opened with (the Host header is checked). "auto" adds this
        # machine's own name, name.local and IPv4 addresses on the gateway's port (the Pi on DHCP needs no setup).
        hosts = [h.strip() for h in self.declare_parameter("allowed_hosts", "127.0.0.1:8766,localhost:8766").value.split(",") if h.strip()]
        if "auto" in hosts:
            hosts = LocalHosts(port, [h for h in hosts if h != "auto"])
        data_dir = os.path.expanduser(self.declare_parameter("data_dir", "~/.local/share/yachiyo_operator").value)
        web_dir = self.declare_parameter("web_dir", "").value or os.path.join(get_package_share_directory("yachiyo_operator"), "web")
        self.bridge = self.declare_parameter("bridge", "base").value

        self.cb = ReentrantCallbackGroup()
        self.data_lock = threading.Lock()
        self.locked = True
        self.mcu = {"state": "OFFLINE", "values": {}, "message": "", "time": -1.0}
        self.pose = None
        self.path = []
        self.command = (0.0, 0.0)
        self.collision = ""
        self.ranges = {}
        self.scan_min = None
        self.grid = None
        self.grid_source = None
        self.map_revision = 0
        self.map_cache = None
        self.last_grid_time = -10.0
        self.nav_state = "IDLE"
        self.goal_handle = None
        self.goal_token = 0
        self.last_teleop = -10.0

        self.lock_pub = self.create_publisher(Bool, "operator_lock", 10)
        self.teleop_pub = self.create_publisher(TwistStamped, "cmd_vel_teleop", 10)
        self.initial_pose_pub = self.create_publisher(PoseWithCovarianceStamped, "initialpose", 10)
        self.triggers = {n: self.create_client(Trigger, f"{self.bridge}/{n}", callback_group=self.cb)
                        for n in ("clear", "arm", "stop", "press_start")}
        self.nav = ActionClient(self, NavigateToPose, "navigate_to_pose", callback_group=self.cb)
        self.tf = tf2_ros.Buffer()
        self.tf_listener = tf2_ros.TransformListener(self.tf, self)
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE)
        self.create_subscription(DiagnosticArray, "diagnostics", self._on_diag, 10)
        self.create_subscription(Path, "plan", self._on_plan, 10)
        self.create_subscription(OccupancyGrid, "map", lambda m: self._on_grid(m, "map"), latched)
        self.create_subscription(OccupancyGrid, "global_costmap/costmap", lambda m: self._on_grid(m, "costmap"), latched)
        self.create_subscription(TwistStamped, "cmd_vel", self._on_cmd, 10)
        self.create_subscription(CollisionMonitorState, "collision_monitor_state", self._on_cm, 10)
        self.create_subscription(LaserScan, "scan", self._on_scan, qos_profile_sensor_data)
        for n in RANGE_NAMES:
            self.create_subscription(Range, f"range/{n}", lambda m, n=n: self._on_range(n, m), qos_profile_sensor_data)

        self.authority = Authority(self, Credentials.load_or_create(data_dir), lambda: int(time.monotonic() * 1000),
                                   simulation=self.simulation,
                                   max_teleop_mps=float(self.declare_parameter("max_teleop_mps", 0.10).value),
                                   max_teleop_radps=float(self.declare_parameter("max_teleop_radps", 0.28).value))
        # Own groups: a slow bridge service call inside the authority lock must not delay the lock heartbeat.
        self.create_timer(0.1, self._heartbeat, callback_group=MutuallyExclusiveCallbackGroup())
        self.create_timer(0.05, self.authority.tick, callback_group=MutuallyExclusiveCallbackGroup())
        self.create_timer(0.2, self._update_pose)
        self.http = Gateway(self.authority, web_dir, hosts, self.map_view,
                            self._sim_control if self.simulation else None,
                            password_file=os.path.join(data_dir, "password.json"))
        self.http.start(bind, port)
        self.get_logger().info(f"操作网关：http://{bind}:{port}/ （{'仿真' if self.simulation else '实车'}；令牌在 {data_dir}，不在日志中显示）")

    # ---------- robot interface used by core.Authority ----------
    def stop(self, reason):
        with self.data_lock:
            self.locked = True
        self._publish_lock()
        self.cancel()
        self._call_async("stop")
        self.get_logger().warn(f"锁停：{reason}")

    def unlock(self):
        with self.data_lock:
            self.locked = False
        self._publish_lock()

    def clear(self):
        return self._call("clear")

    def arm(self):
        return self._call("arm")

    def press_start(self):
        return self._call("press_start")

    def teleop(self, vx, w, vy=0.0):
        t = TwistStamped()
        t.header.stamp = self.get_clock().now().to_msg()
        t.header.frame_id = "base_link"
        t.twist.linear.x, t.twist.linear.y, t.twist.angular.z = float(vx), float(vy), float(w)
        self.teleop_pub.publish(t)
        self.last_teleop = time.monotonic()

    def set_initial_pose(self, x, y, yaw):
        """Feed AMCL a coarse pose after someone puts the car down (map_mode:=localization)."""
        m = PoseWithCovarianceStamped()
        m.header.stamp = self.get_clock().now().to_msg()
        m.header.frame_id = "map"
        m.pose.pose.position.x, m.pose.pose.position.y = float(x), float(y)
        m.pose.pose.orientation.z = math.sin(float(yaw) / 2.0)
        m.pose.pose.orientation.w = math.cos(float(yaw) / 2.0)
        m.pose.covariance[0] = 0.25        # 0.5 m sigma in x
        m.pose.covariance[7] = 0.25        # 0.5 m sigma in y
        m.pose.covariance[35] = 0.0685     # about 15 degrees in yaw
        self.initial_pose_pub.publish(m)

    def navigate(self, x, y, yaw):
        if not self.nav.server_is_ready():
            self.nav_state = "ABORTED"
            self.get_logger().error("Nav2 未就绪，无法导航")
            return
        goal = NavigateToPose.Goal()
        goal.pose = PoseStamped()
        goal.pose.header.frame_id = "map"
        goal.pose.header.stamp = self.get_clock().now().to_msg()
        goal.pose.pose.position.x, goal.pose.pose.position.y = float(x), float(y)
        if yaw is None:  # no requested heading: keep the direction of travel from the current pose
            p = self.pose
            yaw = math.atan2(y - p[1], x - p[0]) if p else 0.0
        goal.pose.pose.orientation.z, goal.pose.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
        self.goal_token += 1
        token = self.goal_token
        self.nav_state = "NAVIGATING"
        self.nav.send_goal_async(goal).add_done_callback(lambda f: self._on_goal(f, token))

    def cancel(self):
        self.goal_token += 1          # results of older goals are ignored from now on
        h, self.goal_handle = self.goal_handle, None
        if h is not None:
            h.cancel_goal_async()
        if self.nav_state == "NAVIGATING":
            self.nav_state = "CANCELED"

    def snapshot(self):
        now = time.monotonic()
        with self.data_lock:
            fresh = 0 <= now - self.mcu["time"] < 1.5
            mcu_state = self.mcu["state"] if fresh else "OFFLINE"
            v = self.mcu["values"]
            if self.locked or mcu_state in ("OFFLINE", "LOCKED"):
                state = "LOCKED"
            elif mcu_state in ("IDLE", "ARMED"):
                state = mcu_state
            elif self.nav_state == "NAVIGATING":
                state = "NAVIGATING"
            elif now - self.last_teleop < 0.5:
                state = "MANUAL"
            elif self.nav_state == "SUCCEEDED":
                state = "ARRIVED"
            else:
                state = "RUNNING"
            valid = [r for r in self.ranges.values() if r is not None]
            if self.scan_min is not None:
                valid.append(self.scan_min)
            return {
                "state": state, "mcuState": mcu_state, "navState": self.nav_state, "operatorLock": self.locked,
                "mcuText": (self.mcu["message"] or MCU_TEXT[mcu_state]) if fresh else MCU_TEXT["OFFLINE"],
                "mcu": {"fresh": fresh, "estopReleased": v.get("estop_released") == "True",
                        "imuValid": v.get("imu_valid") == "True", "faults": v.get("faults", ""),
                        "pitchDeg": v.get("pitch_deg"), "rollDeg": v.get("roll_deg"),
                        "batteryPercent": v.get("battery_percent"), "epVersion": v.get("ep_version", "")},
                "pose": None if self.pose is None else {"x": self.pose[0], "y": self.pose[1], "yaw": self.pose[2]},
                "path": self.path, "command": {"linear": self.command[0], "angular": self.command[1]},
                "collision": self.collision, "ranges": dict(self.ranges),
                "minClearanceM": min(valid) if valid else None, "mapRevision": self.map_revision,
                "manual": mcu_state == "RUNNING" and self.nav_state != "NAVIGATING",
            }

    # ---------- map ----------
    def map_view(self):
        with self.data_lock:
            if self.map_cache is not None and self.map_cache["revision"] == self.map_revision:
                return self.map_cache
            g = self.grid
            view = {"revision": self.map_revision, "source": self.grid_source,
                    "robot": {"lengthM": 0.32, "widthM": 0.24, "axleFromRearM": 0.16, "envelopeRadiusM": 0.35},
                    "manualEnabled": True}
            if g is not None:
                info = g.info
                # 0..100 occupancy / cost, 255 unknown; the page colours it.
                cells = bytes(255 if c < 0 else min(int(c), 100) for c in g.data)
                view.update({"width": info.width, "height": info.height, "resolution": info.resolution,
                             "origin": [info.origin.position.x, info.origin.position.y, yaw_of(info.origin.orientation)],
                             "cells": base64.b64encode(cells).decode("ascii")})
            self.map_cache = view
            return view

    def check_goal(self, x, y):
        """None if the car fits at (x, y), else the reason. Map: no occupied cell within the envelope radius;
        costmap (already inflated by Nav2): the goal cell is below the inscribed cost (99 of 100)."""
        with self.data_lock:
            g, source = self.grid, self.grid_source
        if g is None:
            return "地图尚未就绪"
        info = g.info
        res, w, h = info.resolution, info.width, info.height
        oyaw = yaw_of(info.origin.orientation)
        dx, dy = x - info.origin.position.x, y - info.origin.position.y
        gx = dx * math.cos(oyaw) + dy * math.sin(oyaw)
        gy = -dx * math.sin(oyaw) + dy * math.cos(oyaw)
        col, row = math.floor(gx / res), math.floor(gy / res)
        if not (0 <= col < w and 0 <= row < h):
            return "目标在地图范围之外"
        if g.data[row * w + col] < 0:
            return "目标处是未探索区域"
        if source == "costmap":
            return "目标离障碍物太近" if g.data[row * w + col] >= 99 else None
        reach = math.ceil(GOAL_CLEARANCE_M / res)
        for r in range(max(0, row - reach), min(h, row + reach + 1)):
            for c in range(max(0, col - reach), min(w, col + reach + 1)):
                if (r - row) ** 2 + (c - col) ** 2 <= reach * reach and g.data[r * w + c] >= OCCUPIED:
                    return f"目标 {GOAL_CLEARANCE_M:.2f} m 内有障碍物"
        return None

    def _on_grid(self, m: OccupancyGrid, source):
        now = time.monotonic()
        with self.data_lock:
            if source == "costmap" and self.grid_source == "map":
                return                      # a real map (SLAM / map server) wins over the rolling costmap
            if source == self.grid_source and now - self.last_grid_time < 2.0:
                return                      # throttle: phones refetch the grid whenever the revision changes
            self.grid, self.grid_source, self.last_grid_time = m, source, now
            self.map_revision += 1

    # ---------- sim ----------
    def _sim_control(self, name, body):
        from .core import AuthorityError
        if name == "pressStart":
            ok, msg = self._call("press_start")
            if not ok:
                raise AuthorityError(409, f"模拟按键失败：{msg}")
        else:
            raise AuthorityError(422, "未知仿真操作")

    # ---------- ROS plumbing ----------
    def _call(self, name, timeout=1.5):
        c = self.triggers[name]
        if not c.wait_for_service(timeout_sec=0.3):
            return False, "下位机桥接服务不可用"
        done = threading.Event()
        fut = c.call_async(Trigger.Request())
        fut.add_done_callback(lambda f: done.set())
        if not done.wait(timeout):
            return False, "下位机桥接无应答"
        r = fut.result()
        return bool(r.success), r.message

    def _call_async(self, name):
        c = self.triggers[name]
        if c.service_is_ready():
            c.call_async(Trigger.Request())

    def _publish_lock(self):
        self.lock_pub.publish(Bool(data=self.locked))

    def _heartbeat(self):
        self._publish_lock()

    def _on_goal(self, fut, token):
        h = fut.result()
        if token != self.goal_token:
            if h is not None and h.accepted:
                h.cancel_goal_async()   # cancelled (or superseded) while the goal was being sent
            return
        if h is None or not h.accepted:
            self.nav_state = "ABORTED"
            return
        self.goal_handle = h
        h.get_result_async().add_done_callback(lambda f: self._on_result(f, token))

    def _on_result(self, fut, token):
        if token != self.goal_token:
            return
        self.goal_handle = None
        self.nav_state = NAV_STATUS.get(fut.result().status, "ABORTED")

    def _on_diag(self, m: DiagnosticArray):
        for s in m.status:
            if s.name == self.bridge:
                values = {kv.key: kv.value for kv in s.values}
                with self.data_lock:
                    self.mcu = {"state": values.get("state", "OFFLINE"), "values": values, "message": s.message,
                                "time": time.monotonic()}

    def _on_plan(self, m: Path):
        pts = [(p.pose.position.x, p.pose.position.y) for p in m.poses]
        step = max(1, len(pts) // 150)
        out = [[round(x, 3), round(y, 3)] for x, y in pts[::step]]
        if pts and (not out or out[-1] != [round(pts[-1][0], 3), round(pts[-1][1], 3)]):
            out.append([round(pts[-1][0], 3), round(pts[-1][1], 3)])
        with self.data_lock:
            self.path = out

    def _on_cmd(self, m: TwistStamped):
        self.command = (m.twist.linear.x, m.twist.angular.z)

    def _on_cm(self, m: CollisionMonitorState):
        self.collision = CM_ACTION.get(m.action_type, "") + (f"（{m.polygon_name}）" if m.action_type else "")

    def _on_scan(self, m: LaserScan):
        hits = [r for r in m.ranges if math.isfinite(r) and m.range_min <= r <= m.range_max]
        self.scan_min = min(hits) if hits else None

    def _on_range(self, name, m: Range):
        with self.data_lock:
            self.ranges[name] = round(m.range, 3) if math.isfinite(m.range) else None

    def _update_pose(self):
        try:
            t = self.tf.lookup_transform("map", "base_link", Time())
        except tf2_ros.TransformException:
            return
        tr = t.transform
        with self.data_lock:
            self.pose = (tr.translation.x, tr.translation.y, yaw_of(tr.rotation))


def main():
    rclpy.init()
    node = OperatorGateway()
    ex = MultiThreadedExecutor(num_threads=4)
    ex.add_node(node)
    try:
        ex.spin()
    except KeyboardInterrupt:
        pass
    finally:
        node.authority.shutdown()
        node.http.stop()
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()
