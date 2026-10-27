#!/usr/bin/env bash
# Deploy the robot stack on the Pi (Ubuntu 24.04 with ROS 2 from ros2/tools/setup_jazzy.sh --no-sim).
# Run as root from a copy of the repository on the Pi:
#   sudo bash ros2/deploy/install_pi.sh [--user robot] [--no-build] [--start]
# It installs: udev aliases (/dev/esp32, /dev/ld19), /opt/yachiyo/*.sh, the two systemd services (enabled at boot),
# /etc/yachiyo/robot.env (only if missing) and builds the workspace as the robot user.
# Nothing here touches SSH keys, Wi-Fi or tokens. --start starts the services now (the ESP32 firmware still has
# motors compiled out until the bench tests; the gateway starts LOCKED either way).
#   --root DIR  stage every file under DIR instead of / (to check the result on a PC); implies --no-build, no systemctl.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROS2="$(dirname "$HERE")"
USER_NAME=robot; ROOT=""; BUILD=1; START=0
while [ $# -gt 0 ]; do
  case "$1" in
    --user) USER_NAME="$2"; shift 2 ;;
    --no-build) BUILD=0; shift ;;
    --start) START=1; shift ;;
    --root) ROOT="$(realpath -m "$2")"; BUILD=0; shift 2 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
die() { echo "install_pi: $*" >&2; exit 1; }
step() { echo "== $*"; }

if [ -z "$ROOT" ]; then
  [ "$(id -u)" = 0 ] || die "run as root (sudo)"
  . /etc/os-release
  [ "$VERSION_CODENAME" = noble ] || die "Ubuntu 24.04 (noble) expected, found $VERSION_CODENAME; on Debian (Orange Pi 5 Plus) use ros2/deploy/install_debian.sh instead"
  [ -f /opt/ros/jazzy/setup.bash ] || die "ROS 2 Jazzy missing: run ros2/tools/setup_jazzy.sh --no-sim first"
  id "$USER_NAME" >/dev/null 2>&1 || die "user $USER_NAME does not exist"
fi
HOME_DIR="$(getent passwd "$USER_NAME" 2>/dev/null | cut -d: -f6 || true)"
HOME_DIR="${HOME_DIR:-/home/$USER_NAME}"

step "udev aliases /dev/esp32 and /dev/ld19"
install -D -m 0644 "$HERE/99-yachiyo-serial.rules" "$ROOT/etc/udev/rules.d/99-yachiyo-serial.rules"

step "scripts in /opt/yachiyo"
for f in run_robot.sh record_bag.sh check_pi.sh; do
  install -D -m 0755 "$HERE/$f" "$ROOT/opt/yachiyo/$f"
done

step "systemd services (User=$USER_NAME)"
for f in yachiyo-robot.service yachiyo-bag.service; do
  install -d "$ROOT/etc/systemd/system"
  sed "s/^User=robot$/User=$USER_NAME/" "$HERE/$f" > "$ROOT/etc/systemd/system/$f"
  chmod 0644 "$ROOT/etc/systemd/system/$f"
done

step "settings /etc/yachiyo/robot.env"
if [ -e "$ROOT/etc/yachiyo/robot.env" ]; then
  echo "kept the existing robot.env (compare with $HERE/robot.env after updates)"
else
  install -d "$ROOT/etc/yachiyo"
  sed -e "s#/home/robot/#$HOME_DIR/#g" "$HERE/robot.env" > "$ROOT/etc/yachiyo/robot.env"
  chmod 0644 "$ROOT/etc/yachiyo/robot.env"
fi

if [ -z "$ROOT" ]; then
  step "serial access for $USER_NAME"
  usermod -aG dialout "$USER_NAME"
  # The rules also tell ModemManager (if installed) to leave the robot's serial ports alone.
  udevadm control --reload-rules
  udevadm trigger --subsystem-match=tty
fi

if [ "$BUILD" = 1 ]; then
  WS="$(sed -n 's/^YACHIYO_WS=//p' /etc/yachiyo/robot.env)"
  step "build the workspace in $WS (a few minutes on the Pi 4)"
  install -d -o "$USER_NAME" -g "$USER_NAME" "$WS/src"
  # Fresh copy of the packages; build/ and install/ are kept for incremental builds.
  rm -rf "${WS:?}/src/"yachiyo_*
  cp -r "$ROS2/src/"yachiyo_* "$WS/src/"
  chown -R "$USER_NAME:$USER_NAME" "$WS/src"
  sudo -u "$USER_NAME" bash -c "set +u; source /opt/ros/jazzy/setup.bash; cd '$WS' && \
    colcon build --cmake-args -DCMAKE_BUILD_TYPE=Release --parallel-workers 2 --event-handlers console_cohesion+"
fi

if [ -z "$ROOT" ]; then
  step "enable at boot"
  systemctl daemon-reload
  systemctl enable yachiyo-robot.service yachiyo-bag.service
  if [ "$START" = 1 ]; then
    systemctl restart yachiyo-robot.service yachiyo-bag.service
  fi
fi

echo
echo "Done. Next:"
[ "$START" = 1 ] || echo "  sudo systemctl start yachiyo-robot        # or reboot; yachiyo-bag starts with it"
echo "  bash /opt/yachiyo/check_pi.sh             # as $USER_NAME (log in again first so the dialout group applies)"
echo "  journalctl -u yachiyo-robot -f            # logs"
echo "Phones: http://<pi address>:8766/  (pairing code from the on-board screen)."
