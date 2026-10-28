"""Gazebo simulation of the validation chassis with the full Nav2 stack.

ros2 launch yachiyo_bringup sim.launch.py [gui:=false] [nav:=true] [world:=<sdf>] [x:=1.5 y:=4.0 yaw:=0.0]
The simulated robot exposes the real robot's interfaces (odom, imu/data, range/*, cmd_vel), so everything above
the layer above the base is the same code in simulation and on the robot.
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.conditions import IfCondition, UnlessCondition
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
    port = LaunchConfiguration("operator_port")
    render_engine = LaunchConfiguration("render_engine")
    # Headless servers still initialise rendering for camera/lidar sensors. OGRE2 picks an EGL device and crashes
    # when LIBGL_ALWAYS_SOFTWARE is forced; allow choosing ogre/ogre2 and pass --headless-rendering instead.
    gz_args = PythonExpression([
        "'-r -v 2 ' + ('' if '", gui, "' == 'true' else '-s --headless-rendering --render-engine-server ",
        render_engine, " ') + '", world, "'"])

    return LaunchDescription([
        DeclareLaunchArgument("world", default_value=os.path.join(bringup, "worlds", "test_hall.sdf")),
        DeclareLaunchArgument("gui", default_value="false"),
        DeclareLaunchArgument("nav", default_value="true"),
        DeclareLaunchArgument("lidar", default_value="true"),
        DeclareLaunchArgument("slam", default_value="false"),
        DeclareLaunchArgument("render_engine", default_value="ogre2"),
        DeclareLaunchArgument("x", default_value="1.5"),
        DeclareLaunchArgument("y", default_value="4.0"),
        DeclareLaunchArgument("yaw", default_value="0.0"),
        # operator:=true adds the operator gateway (phone page on http://127.0.0.1:8766/) and lets cmd_vel_unstamp
        # play the base controller (clear / arm / start button / stop). Without it, twist_mux needs another operator_lock
        # heartbeat (tools/sim_acceptance.py sends one).
        DeclareLaunchArgument("operator", default_value="false"),
        DeclareLaunchArgument("operator_data", default_value="~/.local/share/yachiyo_operator-sim"),
        # Windows sometimes reserves a port range covering 8766 (netsh ... show excludedportrange); WSL then
        # cannot forward it and the page is unreachable from the PC. Pick a free port, e.g. operator_port:=18766.
        DeclareLaunchArgument("operator_port", default_value="8766"),
        IncludeLaunchDescription(PythonLaunchDescriptionSource(gz_launch), launch_arguments={"gz_args": gz_args}.items()),
        Node(package="robot_state_publisher", executable="robot_state_publisher", output="screen",
             parameters=[{"robot_description": robot_description}, sim_time]),
        Node(package="ros_gz_sim", executable="create", output="screen",
             arguments=["-topic", "robot_description", "-name", "yachiyo", "-x", LaunchConfiguration("x"),
                        "-y", LaunchConfiguration("y"), "-z", "0.08", "-Y", LaunchConfiguration("yaw")]),
        Node(package="ros_gz_bridge", executable="parameter_bridge", output="screen",
             parameters=[{"config_file": os.path.join(bringup, "config", "gz_bridge.yaml")}, sim_time]),
        Node(package="yachiyo_base", executable="sonar_ranges", output="screen", parameters=[sim_time]),
        Node(package="yachiyo_base", executable="cmd_vel_unstamp", output="screen",
             parameters=[sim_time, {"emulate_mcu": ParameterValue(LaunchConfiguration("operator"), value_type=bool)}]),
        Node(package="yachiyo_operator", executable="operator_gateway", output="screen",
             parameters=[sim_time, {"simulation": True, "data_dir": LaunchConfiguration("operator_data"),
                                    "port": ParameterValue(port, value_type=int),
                                    "allowed_hosts": PythonExpression(["'127.0.0.1:", port, ",localhost:", port, "'"])}],
             condition=IfCondition(LaunchConfiguration("operator"))),
        Node(package="robot_localization", executable="ekf_node", name="ekf_filter_node", output="screen",
             parameters=[os.path.join(bringup, "config", "ekf.yaml"), sim_time]),
        # Without SLAM the map frame is the odometry frame; with slam:=true slam_toolbox publishes map -> odom.
        Node(package="tf2_ros", executable="static_transform_publisher", name="map_to_odom",
             arguments=["--frame-id", "map", "--child-frame-id", "odom"], parameters=[sim_time],
             condition=UnlessCondition(LaunchConfiguration("slam"))),
        Node(package="slam_toolbox", executable="async_slam_toolbox_node", name="slam_toolbox", output="screen",
             parameters=[os.path.join(bringup, "config", "slam.yaml"), sim_time],
             condition=IfCondition(LaunchConfiguration("slam"))),
        # slam_toolbox is a lifecycle node in Jazzy: configure and activate it automatically.
        Node(package="nav2_lifecycle_manager", executable="lifecycle_manager", name="lifecycle_manager_slam", output="screen",
             parameters=[sim_time, {"autostart": True}, {"node_names": ["slam_toolbox"]}],
             condition=IfCondition(LaunchConfiguration("slam"))),
        Node(package="twist_mux", executable="twist_mux", output="screen",
             parameters=[os.path.join(bringup, "config", "twist_mux.yaml"), sim_time],
             remappings=[("cmd_vel_out", "cmd_vel_muxed")]),
        # Manual mode without Nav2 still runs the obstacle gate, matching the real car.
        Node(package="nav2_collision_monitor", executable="collision_monitor", name="collision_monitor",
             output="screen", parameters=[os.path.join(bringup, "config", "nav2_params.yaml"), sim_time],
             condition=UnlessCondition(LaunchConfiguration("nav"))),
        Node(package="nav2_lifecycle_manager", executable="lifecycle_manager", name="lifecycle_manager_manual_safety",
             output="screen", parameters=[sim_time, {"autostart": True}, {"node_names": ["collision_monitor"]}],
             condition=UnlessCondition(LaunchConfiguration("nav"))),
        IncludeLaunchDescription(PythonLaunchDescriptionSource(os.path.join(bringup, "launch", "nav.launch.py")),
                                 launch_arguments={"use_sim_time": "true"}.items(),
                                 condition=IfCondition(LaunchConfiguration("nav"))),
    ])
