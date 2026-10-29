#!/usr/bin/env bash
# Push the operator UI to the car and restart the stack, without rebuilding the image.
# Usage: bash ros2/tools/deploy_ui.sh [host] [user]
# The image is built with --symlink-install and mounts the source tree, so a colcon rebuild is enough.
set -euo pipefail

HOST="${1:-10.168.1.113}"
USER_NAME="${2:-orangepi}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

echo "==> copying web + operator package to ${USER_NAME}@${HOST}"
scp -r "${ROOT}/ros2/src/yachiyo_operator" "${USER_NAME}@${HOST}:/home/orangepi/robot-nav/ros2/src/"

echo "==> rebuilding yachiyo_operator inside the container"
ssh "${USER_NAME}@${HOST}" "docker exec yachiyo-robot bash -lc 'source /opt/ros/jazzy/setup.bash; cd /ws && colcon build --symlink-install --packages-select yachiyo_operator --cmake-args -DCMAKE_BUILD_TYPE=Release'"

echo "==> restarting yachiyo-robot"
ssh -t "${USER_NAME}@${HOST}" "sudo systemctl restart yachiyo-robot && sleep 5 && systemctl is-active yachiyo-robot"

echo "==> page: http://${HOST}:8766/"
