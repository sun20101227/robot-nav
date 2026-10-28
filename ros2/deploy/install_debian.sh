#!/usr/bin/env bash
# Deploy the real chassis on Debian (Orange Pi 5 Plus, arm64) using the ROS 2 Jazzy container.
#
#   sudo bash ros2/deploy/install_debian.sh [--user robot] [--no-build] [--start]
#   sudo bash ros2/deploy/install_debian.sh --offline-image yachiyo-robot-jazzy-arm64.tar
#   bash ros2/deploy/install_debian.sh --root /tmp/stage --user "$(id -un)" --no-build   # file staging only
#
# Installs: docker.io (if missing), udev alias (/dev/ld19), /opt/yachiyo/*.sh,
# /etc/yachiyo/robot.env (only if missing), the two systemd services, and builds the image from
# ros2/deploy/debian/Dockerfile. Nothing here touches SSH keys, Wi-Fi or tokens.
#
# Debian 12/13 does not package ROS 2 Jazzy, so the stack runs in the official ros:jazzy arm64 image.
# The chassis is a RoboMaster EP driven through the vendored SDK; the gateway starts LOCKED either way.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROS2="$(dirname "$HERE")"
REPO="$(dirname "$ROS2")"
USER_NAME=robot; ROOT=""; BUILD=1; START=0; OFFLINE_IMAGE=""
while [ $# -gt 0 ]; do
  case "$1" in
    --user) USER_NAME="$2"; shift 2 ;;
    --no-build) BUILD=0; shift ;;
    --start) START=1; shift ;;
    --offline-image) OFFLINE_IMAGE="$2"; BUILD=0; shift 2 ;;
    --root) ROOT="$(realpath -m "$2")"; BUILD=0; shift 2 ;;

    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
die() { echo "install_debian: $*" >&2; exit 1; }
step() { echo "== $*"; }
[ "$ROOT" != "/" ] || die "--root / would write the real system; omit --root instead"

if [ -z "$ROOT" ]; then
  [ "$(id -u)" = 0 ] || die "run as root (sudo)"
  # shellcheck disable=SC1091
  . /etc/os-release
  [ "${ID:-}" = debian ] || die "Debian expected, found ${PRETTY_NAME:-unknown}; for Ubuntu 24.04 use install_pi.sh"
  case "${VERSION_CODENAME:-}" in
    bookworm|trixie) ;;
    bullseye) echo "WARN: Debian 11 (bullseye) is EOL; the container path still works, upgrading is recommended" >&2 ;;
    *) die "Debian 12 (bookworm) or 13 (trixie) expected, found ${VERSION_CODENAME:-unknown}" ;;
  esac
  [ "$(uname -m)" = aarch64 ] || echo "WARN: $(uname -m) is not aarch64; the arm64 image may not run here" >&2
  id "$USER_NAME" >/dev/null 2>&1 || die "user $USER_NAME does not exist (create it first, e.g. useradd -m -s /bin/bash $USER_NAME)"

  MISSING=()
  command -v docker >/dev/null 2>&1 || MISSING+=(docker.io)
  command -v curl >/dev/null 2>&1 || MISSING+=(curl)
  command -v ip >/dev/null 2>&1 || MISSING+=(iproute2)
  if [ "${#MISSING[@]}" -gt 0 ]; then
    step "install from Debian: ${MISSING[*]}"
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y "${MISSING[@]}"
  fi
  systemctl enable --now docker
  docker info >/dev/null 2>&1 || die "the Docker daemon is not usable; check 'systemctl status docker'"
fi

HOME_DIR="$(getent passwd "$USER_NAME" 2>/dev/null | cut -d: -f6 || true)"
HOME_DIR="${HOME_DIR:-/home/$USER_NAME}"

step "udev alias /dev/ld19"
install -D -m 0644 "$HERE/99-yachiyo-serial.rules" "$ROOT/etc/udev/rules.d/99-yachiyo-serial.rules"

step "host scripts in /opt/yachiyo"
for f in run_robot_container.sh run_bag_container.sh check_debian.sh; do
  install -D -m 0755 "$HERE/debian/$f" "$ROOT/opt/yachiyo/$f"
done
install -D -m 0755 "$HERE/record_bag.sh" "$ROOT/opt/yachiyo/record_bag.sh"

step "systemd services"
for f in yachiyo-robot.service yachiyo-bag.service; do
  install -D -m 0644 "$HERE/debian/$f" "$ROOT/etc/systemd/system/$f"
done

step "settings /etc/yachiyo/robot.env"
if [ -e "$ROOT/etc/yachiyo/robot.env" ]; then
  echo "kept the existing robot.env (compare with $HERE/debian/robot.env after updates)"
else
  install -d "$ROOT/etc/yachiyo"
  sed -e "s#/home/robot/#$HOME_DIR/#g" "$HERE/debian/robot.env" > "$ROOT/etc/yachiyo/robot.env"
  chmod 0644 "$ROOT/etc/yachiyo/robot.env"
fi
grep -q '^YACHIYO_IMAGE=' "$ROOT/etc/yachiyo/robot.env" \
  || die "the existing robot.env is not the Debian/container version; merge ros2/deploy/debian/robot.env into it"

step "map directory"
# The container runs as root; pre-create the bind-mount target and give it to the deployment user so maps can be
# copied out and map_saver_cli output is not root-owned.
install -d "$ROOT$HOME_DIR/maps"
if [ -z "$ROOT" ]; then
  chown "$USER_NAME:$(id -gn "$USER_NAME")" "$HOME_DIR/maps"
fi

if [ -z "$ROOT" ]; then
  step "serial/docker access for $USER_NAME"
  usermod -aG dialout "$USER_NAME"
  # check_debian.sh uses docker inspect/exec; the service itself runs as root.
  getent group docker >/dev/null 2>&1 && usermod -aG docker "$USER_NAME"
  udevadm control --reload-rules
  udevadm trigger --subsystem-match=tty
fi

if [ "$BUILD" = 1 ] && [ -z "$ROOT" ]; then
  IMAGE="$(sed -n 's/^YACHIYO_IMAGE=//p' /etc/yachiyo/robot.env)"
  [ -n "$IMAGE" ] || die "YACHIYO_IMAGE missing from /etc/yachiyo/robot.env"
  step "build $IMAGE (first build downloads ~1 GB on the board)"
  BUILD_ARGS=()
  # Set ROS_APT_MIRROR when packages.ros.org is unreachable from the board, e.g.
  #   ROS_APT_MIRROR=https://mirrors.tuna.tsinghua.edu.cn/ros2/ubuntu sudo -E bash ros2/deploy/install_debian.sh
  if [ -n "${ROS_APT_MIRROR:-}" ]; then
    BUILD_ARGS+=(--build-arg "ROS_APT_MIRROR=$ROS_APT_MIRROR")
  fi
  if [ -n "${UBUNTU_MIRROR:-}" ]; then
    BUILD_ARGS+=(--build-arg "UBUNTU_MIRROR=$UBUNTU_MIRROR")
  fi
  docker build ${BUILD_ARGS[@]+"${BUILD_ARGS[@]}"} -f "$HERE/debian/Dockerfile" -t "$IMAGE" "$REPO"
fi

if [ -n "$OFFLINE_IMAGE" ] && [ -z "$ROOT" ]; then
  [ -f "$OFFLINE_IMAGE" ] || die "offline image not found: $OFFLINE_IMAGE"
  step "load image from $OFFLINE_IMAGE"
  docker load -i "$OFFLINE_IMAGE"
  IMAGE="$(sed -n 's/^YACHIYO_IMAGE=//p' /etc/yachiyo/robot.env)"
  docker image inspect "$IMAGE" >/dev/null 2>&1 \
    || die "loaded image has no tag $IMAGE; save it with 'docker tag ... $IMAGE' on the build machine"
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
echo "  bash /opt/yachiyo/check_debian.sh         # as $USER_NAME (log in again first so the dialout group applies)"
echo "  journalctl -u yachiyo-robot -f            # logs"
echo "Phones: http://<board address>:8766/  (pairing code from the on-board screen)."
