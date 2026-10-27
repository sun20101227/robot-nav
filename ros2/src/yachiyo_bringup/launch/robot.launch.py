"""The real validation chassis on the Pi: ESP32 bridge + EKF + twist_mux + Nav2.

ros2 launch yachiyo_bringup robot.launch.py [port:=/dev/esp32] [nav:=true]
Motors stay disabled in the firmware build until the bench tests pass; this launch only talks to the ESP32.
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import Command, LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    bringup = get_package_share_directory("yachiyo_bringup")
    description = get_package_share_directory("yachiyo_description")
    robot_description = ParameterValue(
        Command(["xacro ", os.path.join(description, "urdf", "yachiyo.urdf.xacro"), " sim:=false lidar:=true"]), value_type=str)

    def twist_mux(context):
        # Full stack: mux -> collision monitor -> bridge. Manual-only (nav:=false): no collision monitor, so the mux
        # must feed the bridge directly or the joystick would have no path to the wheels.
        nav = context.launch_configurations.get("nav", "true").strip().lower() in ("1", "true", "yes", "on")
        out = "cmd_vel_muxed" if nav else "cmd_vel"
        return [Node(package="twist_mux", executable="twist_mux", output="screen",
                     parameters=[os.path.join(bringup, "config", "twist_mux.yaml")],
                     remappings=[("cmd_vel_out", out)])]

    return LaunchDescription([
        # udev alias created at deployment (N6); the ESP32-S3's native USB shows up as /dev/ttyACM*.
        DeclareLaunchArgument("port", default_value="/dev/esp32"),
        DeclareLaunchArgument("lidar_port", default_value="/dev/ld19"),
        DeclareLaunchArgument("nav", default_value="true"),
        # Host:port values phones may use to open the page. "auto" = the Pi's own name, name.local and current IPv4
        # addresses (DHCP changes are picked up); add e.g. a router DNS name as "auto,yachiyo.lan:8766".
        DeclareLaunchArgument("operator_hosts", default_value="auto"),
        Node(package="robot_state_publisher", executable="robot_state_publisher", output="screen",
             parameters=[{"robot_description": robot_description}]),
        Node(package="yachiyo_base", executable="esp32_bridge", output="screen",
             parameters=[{"port": LaunchConfiguration("port"), "envelope_radius_m": 0.35, "track_m": 0.45}]),
        # LD19 on its USB-UART adapter (udev alias /dev/ld19); confirm `clockwise` on the delivered unit.
        Node(package="yachiyo_base", executable="ld19", output="screen",
             parameters=[{"port": LaunchConfiguration("lidar_port"), "frame_id": "laser", "clockwise": True}]),
        Node(package="robot_localization", executable="ekf_node", name="ekf_filter_node", output="screen",
             parameters=[os.path.join(bringup, "config", "ekf.yaml")]),
        Node(package="tf2_ros", executable="static_transform_publisher", name="map_to_odom",
             arguments=["--frame-id", "map", "--child-frame-id", "odom"]),
        OpaqueFunction(function=twist_mux),
        IncludeLaunchDescription(PythonLaunchDescriptionSource(os.path.join(bringup, "launch", "nav.launch.py")),
                                 condition=IfCondition(LaunchConfiguration("nav"))),
        # Phone / on-board screen / assistant entry point; also the operator_lock heartbeat twist_mux requires.
        Node(package="yachiyo_operator", executable="operator_gateway", output="screen",
             parameters=[{"simulation": False, "bind": "0.0.0.0", "allowed_hosts": LaunchConfiguration("operator_hosts")}]),
    ])
