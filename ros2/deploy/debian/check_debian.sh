#!/usr/bin/env bash
# Post-deployment check on the Debian board (as the robot user):  bash /opt/yachiyo/check_debian.sh
# Prints PASS / WARN / FAIL per item and exits 1 if anything failed. Reads no credential files.
# pass/warn/fail always return 0, so the `check && pass || fail` idiom is intentional here.
# shellcheck disable=SC2015
set -uo pipefail
ENV_FILE="${ENV_FILE:-/etc/yachiyo/robot.env}"
# shellcheck disable=SC1090
[ -r "$ENV_FILE" ] && set -a && . "$ENV_FILE" && set +a
fails=0
pass() { echo "PASS $*"; }
warn() { echo "WARN $*"; }
fail() { echo "FAIL $*"; fails=$((fails + 1)); }

# shellcheck disable=SC1091
. /etc/os-release
if [ "${ID:-}" = debian ] && { [ "${VERSION_CODENAME:-}" = bookworm ] || [ "${VERSION_CODENAME:-}" = trixie ]; }; then
  pass "Debian ${VERSION_CODENAME}"
elif [ "${ID:-}" = debian ] && [ "${VERSION_CODENAME:-}" = bullseye ]; then
  warn "Debian 11 (bullseye) is EOL; the container path works but upgrading is recommended"
else
  fail "Debian 12/13 expected, found ${PRETTY_NAME:-?}"
fi
case "$(uname -m)" in
  aarch64) pass "aarch64" ;;
  *) warn "arch $(uname -m); the deployed image is arm64" ;;
esac

if command -v docker >/dev/null 2>&1; then
  pass "docker $(docker --version | awk '{print $3}' | tr -d ,)"
  if docker info >/dev/null 2>&1; then
    pass "docker daemon accessible"
  elif [ "$(id -u)" = 0 ]; then
    fail "docker daemon not running (systemctl status docker)"
  else
    fail "docker not accessible: log in again (docker group) or run this check with sudo"
  fi
  image="${YACHIYO_IMAGE:-yachiyo-robot:jazzy}"
  docker image inspect "$image" >/dev/null 2>&1 && pass "image $image present" || fail "image $image missing (install_debian.sh --no-build skips building it)"
else
  fail "docker missing (install_debian.sh installs docker.io)"
fi
container="${YACHIYO_CONTAINER:-yachiyo-robot}"
[ "$(docker inspect -f '{{.State.Running}}' "$container" 2>/dev/null || true)" = true ] \
  && pass "container $container running" || fail "container $container not running (journalctl -u yachiyo-robot -n 50)"

id -nG | grep -qw dialout && pass "user $(id -un) in dialout" || fail "user $(id -un) not in dialout (log out and in after install)"

for unit in yachiyo-robot yachiyo-bag; do
  systemctl is-enabled --quiet "$unit" && pass "$unit enabled at boot" || fail "$unit not enabled"
  systemctl is-active --quiet "$unit" && pass "$unit running" || fail "$unit not running (journalctl -u $unit -n 50)"
done

for dev in "${LIDAR_PORT:-/dev/ld19}"; do
  if [ -e "$dev" ]; then pass "$dev -> $(readlink -f "$dev")"; else warn "$dev absent (device unplugged, or a different USB chip: see 99-yachiyo-serial.rules)"; fi
done

# After a reboot the container starts before `ros2 launch` has finished; wait up to 60 s instead of failing early.
code=000
for _ in $(seq 1 30); do
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:8766/ || true)
  [ "$code" = 200 ] && break
  sleep 2
done
[ "$code" = 200 ] && pass "operator page on :8766" || fail "operator page on :8766 answered '$code'"
for ip in $(ip -4 -o addr show scope global | awk '{split($4, a, "/"); print a[1]}'); do
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 "http://$ip:8766/" || true)
  [ "$code" = 200 ] && pass "phones can open http://$ip:8766/" || fail "http://$ip:8766/ answered '$code'"
done

if command -v docker >/dev/null 2>&1 && [ "$(docker inspect -f '{{.State.Running}}' "$container" 2>/dev/null || true)" = true ]; then
  # The gateway's operator_lock heartbeat (10 Hz) is what lets twist_mux pass any command at all.
  hb=0
  for _ in $(seq 1 6); do
    if timeout 8 docker exec "$container" bash -lc \
        'source /opt/ros/jazzy/setup.bash; source /ws/install/setup.bash; timeout 6 ros2 topic echo --once /operator_lock std_msgs/msg/Bool' >/dev/null 2>&1; then
      hb=1; break
    fi
    sleep 5
  done
  [ "$hb" = 1 ] && pass "operator_lock heartbeat present" || fail "no operator_lock heartbeat (gateway down: the chassis cannot move)"

  if docker exec "$container" python3 -c 'import robomaster' >/dev/null 2>&1; then
    pass "RoboMaster SDK importable"
  else
    fail "RoboMaster SDK missing in the image (rebuild from ros2/deploy/debian/Dockerfile)"
  fi
  if timeout 10 docker exec "$container" bash -lc \
      'source /opt/ros/jazzy/setup.bash; source /ws/install/setup.bash; timeout 8 ros2 topic echo --once /odom nav_msgs/msg/Odometry' >/dev/null 2>&1; then
    pass "/odom publishing (EP connected)"
  else
    warn "/odom absent (EP not connected or link down)"
  fi
  if timeout 10 docker exec "$container" bash -lc \
      'source /opt/ros/jazzy/setup.bash; source /ws/install/setup.bash; timeout 8 ros2 topic echo --once /battery_state sensor_msgs/msg/BatteryState' >/dev/null 2>&1; then
    pass "/battery_state publishing"
  else
    warn "/battery_state absent (EP not connected)"
  fi
  if timeout 10 docker exec "$container" bash -lc \
      'source /opt/ros/jazzy/setup.bash; source /ws/install/setup.bash; timeout 8 ros2 topic echo --once /range/RF sensor_msgs/msg/Range' >/dev/null 2>&1; then
    pass "/range/RF publishing (EP ToF)"
  else
    warn "/range/RF absent (EP ToF not connected or disabled)"
  fi
  # The base diagnostics carry per-feed freshness; a stale feed now locks the chassis, so surface it here.
  diag=$(timeout 12 docker exec "$container" bash -lc \
      'source /opt/ros/jazzy/setup.bash; source /ws/install/setup.bash; timeout 8 ros2 topic echo --once /diagnostics diagnostic_msgs/msg/DiagnosticArray' 2>/dev/null || true)
  if echo "$diag" | grep -q "name: base"; then
    pass "base diagnostics present"
    for key in attitude_valid position_valid envelope_scale; do
      echo "$diag" | grep -q "key: $key" && pass "diagnostics has $key" \
        || warn "diagnostics missing $key (image built before the hardening)"
    done
    echo "$diag" | grep -A1 "key: attitude_valid" | grep -q "False" && warn "attitude stale now (chassis would be locked)"
  else
    warn "/diagnostics from base absent (EP not connected)"
  fi
  if timeout 10 docker exec "$container" bash -lc \
      'source /opt/ros/jazzy/setup.bash; source /ws/install/setup.bash; timeout 8 ros2 topic echo --once /map nav_msgs/msg/OccupancyGrid' >/dev/null 2>&1; then
    pass "/map publishing (map_server or SLAM)"
  else
    warn "/map absent (map_mode is none, or no map loaded)"
  fi
  if timeout 10 docker exec "$container" bash -lc \
      'source /opt/ros/jazzy/setup.bash; source /ws/install/setup.bash; ros2 node list 2>/dev/null | grep -qx "/amcl"' >/dev/null 2>&1; then
    pass "AMCL running (localization)"
  else
    warn "AMCL not running (map_mode is not localization)"
  fi
fi

newest=$(find "${BAG_DIR:-$HOME/bags}" -mindepth 1 -maxdepth 1 -type d -name 'run-*' 2>/dev/null | sort | tail -1)
[ -n "$newest" ] && pass "recording: $newest ($(du -sh "$newest" | cut -f1))" || warn "no recording yet in ${BAG_DIR:-$HOME/bags}"
free=$(df -Pm "${BAG_DIR:-$HOME}" 2>/dev/null | awk 'NR==2 {print $4}')
[ "${free:-0}" -ge "${BAG_MIN_FREE_MB:-2000}" ] && pass "free space ${free} MB" || warn "free space ${free:-?} MB (< ${BAG_MIN_FREE_MB:-2000}: recording stops)"

# RK3588 exposes the SoC thermal zones through the generic thermal class; there is no vcgencmd on Debian.
for zone in /sys/class/thermal/thermal_zone*/temp; do
  [ -r "$zone" ] || continue
  t=$(( $(cat "$zone") / 1000 ))
  [ "$t" -lt 85 ] && pass "$(basename "$(dirname "$zone")") ${t} °C" || fail "$(basename "$(dirname "$zone")") ${t} °C (heatsink / fan?)"
done

for online in /sys/class/power_supply/*/online; do
  [ -r "$online" ] || continue
  name=$(basename "$(dirname "$online")")
  # tcpm-source-psy-* is the USB-C PD controller; it is "offline" on boards powered from the barrel jack.
  case "$name" in tcpm-*) continue ;; esac
  [ "$(cat "$online")" = 1 ] || warn "$name reports offline (check the board's rated PSU and cable)"
done

echo "$fails failure(s)"
[ "$fails" -eq 0 ]
