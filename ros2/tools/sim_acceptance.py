"""Acceptance checks against a running `ros2 launch yachiyo_bringup sim.launch.py` (test hall, spawn at 1.5, 4.0).

Run inside the ROS environment:  python3 sim_acceptance.py
Map frame = odom frame = spawn pose (no lidar), so world (x, y) = map (x + 1.5, y + 4.0).
"""
import math
import sys
import time

import rclpy
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from geometry_msgs.msg import PoseStamped, Twist, TwistStamped
from nav_msgs.msg import Odometry
from nav2_msgs.action import NavigateToPose
from nav2_msgs.msg import CollisionMonitorState
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import Imu, LaserScan
from std_msgs.msg import Bool
from nav2_msgs.msg import SpeedLimit
from rclpy.qos import QoSProfile, DurabilityPolicy, ReliabilityPolicy

SPAWN = (1.5, 4.0)
R = 0.35  # envelope radius used by the bridge and firmware


class Probe(Node):
    def __init__(self):
        super().__init__("sim_acceptance")
        self.seen = {}
        self.pose = None
        self.cmd = None
        self.max_envelope = 0.0
        self.cm_state = None
        for name, typ, qos in (("odom", Odometry, 10), ("imu/data", Imu, qos_profile_sensor_data), ("scan", LaserScan, qos_profile_sensor_data)):
            self.create_subscription(typ, name, lambda m, n=name: self.seen.__setitem__(n, m), qos)
        self.create_subscription(Odometry, "odometry/filtered", self._on_pose, 10)
        # Simulated time: the real-time factor varies with host load, so distances are judged against sim time.
        self.sim_t = None
        self.create_subscription(Clock, "clock", lambda m: setattr(self, "sim_t", m.clock.sec + m.clock.nanosec * 1e-9), 10)
        self.nav_max_envelope = 0.0
        self.create_subscription(TwistStamped, "cmd_vel", self._on_nav_cmd, 10)
        # cmd_vel_gz is what is actually applied (after the bridge stand-in's timeout and envelope scaling).
        self.create_subscription(Twist, "cmd_vel_gz", self._on_cmd, 10)
        self.create_subscription(CollisionMonitorState, "collision_monitor_state", lambda m: setattr(self, "cm_state", m), 10)
        self.teleop = self.create_publisher(TwistStamped, "cmd_vel_teleop", 10)
        self.lock = self.create_publisher(Bool, "operator_lock", 10)
        # operator_lock is a heartbeat (twist_mux timeout 0.5 s); without operator_gateway this probe sends it.
        self.lock_value = False   # None: send nothing (as if operator_gateway had crashed)
        self.lock_sent = 0.0
        self.nav = ActionClient(self, NavigateToPose, "navigate_to_pose")
        # The operator's speed limit (normally the gateway's, 1 Hz); None = not sent (default 0.10 m/s applies).
        self.speed_pub = self.create_publisher(SpeedLimit, "speed_limit", QoSProfile(
            depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE))
        self.speed_value, self.speed_sent = None, 0.0
        self.max_speed_seen = 0.0

    def _on_pose(self, m):
        p = m.pose.pose
        self.pose = (p.position.x, p.position.y, 2 * math.atan2(p.orientation.z, p.orientation.w))

    def _on_cmd(self, m):
        self.cmd = m
        self.max_speed_seen = max(self.max_speed_seen, abs(m.linear.x))
        self.max_envelope = max(self.max_envelope, abs(m.linear.x) + abs(m.angular.z) * R)

    def _on_nav_cmd(self, m):
        self.nav_max_envelope = max(self.nav_max_envelope, abs(m.twist.linear.x) + abs(m.twist.angular.z) * R)

    def spin_for(self, s, every=None):
        end = time.monotonic() + s
        while time.monotonic() < end:
            if self.speed_value is not None and time.monotonic() - self.speed_sent >= 1.0:
                self.speed_sent = time.monotonic()
                self.speed_pub.publish(SpeedLimit(percentage=False, speed_limit=float(self.speed_value)))
            if self.lock_value is not None and time.monotonic() - self.lock_sent >= 0.1:
                self.lock_sent = time.monotonic()
                self.lock.publish(Bool(data=self.lock_value))
            if every:
                every()
            rclpy.spin_once(self, timeout_sec=0.05)

    def drive(self, vx, w, seconds):
        def send():
            t = TwistStamped(); t.header.stamp = self.get_clock().now().to_msg()
            t.twist.linear.x = vx; t.twist.angular.z = w
            self.teleop.publish(t)
        last = [0.0]
        def every():
            if time.monotonic() - last[0] >= 0.1:
                last[0] = time.monotonic(); send()
        self.spin_for(seconds, every)


def world(p):
    return (p[0] + SPAWN[0], p[1] + SPAWN[1])


def main():
    rclpy.init()
    n = Probe()
    results = []

    def check(name, ok, detail=""):
        results.append(ok)
        print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""), flush=True)

    n.spin_for(5.0)
    check("sensors publish (odom, imu, lidar, EKF)", all(k in n.seen for k in ("odom", "imu/data", "scan")) and n.pose is not None,
          f"seen={sorted(n.seen)} pose={n.pose}")

    start, t_start = n.pose, n.sim_t
    n.drive(0.08, 0.0, 3.0)
    moved = math.dist(start[:2], n.pose[:2])
    sim_dt = n.sim_t - t_start
    check("phone teleop drives the base", sim_dt > 0.5 and moved > 0.6 * 0.08 * sim_dt,
          f"moved {moved:.2f} m in {sim_dt:.1f} s sim time (real-time factor {sim_dt / 3.0:.2f})")
    n.spin_for(0.6)
    p0 = n.pose; n.spin_for(1.0)
    check("release stops (0.3 s timeout)", n.cmd is not None and abs(n.cmd.linear.x) < 1e-6 and math.dist(p0[:2], n.pose[:2]) < 0.01,
          f"applied {n.cmd.linear.x if n.cmd else None}, drift {math.dist(p0[:2], n.pose[:2]):.3f} m")

    def drive_locked():
        t = TwistStamped(); t.header.stamp = n.get_clock().now().to_msg(); t.twist.linear.x = 0.08
        n.teleop.publish(t)
    n.lock_value = True
    n.spin_for(0.3)               # lock engaged first (a lock-stop precedes any later stick input)
    before = n.pose
    n.spin_for(2.0, drive_locked)
    check("operator lock beats teleop", math.dist(before[:2], n.pose[:2]) < 0.02, f"moved {math.dist(before[:2], n.pose[:2]):.3f} m")
    n.lock_value = None
    before = n.pose
    n.spin_for(2.0, drive_locked)
    check("no operator_lock heartbeat (gateway down) stops teleop", math.dist(before[:2], n.pose[:2]) < 0.02,
          f"moved {math.dist(before[:2], n.pose[:2]):.3f} m")
    n.lock_value = False; n.spin_for(0.5)

    # Nav2 goal 1.5 m ahead of the current position (still clear of the block).
    if not n.nav.wait_for_server(timeout_sec=10.0):
        check("navigate_to_pose server available", False); return finish(n, results)
    goal = NavigateToPose.Goal()
    goal.pose = PoseStamped(); goal.pose.header.frame_id = "map"
    target = (n.pose[0] + 1.2, n.pose[1] + 0.5)
    goal.pose.pose.position.x, goal.pose.pose.position.y = target
    goal.pose.pose.orientation.w = 1.0
    fut = n.nav.send_goal_async(goal)
    rclpy.spin_until_future_complete(n, fut, timeout_sec=10.0)
    handle = fut.result()
    res_fut = handle.get_result_async()
    t0 = time.monotonic()
    while not res_fut.done() and time.monotonic() - t0 < 120:
        n.spin_for(0.1)
    status = res_fut.result().status if res_fut.done() else None
    err = math.dist(target, n.pose[:2])
    check("Nav2 reaches a goal 1.3 m away", status == 4 and err < 0.15, f"status={status} error={err:.2f} m in {time.monotonic() - t0:.0f} s")

    # Drive straight at the block (world x = 4.5): the collision monitor must stop us outside the stop zone.
    def turn_to(yaw_target):
        for _ in range(200):
            e = math.atan2(math.sin(yaw_target - n.pose[2]), math.cos(yaw_target - n.pose[2]))
            if abs(e) < 0.03:
                break
            n.drive(0.0, max(-0.25, min(0.25, 1.5 * e)), 0.1)
    turn_to(0.0)
    n.drive(0.08, 0.0, 25.0)
    front = world(n.pose)[0] + 0.16          # EP: half length 0.16 m
    gap = 4.5 - front
    action = n.cm_state.action_type if n.cm_state else None
    check("collision monitor stops before the block", 0.30 <= gap <= 0.75, f"front edge {front:.2f}, gap {gap:.2f} m, action={action}")
    check("applied outline speed |v|+|w|R <= 0.10 m/s", n.max_envelope <= 0.1 + 1e-6,
          f"applied max {n.max_envelope:.3f}; Nav2 output max {n.nav_max_envelope:.3f} (scaled by the bridge)")

    # Stopped in front of the block, the car must still be able to back away (no all-directions stop box).
    x0 = world(n.pose)[0]
    n.drive(-0.08, 0.0, 4.0)
    check("after stopping it can back away", x0 - world(n.pose)[0] > 0.15, f"backed {x0 - world(n.pose)[0]:.2f} m")

    # The page's speed limit at 1.0 m/s: drive straight at the block again; it must stop short of it.
    n.speed_value = 1.0
    n.drive(-0.5, 0.0, 3.0)                  # room for a run-up
    n.drive(0.0, 0.0, 1.0)
    n.max_speed_seen = 0.0
    n.drive(1.0, 0.0, 8.0)
    front = world(n.pose)[0] + 0.16
    gap = 4.5 - front
    check("at 1.0 m/s the collision monitor still stops short of the block", gap > 0.10 and n.max_speed_seen > 0.5,
          f"top applied {n.max_speed_seen:.2f} m/s, stopped with gap {gap:.2f} m")
    n.speed_value = 0.10
    return finish(n, results)


def finish(n, results):
    print(f"{sum(results)}/{len(results)} checks passed", flush=True)
    n.destroy_node(); rclpy.shutdown()
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
