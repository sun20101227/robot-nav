#!/usr/bin/env bash
# Started by yachiyo-robot.service: the real chassis (ESP32 bridge, LD19, EKF, twist_mux, Nav2, operator gateway).
# After a crash systemd restarts it; the gateway comes back LOCKED and the ESP32 has locked itself on link loss,
# so a restart never resumes motion: a person must clear, slide to start and press the button on the car again.
set -eo pipefail
: "${YACHIYO_WS:?set YACHIYO_WS in /etc/yachiyo/robot.env}"
set +u
# shellcheck disable=SC1091
source /opt/ros/jazzy/setup.bash
# shellcheck disable=SC1091
source "$YACHIYO_WS/install/setup.bash"
set -u
export ROS_AUTOMATIC_DISCOVERY_RANGE="${ROS_AUTOMATIC_DISCOVERY_RANGE:-LOCALHOST}"
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-42}"
ARGS=(conn_type:="${RM_CONN:-rndis}" lidar_port:="${LIDAR_PORT:-/dev/ld19}" nav:="${NAV:-true}"
      operator_hosts:="${OPERATOR_HOSTS:-auto}" max_speed:="${MAX_SPEED_MPS:-3.5}" default_speed:="${DEFAULT_SPEED_MPS:-0.10}"
      tof_layout:="${TOF_LAYOUT:-}")
[ -n "${RM_SN:-}" ] && ARGS+=(sn:="${RM_SN}")
exec ros2 launch yachiyo_bringup robot.launch.py "${ARGS[@]}"
