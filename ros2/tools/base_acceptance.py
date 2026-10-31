"""Hardware-free acceptance for the RoboMaster EP base controller.

Runs the real `robomaster_base` node against the SDK stand-in in ros2/tools/fake_robomaster, on an isolated
ROS domain, and drives it through the same service/topic contract the operator gateway uses.

  PYTHONPATH=ros2/tools/fake_robomaster python3 ros2/tools/base_acceptance.py

Prints PASS/FAIL lines and exits 1 on any failure. No EP, no serial port, no motion.
"""
import json
import os
import subprocess
import sys
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy
from geometry_msgs.msg import TwistStamped
from nav2_msgs.msg import SpeedLimit
from nav_msgs.msg import Odometry
from sensor_msgs.msg import Range
from rclpy.qos import qos_profile_sensor_data
from diagnostic_msgs.msg import DiagnosticArray
from std_srvs.srv import Trigger

DOMAIN = os.environ.get("BASE_TEST_DOMAIN", "99")
REPORT = os.environ.get("FAKE_RM_REPORT", "/tmp/fake-rm.json")
CONTROL = os.environ.get("FAKE_RM_CONTROL", "/tmp/fake-rm-control.json")


def world(**control):
    """What the fake EP sees: ToF readings (mm per port) and whether the link is up."""
    with open(CONTROL, "w", encoding="utf-8") as f:
        json.dump(control, f)
fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f" :: {detail}" if detail else ""))
    if not ok:
        fails.append(name)


def report():
    try:
        with open(REPORT, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"speed": [0.0, 0.0, 0.0], "calls": 0}


class Probe(Node):
    def __init__(self):
        super().__init__("base_probe")
        self.state = None
        self.odom = None
        self.tof_limit = ""
        self.tof_rear = None
        self.create_subscription(Range, "range/tof_rear", lambda m: setattr(self, "tof_rear", m.range), qos_profile_sensor_data)
        self.create_subscription(DiagnosticArray, "diagnostics", self._diag, 10)
        qos = QoSProfile(depth=5, reliability=ReliabilityPolicy.RELIABLE)
        self.create_subscription(Odometry, "odom", self._odom, qos)
        self.cmd = self.create_publisher(TwistStamped, "cmd_vel", 10)
        self.speed = self.create_publisher(SpeedLimit, "speed_limit", QoSProfile(
            depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE))
        self._srv = {n: self.create_client(Trigger, f"base/{n}") for n in ("clear", "arm", "stop", "press_start")}

    def _diag(self, m):
        for s in m.status:
            if s.name == "base":
                values = {kv.key: kv.value for kv in s.values}
                self.state = values.get("state")
                self.tof_limit = values.get("tof_limit", "")

    def _odom(self, m):
        self.odom = m

    def call(self, name):
        c = self._srv[name]
        if not c.wait_for_service(timeout_sec=10.0):
            raise RuntimeError(f"service base/{name} not available")
        fut = c.call_async(Trigger.Request())
        rclpy.spin_until_future_complete(self, fut, timeout_sec=5.0)
        r = fut.result()
        return bool(r.success), r.message

    def wait_state(self, want, seconds=1.5):
        """Diagnostics go out at 2 Hz: wait for the state instead of sampling once."""
        end = time.time() + seconds
        while time.time() < end and self.state != want:
            rclpy.spin_once(self, timeout_sec=0.05)
        return self.state == want

    def limit(self, v):
        m = SpeedLimit()
        m.percentage, m.speed_limit = False, float(v)
        self.speed.publish(m)

    def spin_for(self, seconds, publish=None):
        end = time.time() + seconds
        while time.time() < end:
            if publish is not None:
                t = TwistStamped()
                t.header.stamp = self.get_clock().now().to_msg()
                t.header.frame_id = "base_link"
                t.twist.linear.x, t.twist.angular.z = publish
                self.cmd.publish(t)
            rclpy.spin_once(self, timeout_sec=0.05)
        return


def main():
    os.environ["ROS_DOMAIN_ID"] = str(DOMAIN)
    fake = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_robomaster")
    env = dict(os.environ)
    env["PYTHONPATH"] = fake + os.pathsep + env.get("PYTHONPATH", "")
    env["ROS_DOMAIN_ID"] = str(DOMAIN)

    world(tof=[0, 3000, 0, 0])                          # one ToF on port 2 looking backwards, 3 m free
    node = subprocess.Popen(["ros2", "run", "yachiyo_base", "robomaster_base", "--ros-args",
                             "-p", "conn_type:=rndis", "-p", "rate_hz:=20.0", "-p", "tof_layout:=-,rear:-0.16:0:180"],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    rclpy.init()
    p = Probe()
    try:
        p.spin_for(6.0)
        check("base node publishes diagnostics", p.state is not None, str(p.state))
        check("starts LOCKED", p.state == "LOCKED", str(p.state))
        check("clear without arming refuses start", p.call("press_start")[0] is False)

        ok, msg = p.call("clear")
        check("clear -> IDLE", ok and p.wait_state("IDLE"), f"{ok} {msg} {p.state}")
        ok, msg = p.call("arm")
        check("arm -> ARMED", ok and p.wait_state("ARMED"), f"{ok} {msg} {p.state}")
        ok, msg = p.call("press_start")
        check("press_start -> RUNNING", ok and p.wait_state("RUNNING"), f"{ok} {msg} {p.state}")

        p.spin_for(1.0, publish=(0.08, 0.2))
        p.spin_for(0.2)
        spd = report()["speed"]
        check("command reaches the EP", abs(spd[0]) > 0.001 and abs(spd[2]) > 0.1, str(spd))
        check("odometry published", p.odom is not None)
        if p.odom is not None:
            vx = p.odom.twist.twist.linear.x
            check("odometry carries forward speed", vx > 0.001, f"vx={vx:.3f} x={p.odom.pose.pose.position.x:.3f} y={p.odom.pose.pose.position.y:.3f}")

        p.spin_for(0.8)                                  # stop publishing: 0.3 s timeout + tick
        spd = report()["speed"]
        check("release -> EP receives zero", abs(spd[0]) < 1e-6 and abs(spd[2]) < 1e-6, str(spd))

        # Operator speed limit (gateway's /speed_limit): followed, capped at the EP ceiling, default when silent.
        p.limit(0.5)
        p.spin_for(0.8, publish=(2.0, 0.0))
        spd = report()["speed"]
        check("speed_limit 0.5 m/s is followed", 0.45 < spd[0] <= 0.5 + 1e-6, str(spd))
        p.limit(9.0)
        p.spin_for(0.8, publish=(9.0, 0.0))
        spd = report()["speed"]
        check("speed_limit above the EP ceiling is capped at 3.5 m/s", 3.0 < spd[0] <= 3.5 + 1e-6, str(spd))
        p.spin_for(3.5, publish=(2.0, 0.0))                 # no limit message for > 3 s
        spd = report()["speed"]
        check("silent gateway: back to the 0.10 m/s default", 0.05 < spd[0] <= 0.10 + 1e-6, str(spd))
        p.spin_for(0.8)

        # Rear ToF: reversing is capped so the car can stop in front of what the sensor sees.
        p.limit(0.5)
        p.spin_for(0.8, publish=(-0.3, 0.0))
        spd = report()["speed"]
        check("ToF published on range/tof_rear", p.tof_rear is not None and abs(p.tof_rear - 3.0) < 1e-6, str(p.tof_rear))
        check("ToF 3 m free: reversing at 0.3 m/s allowed", abs(spd[0] + 0.3) < 1e-6, str(spd))
        world(tof=[0, 280, 0, 0])
        p.limit(0.5)
        p.spin_for(1.0, publish=(-0.3, 0.0))
        spd = report()["speed"]
        check("ToF 0.28 m: reversing capped so it can stop", -0.15 < spd[0] <= 0.0 and "rear" in p.tof_limit,
              f"{spd} {p.tof_limit}")
        p.spin_for(0.6, publish=(0.3, 0.0))
        spd = report()["speed"]
        check("ToF 0.28 m behind: driving forward is not limited", abs(spd[0] - 0.3) < 1e-6, str(spd))
        world(tof=[0, 0, 0, 0])
        p.limit(0.5)
        p.spin_for(1.0, publish=(-0.3, 0.0))
        spd = report()["speed"]
        check("ToF with no valid reading blocks reversing", abs(spd[0]) < 1e-6 and "无有效读数" in p.tof_limit,
              f"{spd} {p.tof_limit}")
        world(tof=[0, 3000, 0, 0])
        p.spin_for(0.8)

        ok, msg = p.call("stop")
        check("stop -> LOCKED", ok and p.wait_state("LOCKED"), f"{ok} {msg} {p.state}")
        before = report()["calls"]
        p.spin_for(0.6, publish=(0.08, 0.2))
        spd = report()["speed"]
        check("locked: motion commands are dropped", abs(spd[0]) < 1e-6 and abs(spd[2]) < 1e-6, str(spd))
        check("locked: node keeps sending zero frames", report()["calls"] > before)

        # EP link loss locks from any state; after it comes back, nothing starts without a fresh clear.
        p.call("clear"); p.call("arm")
        p.wait_state("ARMED")
        world(tof=[0, 3000, 0, 0], disconnect=True)
        check("link loss while ARMED -> LOCKED", p.wait_state("LOCKED", 3.0), str(p.state))
        world(tof=[0, 3000, 0, 0])
        time.sleep(4.0)                                   # EP link retries every 2 s
        p.spin_for(1.0)
        ok, msg = p.call("press_start")
        check("after reconnect: start refused until cleared again", ok is False and p.state == "LOCKED", msg)
        check("after reconnect: clear works", p.call("clear")[0] and p.wait_state("IDLE"), str(p.state))
    finally:
        node.terminate()
        try:
            node.wait(timeout=5)
        except subprocess.TimeoutExpired:
            node.kill()
        p.destroy_node()
        rclpy.try_shutdown()

    print(f"\n{len(fails)} failure(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
