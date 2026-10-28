#!/usr/bin/env bash
# ROS 2 Jazzy + Nav2 + Gazebo (Harmonic, via ros_gz) on Ubuntu 24.04.
# Used for the PC simulation distro (WSL2 "robotnav-ros") and, without the Gazebo packages, on the RK3588 board.
# Run as root:  bash setup_jazzy.sh [--no-sim]
# Follows https://docs.ros.org/en/jazzy/Installation/Ubuntu-Install-Debs.html (ros2-apt-source method).
set -euo pipefail
SIM=1
[ "${1:-}" = "--no-sim" ] && SIM=0
export DEBIAN_FRONTEND=noninteractive

. /etc/os-release
if [ "${ID:-}" = "debian" ] && { [ "$VERSION_CODENAME" = "bookworm" ] || [ "$VERSION_CODENAME" = "trixie" ]; }; then
  echo "Debian detected: this script installs native ROS 2 Jazzy, which Debian does not package." >&2
  echo "Use the Docker deployment instead: sudo bash ros2/deploy/install_debian.sh --user robot --start" >&2
  exit 2
fi
if [ "$VERSION_CODENAME" != "noble" ]; then
  echo "Ubuntu 24.04 (noble) required, found $VERSION_CODENAME" >&2; exit 2
fi

apt-get update
apt-get install -y locales software-properties-common curl ca-certificates
locale-gen en_US en_US.UTF-8
update-locale LC_ALL=en_US.UTF-8 LANG=en_US.UTF-8
add-apt-repository -y universe

if ! dpkg -s ros2-apt-source >/dev/null 2>&1; then
  ver=$(curl -fsSL https://api.github.com/repos/ros-infrastructure/ros-apt-source/releases/latest | grep -F '"tag_name"' | awk -F'"' '{print $4}')
  [ -n "$ver" ] || { echo "could not determine ros-apt-source version" >&2; exit 3; }
  curl -fL -o /tmp/ros2-apt-source.deb \
    "https://github.com/ros-infrastructure/ros-apt-source/releases/download/${ver}/ros2-apt-source_${ver}.${VERSION_CODENAME}_all.deb"
  dpkg -i /tmp/ros2-apt-source.deb
fi
apt-get update

PKGS=(ros-jazzy-ros-base ros-dev-tools python3-colcon-common-extensions
      ros-jazzy-navigation2 ros-jazzy-nav2-bringup
      ros-jazzy-ros2-control ros-jazzy-ros2-controllers ros-jazzy-robot-state-publisher ros-jazzy-xacro
      ros-jazzy-robot-localization ros-jazzy-imu-tools ros-jazzy-twist-mux ros-jazzy-teleop-twist-keyboard
      ros-jazzy-rosbridge-server ros-jazzy-tf2-tools ros-jazzy-slam-toolbox python3-serial python3-pytest)
if [ "$SIM" = 1 ]; then
  PKGS+=(ros-jazzy-ros-gz ros-jazzy-gz-ros2-control ros-jazzy-rviz2)
fi
apt-get install -y "${PKGS[@]}"

# A normal default user for day-to-day work (no password, no sudo rights are granted here).
if ! id robot >/dev/null 2>&1; then
  useradd -m -s /bin/bash robot
fi
grep -q '/opt/ros/jazzy/setup.bash' /home/robot/.bashrc || echo 'source /opt/ros/jazzy/setup.bash' >> /home/robot/.bashrc
if [ -d /run/WSL ] || grep -qi microsoft /proc/version; then
  printf '[user]\ndefault=robot\n' > /etc/wsl.conf
fi
echo "ROS 2 Jazzy ready (sim=$SIM)."
