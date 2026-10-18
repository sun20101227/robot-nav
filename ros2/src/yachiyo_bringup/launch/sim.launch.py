"""Gazebo simulation of the validation chassis with the full Nav2 stack.

ros2 launch yachiyo_bringup sim.launch.py [gui:=false] [nav:=true] [world:=<sdf>] [x:=1.5 y:=4.0 yaw:=0.0]
The simulated robot exposes the real robot's interfaces (odom, imu/data, range/*, cmd_vel), so everything above
the ESP32 bridge is the same code in simulation and on the robot.
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import Command, LaunchConfiguration, PythonExpression
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    bringup = get_package_share_directory("yachiyo_bringup")
    description = get_package_share_directory("yachiyo_description")
    gz_launch = os.path.join(get_package_share_directory("ros_gz_sim"), "launch", "gz_sim.launch.py")
    sim_time = {"use_sim_time": True}
    world = LaunchConfiguration("world")
    gui = LaunchConfiguration("gui")
    robot_description = ParameterValue(
        Command(["xacro ", os.path.join(description, "urdf", "yachiyo.urdf.xacro"), " sim:=true lidar:=", LaunchConfiguration("lidar")]),
        value_type=str)
    gz_args = PythonExpression(["'-r -v 2 ' + ('' if '", gui, "' == 'true' else '-s ') + '", world, "'"])

    return LaunchDescription([
        DeclareLaunchArgument("world", default_value=os.path.join(bringup, "worlds", "test_hall.sdf")),
        DeclareLaunchArgument("gui", default_value="false"),
        DeclareLaunchArgument("nav", default_value="true"),
        DeclareLaunchArgument("lidar", default_value="false"),
        DeclareLaunchArgument("x", default_value="1.5"),
        DeclareLaunchArgument("y", default_value="4.0"),
        DeclareLaunchArgument("yaw", default_value="0.0"),
        IncludeLaunchDescription(PythonLaunchDescriptionSource(gz_launch), launch_arguments={"gz_args": gz_args}.items()),
        Node(package="robot_state_publisher", executable="robot_state_publisher", output="screen",
             parameters=[{"robot_description": robot_description}, sim_time]),
        Node(package="ros_gz_sim", executable="create", output="screen",
             arguments=["-topic", "robot_description", "-name", "yachiyo", "-x", LaunchConfiguration("x"),
                        "-y", LaunchConfiguration("y"), "-z", "0.08", "-Y", LaunchConfiguration("yaw")]),
        Node(package="ros_gz_bridge", executable="parameter_bridge", output="screen",
             parameters=[{"config_file": os.path.join(bringup, "config", "gz_bridge.yaml")}, sim_time]),
        Node(package="yachiyo_base", executable="sonar_ranges", output="screen", parameters=[sim_time]),
        Node(package="yachiyo_base", executable="cmd_vel_unstamp", output="screen", parameters=[sim_time]),
        Node(package="robot_localization", executable="ekf_node", name="ekf_filter_node", output="screen",
             parameters=[os.path.join(bringup, "config", "ekf.yaml"), sim_time]),
        # No lidar, no map: the map frame is the odometry frame.
        Node(package="tf2_ros", executable="static_transform_publisher", name="map_to_odom",
             arguments=["--frame-id", "map", "--child-frame-id", "odom"], parameters=[sim_time]),
        Node(package="twist_mux", executable="twist_mux", output="screen",
             parameters=[os.path.join(bringup, "config", "twist_mux.yaml"), sim_time],
             remappings=[("cmd_vel_out", "cmd_vel_muxed")]),
        IncludeLaunchDescription(PythonLaunchDescriptionSource(os.path.join(bringup, "launch", "nav.launch.py")),
                                 launch_arguments={"use_sim_time": "true"}.items(),
                                 condition=IfCondition(LaunchConfiguration("nav"))),
    ])
