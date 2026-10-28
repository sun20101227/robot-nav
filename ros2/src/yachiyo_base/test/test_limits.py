"""Cross-layer limits and the recovery tree.

The speed cap is duplicated across layers; a stale copy is how a 0.10 m/s chassis quietly gets faster.
More importantly, per-axis caps are not the real constraint: the chassis limit is |vx| + |vy| + |wz|*R <= V,
so a pure rotation must already fit inside the envelope or the base node silently scales every turn.
"""
import ast
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[4]
LAUNCH = ROOT / "ros2" / "src" / "yachiyo_bringup" / "launch" / "robot.launch.py"
PARAMS = ROOT / "ros2" / "src" / "yachiyo_bringup" / "config" / "nav2_params.yaml"
NAV_LAUNCH = ROOT / "ros2" / "src" / "yachiyo_bringup" / "launch" / "nav.launch.py"
BT = ROOT / "ros2" / "src" / "yachiyo_bringup" / "behavior_trees" / "navigate_to_pose.xml"


def _launch_default(name):
    text = LAUNCH.read_text(encoding="utf-8")
    return float(re.search(rf'"{name}", default_value="([\d.]+)"', text).group(1))


def _params():
    return yaml.safe_load(PARAMS.read_text(encoding="utf-8"))


def test_speed_cap_agrees_across_layers():
    mps, radps = _launch_default("max_speed"), _launch_default("max_yaw")

    smoother = _params()["velocity_smoother"]["ros__parameters"]
    assert smoother["max_velocity"] == [mps, 0.0, radps]
    assert smoother["min_velocity"] == [-mps, 0.0, -radps]

    core = (ROOT / "ros2" / "src" / "yachiyo_operator" / "yachiyo_operator" / "core.py").read_text(encoding="utf-8")
    assert float(re.search(r"MAX_TELEOP_MPS = ([\d.]+)", core).group(1)) == mps
    assert float(re.search(r"MAX_TELEOP_RADPS = ([\d.]+)", core).group(1)) == radps


def test_pure_rotation_fits_the_envelope():
    """|w|*R must be <= V, otherwise every rotate-in-place is silently scaled by the base node."""
    mps, radps, radius = _launch_default("max_speed"), _launch_default("max_yaw"), _launch_default("envelope_radius")
    assert radps * radius <= mps + 1e-9, f"{radps} * {radius} > {mps}"


def test_recovery_actions_are_sized_for_this_chassis():
    """The stock Jazzy tree backs up 0.30 m at 0.15 m/s - faster than this car can drive."""
    root = ET.parse(BT).getroot()
    spin = root.find(".//Spin")
    backup = root.find(".//BackUp")
    assert spin is not None and backup is not None, "recovery tree must keep Spin and BackUp"
    assert float(spin.get("spin_dist")) <= 0.79
    assert float(backup.get("backup_speed")) <= _launch_default("max_speed")
    assert float(backup.get("backup_dist")) <= 0.20

    # The collision check only looks simulate_ahead_time ahead; it must cover the whole action.
    beh = _params()["behavior_server"]["ros__parameters"]
    ahead = float(beh["simulate_ahead_time"])
    assert float(backup.get("backup_dist")) / float(backup.get("backup_speed")) <= ahead
    assert float(spin.get("spin_dist")) / float(beh["max_rotational_vel"]) <= ahead


def test_nav_launch_uses_the_custom_tree():
    text = NAV_LAUNCH.read_text(encoding="utf-8")
    assert "default_nav_to_pose_bt_xml" in text
    assert BT.is_file()


def test_collision_stop_zone_matches_the_footprint():
    """Lateral stop distance was 0.78 m, which stopped the car in any corridor narrower than ~1.8 m."""
    cm = _params()["collision_monitor"]["ros__parameters"]
    expected = [[0.66, 0.62], [0.66, -0.62], [-0.66, -0.62], [-0.66, 0.62]]
    points = ast.literal_eval(cm["StopZone"]["points"])
    assert points == expected
    slow = ast.literal_eval(cm["SlowZone"]["points"])
    assert max(abs(p[1]) for p in slow) > max(abs(p[1]) for p in points)


def test_stop_zone_derives_from_the_footprint():
    """0.50 m net clearance must be measured from the body, not from an arbitrary number."""
    p = _params()
    footprint = ast.literal_eval(p["local_costmap"]["local_costmap"]["ros__parameters"]["footprint"])
    half_length = max(abs(x) for x, _ in footprint)
    half_width = max(abs(y) for _, y in footprint)
    points = ast.literal_eval(p["collision_monitor"]["ros__parameters"]["StopZone"]["points"])
    assert max(abs(x) for x, _ in points) == pytest.approx(half_length + 0.50, abs=0.02)
    assert max(abs(y) for _, y in points) == pytest.approx(half_width + 0.50, abs=0.02)


def test_navigation_refuses_to_start_without_obstacle_sensing():
    """nav:=true with safety_lidar:=false would leave costmap, RPP and collision_monitor blind."""
    text = LAUNCH.read_text(encoding="utf-8")
    assert "nav:=true 需要 safety_lidar:=true" in text
    assert "nav:=false" in text
