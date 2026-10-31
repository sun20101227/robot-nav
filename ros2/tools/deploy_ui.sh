#!/usr/bin/env bash
# Push the operator UI to the car and restart the stack.
#
# The systemd service does `docker rm -f` + `docker run --rm` on every restart, so a colcon build
# inside the running container is thrown away. Files that already exist are served through the
# read-only /ws/src bind mount and take effect on restart; added/removed files need a rebuilt image.
# This script therefore rebuilds the image from the synced source instead of building in-container.
#
# Usage: bash ros2/tools/deploy_ui.sh [host] [user]
set -euo pipefail

HOST="${1:-10.168.1.113}"
USER_NAME="${2:-orangepi}"
TARGET_DIR="${TARGET_DIR:-/home/orangepi/robot-nav}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
STAMP="$(date +%Y%m%d-%H%M%S)"

echo "==> copying web + operator package to ${USER_NAME}@${HOST}:${TARGET_DIR}/ros2/src"
scp -r "${ROOT}/ros2/src/yachiyo_operator" "${USER_NAME}@${HOST}:${TARGET_DIR}/ros2/src/"

echo "==> tagging current image for rollback (yachiyo-robot:jazzy-before-ui-${STAMP})"
ssh "${USER_NAME}@${HOST}" "docker tag yachiyo-robot:jazzy yachiyo-robot:jazzy-before-ui-${STAMP} 2>/dev/null || true"

echo "==> rebuilding image from ${TARGET_DIR} (new static files need the image build layer)"
ssh "${USER_NAME}@${HOST}" "cd '${TARGET_DIR}' && docker build --progress=plain -f ros2/deploy/debian/Dockerfile -t yachiyo-robot:jazzy ."

echo "==> restarting yachiyo-robot"
ssh -t "${USER_NAME}@${HOST}" "sudo systemctl restart yachiyo-robot && sleep 5 && systemctl is-active yachiyo-robot"

echo "==> page: http://${HOST}:8766/"
