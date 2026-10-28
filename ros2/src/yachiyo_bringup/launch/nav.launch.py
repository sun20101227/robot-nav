"""Nav2 servers for 移动版八千代, with the velocity chain wired for twist_mux and the collision monitor:
controller -> cmd_vel_nav -> velocity_smoother -> cmd_vel_nav_smoothed -> (twist_mux) -> cmd_vel_muxed
-> collision_monitor -> cmd_vel. Behaviours (spin/backup) also go through the smoother.
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration, PythonExpression
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    share = get_package_share_directory("yachiyo_bringup")
    params = LaunchConfiguration("params_file")
    use_sim_time = LaunchConfiguration("use_sim_time")
    common = [params, {"use_sim_time": use_sim_time}]
    tf = [("/tf", "tf"), ("/tf_static", "tf_static")]
    servers = [
        ("nav2_controller", "controller_server", tf + [("cmd_vel", "cmd_vel_nav")]),
        ("nav2_planner", "planner_server", tf),
        ("nav2_behaviors", "behavior_server", tf + [("cmd_vel", "cmd_vel_nav")]),
        ("nav2_bt_navigator", "bt_navigator", tf),
        ("nav2_velocity_smoother", "velocity_smoother",
         tf + [("cmd_vel", "cmd_vel_nav"), ("cmd_vel_smoothed", "cmd_vel_nav_smoothed")]),
        ("nav2_collision_monitor", "collision_monitor", tf),
    ]
    # Recovery actions sized for this chassis (see behavior_trees/navigate_to_pose.xml); the stock tree
    # backs up 0.30 m at 0.15 m/s, which is 2x this car's top speed.
    bt_params = {"default_nav_to_pose_bt_xml": os.path.join(share, "behavior_trees", "navigate_to_pose.xml")}
    def extra_for(exe):
        if exe == "bt_navigator":
            return [bt_params]
        return []

    nodes = [Node(package=pkg, executable=exe, name=exe, output="screen",
                  parameters=common + extra_for(exe), remappings=remap)
             for pkg, exe, remap in servers]
    nodes.append(Node(package="nav2_lifecycle_manager", executable="lifecycle_manager", name="lifecycle_manager_navigation",
                      output="screen", parameters=[{"use_sim_time": use_sim_time}, {"autostart": True},
                                                   {"node_names": [exe for _, exe, _ in servers]}]))
    return LaunchDescription([
        DeclareLaunchArgument("params_file", default_value=os.path.join(share, "config", "nav2_params.yaml")),
        DeclareLaunchArgument("use_sim_time", default_value="false"),
        DeclareLaunchArgument("safety_lidar", default_value="true"),
        *nodes,
    ])
