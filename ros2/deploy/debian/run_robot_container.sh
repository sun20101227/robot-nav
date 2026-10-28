#!/usr/bin/env bash
# Started by yachiyo-robot.service on the Debian host: runs the robot stack in the Jazzy container.
#
# The container shares the host network namespace (the operator page is reached at <board>:8766 and ROS stays on
# loopback) and the host IPC namespace (Fast DDS shared memory). /dev is bind-mounted and only tty devices are
# allowed through the device cgroup, so a re-plugged LD19 is visible without restarting the container.
#
# A container restart never resumes motion: the gateway starts LOCKED and the base locks itself on link loss.
set -euo pipefail

: "${YACHIYO_IMAGE:?set YACHIYO_IMAGE in /etc/yachiyo/robot.env}"
: "${YACHIYO_CONTAINER:?set YACHIYO_CONTAINER in /etc/yachiyo/robot.env}"
: "${YACHIYO_DATA_VOLUME:?set YACHIYO_DATA_VOLUME in /etc/yachiyo/robot.env}"
: "${RM_CONN:?}" "${LIDAR_PORT:?}" "${NAV:?}" "${OPERATOR_HOSTS:?}" "${MAPS_DIR:?set MAPS_DIR in /etc/yachiyo/robot.env}"

# Remove a container left behind by an unclean shutdown/power loss; systemd owns this name.
docker rm -f "$YACHIYO_CONTAINER" >/dev/null 2>&1 || true

# Major numbers: 4 = ttyS*, 166 = ttyACM*, 188 = ttyUSB*, 204 = ttyAMA* (LD19 uses ttyUSB).
# The EP's USB link is RNDIS networking, exposed by --network host once the host brings usb0 up.
exec docker run --rm \
  --name "$YACHIYO_CONTAINER" \
  --network host \
  --ipc host \
  --init \
  --stop-signal=SIGINT \
  --stop-timeout=20 \
  --device-cgroup-rule='c 4:* rmw' \
  --device-cgroup-rule='c 166:* rmw' \
  --device-cgroup-rule='c 188:* rmw' \
  --device-cgroup-rule='c 204:* rmw' \
  -v /dev:/dev \
  -v "${YACHIYO_DATA_VOLUME}:/root/.local/share/yachiyo_operator" \
  -v "${MAPS_DIR}:${MAPS_DIR}" \
  -v "${YACHIYO_SRC:-/home/orangepi/robot-nav/ros2/src}:/ws/src:ro" \
  -e RM_CONN \
  -e RM_SN \
  -e RM_IP \
  -e LIDAR_PORT \
  -e NAV \
  -e SAFETY_LIDAR \
  -e OPERATOR_HOSTS \
  -e ROS_AUTOMATIC_DISCOVERY_RANGE \
  -e ROS_DOMAIN_ID \
  "$YACHIYO_IMAGE"
