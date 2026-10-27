# ROS 2 Jazzy runtime for the real chassis on Debian (Orange Pi 5 Plus, arm64).
#
# Debian 12/13 does not ship ROS 2 Jazzy packages; the official ros:jazzy arm64 image is Ubuntu 24.04,
# which is exactly the platform the stack was written and tested against. Build from the repository root:
#
#   docker build -f ros2/deploy/debian/Dockerfile -t yachiyo-robot:jazzy .
#
# No Gazebo/RViz/slam_toolbox: this image is for the car (robot.launch.py), not sim.launch.py. Installing the
# nav2_bringup/navigation2 metapackages or slam_toolbox drags in Gazebo, RViz, Qt and ffmpeg (2-3 GB); the car
# only needs the individual Nav2 servers listed below. Simulation stays on the PC/WSL side.
FROM ros:jazzy-ros-base

ENV DEBIAN_FRONTEND=noninteractive

# Versions move with the official Jazzy base image; pinning would break `docker build` on the next sync.
# hadolint ignore=DL3008
RUN apt-get update && apt-get install -y --no-install-recommends \
      ros-jazzy-nav2-bt-navigator \
      ros-jazzy-nav2-controller \
      ros-jazzy-nav2-planner \
      ros-jazzy-nav2-behaviors \
      ros-jazzy-nav2-velocity-smoother \
      ros-jazzy-nav2-collision-monitor \
      ros-jazzy-nav2-lifecycle-manager \
      ros-jazzy-nav2-regulated-pure-pursuit-controller \
      ros-jazzy-nav2-navfn-planner \
      ros-jazzy-nav2-costmap-2d \
      ros-jazzy-nav2-map-server \
      ros-jazzy-nav2-msgs \
      ros-jazzy-robot-localization \
      ros-jazzy-twist-mux \
      ros-jazzy-robot-state-publisher \
      ros-jazzy-xacro \
      ros-jazzy-tf2-tools \
      ros-jazzy-teleop-twist-keyboard \
      ros-jazzy-rosbridge-server \
      ros-jazzy-ros2bag \
      ros-jazzy-rosbag2-storage-default-plugins \
      python3-colcon-common-extensions \
      python3-serial \
      python3-numpy \
      python3-netaddr \
      python3-netifaces \
      iproute2 \
      curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /ws
COPY ros2/src ./src
# hadolint ignore=SC1091
RUN . /opt/ros/jazzy/setup.sh \
    && colcon build --cmake-args -DCMAKE_BUILD_TYPE=Release --parallel-workers 2

# DJI RoboMaster SDK: vendored because PyPI has no aarch64/Python 3.12 wheel. media.py is stubbed (no
# libmedia_codec.so); the chassis/sensor APIs are pure Python. Registered on the default sys.path.
COPY ros2/third_party/robomaster-sdk /opt/robomaster-sdk
RUN echo /opt/robomaster-sdk/src > /usr/local/lib/python3.12/dist-packages/robomaster-vendored.pth

COPY ros2/deploy/record_bag.sh /opt/yachiyo/record_bag.sh
COPY ros2/deploy/debian/entrypoint.sh /opt/yachiyo/entrypoint.sh
RUN chmod 0755 /opt/yachiyo/record_bag.sh /opt/yachiyo/entrypoint.sh

ENTRYPOINT ["/opt/yachiyo/entrypoint.sh"]
# The Ubuntu base image carries CMD ["bash"]; "run" makes the default container command start the robot,
# while an explicit command (e.g. /opt/yachiyo/record_bag.sh) is executed as-is.
CMD ["run"]
