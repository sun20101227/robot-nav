"""The real validation chassis on the Pi: RoboMaster EP base + LD19 + EKF + twist_mux + collision monitor + Nav2.

ros2 launch yachiyo_bringup robot.launch.py [conn_type:=rndis] [nav:=true] [map_mode:=none|mapping|localization]
The base node owns the LOCKED/IDLE/ARMED/RUNNING interlock; nothing moves until a person clears, arms and
presses the button on the car.

map_mode picks the single publisher of map -> odom:
  none          static identity + rolling costmaps (no map; simulation and first bring-up)
  mapping       slam_toolbox; save with map_saver_cli afterwards
  localization  map_server + AMCL; pass map:=/home/robot/maps/<name>.yaml
"""
import os
import tempfile

import yaml

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, LogInfo, OpaqueFunction
from launch.conditions import IfCondition, UnlessCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import Command, LaunchConfiguration, PythonExpression
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from nav2_common.launch import RewrittenYaml


def generate_launch_description():
    bringup = get_package_share_directory("yachiyo_bringup")
    description = get_package_share_directory("yachiyo_description")
    robot_description = ParameterValue(
        Command(["xacro ", os.path.join(description, "urdf", "yachiyo.urdf.xacro"), " sim:=false lidar:=true"]), value_type=str)

    def twist_mux(context):
        # One velocity chain for both modes: the mux always feeds the collision monitor (see below).
        return [Node(package="twist_mux", executable="twist_mux", output="screen",
                     parameters=[os.path.join(bringup, "config", "twist_mux.yaml")],
                     remappings=[("cmd_vel_out", "cmd_vel_muxed")])]

    def _params_source(context):
        conf = context.launch_configurations
        mode = conf.get("map_mode", "none").strip().lower()
        lidar = conf.get("safety_lidar", "true").strip().lower() in ("1", "true", "yes", "on")
        rewrites = {}
        if mode == "localization":
            # With a map the global costmap is static and gains a static layer; the rolling window would hide it.
            rewrites.update({
                "global_costmap.global_costmap.ros__parameters.rolling_window": "False",
                "global_costmap.global_costmap.ros__parameters.plugins":
                    "[static_layer, obstacle_layer, inflation_layer]",
                "global_costmap.global_costmap.ros__parameters.static_layer.plugin":
                    "nav2_costmap_2d::StaticLayer",
            })
        if not lidar:
            # No lidar: the stop zone has no observation source and would hold a permanent stop.
            rewrites["collision_monitor.ros__parameters.scan.enabled"] = "False"
        source = os.path.join(bringup, "config", "nav2_params.yaml")
        if not rewrites:
            return source
        # Rewrite on disk: passing a RewrittenYaml through IncludeLaunchDescription does not reach the nodes.
        with open(source, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        for key, value in rewrites.items():
            node, _, rest = key.partition(".ros__parameters.")
            if not rest:
                continue
            target = data.setdefault(node, {}).setdefault("ros__parameters", {})
            parts = rest.split(".")
            for part in parts[:-1]:
                target = target.setdefault(part, {})
            target[parts[-1]] = yaml.safe_load(value) if isinstance(value, str) else value
        fd, path = tempfile.mkstemp(prefix="yachiyo_nav2_", suffix=".yaml")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, allow_unicode=True)
        return path

    def nav_stack(context):
        conf = context.launch_configurations
        if conf.get("nav", "true").strip().lower() not in ("1", "true", "yes", "on"):
            return []
        if conf.get("safety_lidar", "true").strip().lower() not in ("1", "true", "yes", "on"):
            # Navigation with no observation source at all: costmap, RPP collision detection and the
            # collision monitor would all be blind. Bench driving without a lidar must use nav:=false.
            raise RuntimeError("nav:=true 需要 safety_lidar:=true；没有雷达时请用 nav:=false 遥控")
        mode = conf.get("map_mode", "none").strip().lower()
        if mode == "localization" and not conf.get("map", "").strip():
            raise RuntimeError("map_mode:=localization 需要 map:=/home/robot/maps/<name>.yaml")
        return [IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(bringup, "launch", "nav.launch.py")),
            launch_arguments={"params_file": _params_source(context),
                              "safety_lidar": conf.get("safety_lidar", "true")}.items())]

    def manual_safety(context):
        conf = context.launch_configurations
        if conf.get("nav", "true").strip().lower() in ("1", "true", "yes", "on"):
            return []
        lidar = conf.get("safety_lidar", "true").strip().lower() in ("1", "true", "yes", "on")
        nodes = [
            Node(package="nav2_collision_monitor", executable="collision_monitor", name="collision_monitor",
                 output="screen", parameters=[_params_source(context)]),
            Node(package="nav2_lifecycle_manager", executable="lifecycle_manager",
                 name="lifecycle_manager_manual_safety", output="screen",
                 parameters=[{"autostart": True}, {"node_names": ["collision_monitor"]}]),
        ]
        if not lidar:
            nodes.insert(0, LogInfo(
                msg="safety_lidar:=false：无雷达，碰撞监控没有观测源；只允许有人看护的台架遥控，禁止导航"))
        return nodes

    return LaunchDescription([
        DeclareLaunchArgument("lidar_port", default_value="/dev/ld19"),
        DeclareLaunchArgument("nav", default_value="true"),
        # RoboMaster EP link: rndis = USB (192.168.42.x), ap = EP Wi-Fi (192.168.2.x), sta = router network.
        DeclareLaunchArgument("conn_type", default_value="rndis"),
        DeclareLaunchArgument("sn", default_value=""),
        # Optional fixed robot address for sta mode; skips the UDP discovery broadcast.
        DeclareLaunchArgument("robot_ip", default_value=""),
        # One cap for every layer (base node, gateway teleop, Nav2 smoother); tests/test_limits.py keeps them equal
        # and checks max_yaw * envelope_radius <= max_speed so a pure rotation is never silently scaled.
        DeclareLaunchArgument("max_speed", default_value="0.10"),
        DeclareLaunchArgument("max_yaw", default_value="0.28"),
        DeclareLaunchArgument("envelope_radius", default_value="0.35"),
        # Host:port values phones may use to open the page. "auto" = the Pi's own name, name.local and current IPv4
        # addresses (DHCP changes are picked up); add e.g. a router DNS name as "auto,yachiyo.lan:8766".
        DeclareLaunchArgument("operator_hosts", default_value="auto"),
        # The operator page is plain HTTP. 0.0.0.0 is needed for phones on the same network; use 127.0.0.1
        # behind an SSH tunnel for bench work. The gateway logs a warning when it is not loopback.
        DeclareLaunchArgument("bind", default_value="0.0.0.0"),
        # map -> odom has exactly one publisher; see the module docstring.
        DeclareLaunchArgument("safety_lidar", default_value="true"),
        DeclareLaunchArgument("map_mode", default_value="none"),
        DeclareLaunchArgument("map", default_value=""),
        Node(package="robot_state_publisher", executable="robot_state_publisher", output="screen",
             parameters=[{"robot_description": robot_description}]),
        # The EP base: link, LOCKED/IDLE/ARMED/RUNNING interlock, /odom, /imu/data and ToF.
        Node(package="yachiyo_base", executable="robomaster_base", name="base", output="screen",
             parameters=[{"conn_type": LaunchConfiguration("conn_type"),
                          "sn": LaunchConfiguration("sn"),
                          "robot_ip": LaunchConfiguration("robot_ip"),
                          "tof_names": "RF,RB,LF,LB",
                          "envelope_radius_m": ParameterValue(LaunchConfiguration("envelope_radius"), value_type=float),
                          "max_speed_mps": ParameterValue(LaunchConfiguration("max_speed"), value_type=float),
                          "max_yaw_radps": ParameterValue(LaunchConfiguration("max_yaw"), value_type=float)}]),
        # LD19 on its USB-UART adapter (udev alias /dev/ld19); confirm `clockwise` on the delivered unit.
        Node(package="yachiyo_base", executable="ld19", output="screen",
             parameters=[{"port": LaunchConfiguration("lidar_port"), "frame_id": "laser", "clockwise": True}]),
        Node(package="robot_localization", executable="ekf_node", name="ekf_filter_node", output="screen",
             parameters=[os.path.join(bringup, "config", "ekf.yaml")]),
        Node(package="tf2_ros", executable="static_transform_publisher", name="map_to_odom",
             arguments=["--frame-id", "map", "--child-frame-id", "odom"],
             condition=IfCondition(PythonExpression(["'", LaunchConfiguration("map_mode"), "' == 'none'"]))),
        # mapping: slam_toolbox owns map -> odom; save with map_saver_cli afterwards (serialize_map is not a map).
        Node(package="slam_toolbox", executable="async_slam_toolbox_node", name="slam_toolbox", output="screen",
             parameters=[os.path.join(bringup, "config", "slam.yaml")],
             condition=IfCondition(PythonExpression(["'", LaunchConfiguration("map_mode"), "' == 'mapping'"]))),
        Node(package="nav2_lifecycle_manager", executable="lifecycle_manager", name="lifecycle_manager_slam",
             output="screen", parameters=[{"autostart": True}, {"node_names": ["slam_toolbox"]}],
             condition=IfCondition(PythonExpression(["'", LaunchConfiguration("map_mode"), "' == 'mapping'"]))),
        # localization: map_server + AMCL own map -> odom; the initial pose comes from /initialpose (gateway page).
        Node(package="nav2_map_server", executable="map_server", name="map_server", output="screen",
             parameters=[os.path.join(bringup, "config", "nav2_params.yaml"),
                         {"yaml_filename": ParameterValue(LaunchConfiguration("map"), value_type=str)}],
             condition=IfCondition(PythonExpression(["'", LaunchConfiguration("map_mode"), "' == 'localization'"]))),
        Node(package="nav2_amcl", executable="amcl", name="amcl", output="screen",
             parameters=[os.path.join(bringup, "config", "nav2_params.yaml")],
             condition=IfCondition(PythonExpression(["'", LaunchConfiguration("map_mode"), "' == 'localization'"]))),
        Node(package="nav2_lifecycle_manager", executable="lifecycle_manager", name="lifecycle_manager_localization",
             output="screen", parameters=[{"autostart": True}, {"node_names": ["map_server", "amcl"]}],
             condition=IfCondition(PythonExpression(["'", LaunchConfiguration("map_mode"), "' == 'localization'"]))),
        OpaqueFunction(function=twist_mux),
        # Manual driving still gets the obstacle gate: nav.launch.py owns collision_monitor only when nav:=true.
        # safety_lidar:=false disables the scan source so the car can be driven without an LD19 fitted.
        OpaqueFunction(function=manual_safety),
        OpaqueFunction(function=nav_stack),
        # Phone / on-board screen / assistant entry point; also the operator_lock heartbeat twist_mux requires.
        Node(package="yachiyo_operator", executable="operator_gateway", output="screen",
             parameters=[{"simulation": False, "bind": LaunchConfiguration("bind"),
                          "allowed_hosts": LaunchConfiguration("operator_hosts"),
                          "max_teleop_mps": ParameterValue(LaunchConfiguration("max_speed"), value_type=float),
                          "max_teleop_radps": ParameterValue(LaunchConfiguration("max_yaw"), value_type=float)}]),
    ])
