"""Cross-file invariants that unit tests cannot see: launch wiring, BT nodes, footprint vs URDF.

None of this needs ROS. A silent mismatch here (renamed node, footprint drift, typo in a BT tag)
shows up on the car as "Nav2 does nothing" or "the car clips a door frame", not as a test failure.
"""
import ast
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[4]
BRINGUP = ROOT / "ros2" / "src" / "yachiyo_bringup"
PARAMS = BRINGUP / "config" / "nav2_params.yaml"
NAV_LAUNCH = BRINGUP / "launch" / "nav.launch.py"
ROBOT_LAUNCH = BRINGUP / "launch" / "robot.launch.py"
BT = BRINGUP / "behavior_trees" / "navigate_to_pose.xml"
URDF = ROOT / "ros2" / "src" / "yachiyo_description" / "urdf" / "yachiyo.urdf.xacro"
CHECK = ROOT / "ros2" / "deploy" / "debian" / "check_debian.sh"

# Every tag the Jazzy builtin BT library provides and this tree may use. A typo (Backup vs BackUp)
# is otherwise only discovered when the navigator refuses to load the tree on the car.
JAZZY_BT_NODES = {
    "root", "BehaviorTree",
    "Sequence", "Fallback", "PipelineSequence", "ReactiveSequence", "ReactiveFallback",
    "RecoveryNode", "RoundRobin", "RateController", "Inverter",
    "ControllerSelector", "PlannerSelector", "GoalCheckerSelector", "ProgressCheckerSelector",
    "PathHandlerSelector", "SmootherSelector",
    "ComputePathToPose", "ComputePathThroughPoses", "FollowPath", "SmoothPath",
    "ClearEntireCostmap", "GoalUpdated", "IsGoalNearby", "TruncatePathLocal", "ValidatePath",
    "WouldAPlannerRecoveryHelp", "WouldAControllerRecoveryHelp",
    "Spin", "Wait", "BackUp", "DriveOnHeading",
}


def _params():
    return yaml.safe_load(PARAMS.read_text(encoding="utf-8"))


def test_footprint_matches_the_urdf_body():
    """The costmap footprint is the only thing between the planner and the door frame."""
    xacro = URDF.read_text(encoding="utf-8")
    body_l = float(re.search(r'name="body_l" value="([\d.]+)"', xacro).group(1))
    body_w = float(re.search(r'name="body_w" value="([\d.]+)"', xacro).group(1))

    for key in ("local_costmap", "global_costmap"):
        fp = ast.literal_eval(_params()[key][key]["ros__parameters"]["footprint"])
        assert max(abs(x) for x, _ in fp) == body_l / 2
        assert max(abs(y) for _, y in fp) == body_w / 2


def test_every_launched_nav2_server_has_a_parameter_section():
    """A renamed server silently falls back to defaults instead of failing."""
    text = NAV_LAUNCH.read_text(encoding="utf-8")
    servers = re.findall(r'\("nav2_[a-z_]+", "([a-z_]+)"', text)
    assert len(servers) >= 6, servers
    params = _params()
    for name in servers:
        assert name in params, f"{name} is launched but has no section in nav2_params.yaml"


def test_behaviour_tree_only_uses_known_jazzy_nodes():
    tags = set(re.findall(r"<([A-Za-z][A-Za-z0-9_]*)", BT.read_text(encoding="utf-8")))
    unknown = tags - JAZZY_BT_NODES
    assert not unknown, f"unknown BT nodes (typo or newer Nav2?): {sorted(unknown)}"


def test_localization_mode_owns_the_map():
    text = ROBOT_LAUNCH.read_text(encoding="utf-8")
    assert '"global_costmap.global_costmap.ros__parameters.rolling_window": "False"' in text
    assert "[static_layer, obstacle_layer, inflation_layer]" in text
    assert "nav2_costmap_2d::StaticLayer" in text


def test_without_a_lidar_the_scan_source_is_disabled():
    text = ROBOT_LAUNCH.read_text(encoding="utf-8")
    assert "collision_monitor.ros__parameters.scan.enabled" in text
    assert "safety_lidar" in NAV_LAUNCH.read_text(encoding="utf-8")
    assert "nav:=true 需要 safety_lidar:=true" in text


def test_board_self_check_covers_the_new_diagnostics():
    text = CHECK.read_text(encoding="utf-8")
    node = (ROOT / "ros2" / "src" / "yachiyo_base" / "yachiyo_base" / "rm_base_node.py").read_text(encoding="utf-8")
    for key in ("attitude_valid", "position_valid", "envelope_scale"):
        assert key in text, f"check_debian.sh does not look at {key}"
        assert f'KeyValue(key="{key}"' in node, f"{key} is checked on the board but not published"
