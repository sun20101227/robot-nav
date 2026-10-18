#!/usr/bin/env bash
# Copy ros2/src into the WSL workspace (~/ws) and build it. Run from the ros2 directory through wsl.exe.
set -euo pipefail
set +u; source /opt/ros/jazzy/setup.bash; set -u
mkdir -p ~/ws/src
rm -rf ~/ws/src/yachiyo_*
cp -r src/yachiyo_* ~/ws/src/
cd ~/ws
colcon build --symlink-install --event-handlers console_direct- 2>&1 | tail -n 15
