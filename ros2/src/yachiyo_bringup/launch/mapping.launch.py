"""Mapping mode on the real car: robot.launch.py with slam_toolbox publishing map -> odom.

ros2 launch yachiyo_bringup mapping.launch.py [conn_type:=rndis]
Drive the car around (phone teleop), then save a map that map_server/AMCL can load:

  docker exec yachiyo-robot bash -lc 'source /ws/install/setup.bash; \\
    ros2 run nav2_map_server map_saver_cli -f /home/robot/maps/site'

slam_toolbox's own serialize_map only writes a .posegraph, which map_server cannot read.
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration


def generate_launch_description():
    bringup = get_package_share_directory("yachiyo_bringup")
    return LaunchDescription([
        DeclareLaunchArgument("conn_type", default_value="rndis"),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(os.path.join(bringup, "launch", "robot.launch.py")),
            # nav:=false keeps Nav2 out of the way while mapping; the manual collision monitor still runs.
            launch_arguments={"map_mode": "mapping", "nav": "false",
                              "conn_type": LaunchConfiguration("conn_type")}.items()),
    ])
