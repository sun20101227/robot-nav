#!/usr/bin/env bash
# Started by yachiyo-bag.service on the Debian host: records one rosbag2 run per start in the same Jazzy image.
# Same network/IPC namespaces as yachiyo-robot, so it sees the robot's ROS 2 traffic on loopback.
# A recording failure never stops the robot service.
set -euo pipefail

: "${YACHIYO_IMAGE:?set YACHIYO_IMAGE in /etc/yachiyo/robot.env}"
: "${YACHIYO_BAG_CONTAINER:?set YACHIYO_BAG_CONTAINER in /etc/yachiyo/robot.env}"
: "${BAG_DIR:?set BAG_DIR in /etc/yachiyo/robot.env}"

mkdir -p "$BAG_DIR"

# Remove a container left behind by an unclean shutdown/power loss; systemd owns this name.
docker rm -f "$YACHIYO_BAG_CONTAINER" >/dev/null 2>&1 || true

exec docker run --rm \
  --name "$YACHIYO_BAG_CONTAINER" \
  --network host \
  --ipc host \
  --init \
  --stop-timeout=30 \
  -v "${BAG_DIR}:${BAG_DIR}" \
  -e BAG_DIR \
  -e BAG_KEEP_RUNS \
  -e BAG_MAX_TOTAL_MB \
  -e BAG_SPLIT_MB \
  -e BAG_MIN_FREE_MB \
  -e TOF_LAYOUT \
  -e ROS_AUTOMATIC_DISCOVERY_RANGE \
  -e ROS_DOMAIN_ID \
  "$YACHIYO_IMAGE" /opt/yachiyo/record_bag.sh
