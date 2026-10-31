#!/usr/bin/env bash
# Container entrypoint: source ROS and the built workspace, then run the robot launch (no args) or the given command
# (the rosbag service runs /opt/yachiyo/record_bag.sh through the same image).
set -eo pipefail
set +u
# shellcheck disable=SC1091
source /opt/ros/jazzy/setup.bash
# shellcheck disable=SC1091
source /ws/install/setup.bash
set -u

# "run" is the image's default CMD; anything else is an explicit command (the bag container uses this).
if [ "$#" -gt 0 ] && [ "$1" != "run" ]; then
  exec "$@"
fi

export ROS_AUTOMATIC_DISCOVERY_RANGE="${ROS_AUTOMATIC_DISCOVERY_RANGE:-LOCALHOST}"
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-42}"
ARGS=(conn_type:="${RM_CONN:-rndis}" lidar_port:="${LIDAR_PORT:-/dev/ld19}" nav:="${NAV:-true}"
      operator_hosts:="${OPERATOR_HOSTS:-auto}" max_speed:="${MAX_SPEED_MPS:-3.5}" default_speed:="${DEFAULT_SPEED_MPS:-0.10}"
      tof_layout:="${TOF_LAYOUT:-}")
[ -n "${RM_SN:-}" ] && ARGS+=(sn:="${RM_SN}")
exec ros2 launch yachiyo_bringup robot.launch.py "${ARGS[@]}"
