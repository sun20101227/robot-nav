#!/usr/bin/env bash
# Post-deployment check on the Pi (as the robot user):  bash /opt/yachiyo/check_pi.sh
# Prints PASS / WARN / FAIL per item and exits 1 if anything failed. Reads no credential files.
set -uo pipefail
ENV_FILE="${ENV_FILE:-/etc/yachiyo/robot.env}"
# shellcheck disable=SC1090
[ -r "$ENV_FILE" ] && set -a && . "$ENV_FILE" && set +a
fails=0
pass() { echo "PASS $*"; }
warn() { echo "WARN $*"; }
fail() { echo "FAIL $*"; fails=$((fails + 1)); }

. /etc/os-release
[ "${VERSION_CODENAME:-}" = noble ] && pass "Ubuntu 24.04" || fail "Ubuntu 24.04 expected, found ${PRETTY_NAME:-?}"
[ -f /opt/ros/jazzy/setup.bash ] && pass "ROS 2 Jazzy installed" || fail "ROS 2 Jazzy missing (setup_jazzy.sh --no-sim)"
[ -f "${YACHIYO_WS:-/nonexistent}/install/setup.bash" ] && pass "workspace built ($YACHIYO_WS)" || fail "workspace not built"
id -nG | grep -qw dialout && pass "user $(id -un) in dialout" || fail "user $(id -un) not in dialout (log out and in after install)"

for unit in yachiyo-robot yachiyo-bag; do
  systemctl is-enabled --quiet "$unit" && pass "$unit enabled at boot" || fail "$unit not enabled"
  systemctl is-active --quiet "$unit" && pass "$unit running" || fail "$unit not running (journalctl -u $unit -n 50)"
done

for dev in "${ESP32_PORT:-/dev/esp32}" "${LIDAR_PORT:-/dev/ld19}"; do
  if [ -e "$dev" ]; then pass "$dev -> $(readlink -f "$dev")"; else warn "$dev absent (device unplugged, or a different USB chip: see 99-yachiyo-serial.rules)"; fi
done

code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:8766/ || true)
[ "$code" = 200 ] && pass "operator page on :8766" || fail "operator page on :8766 answered '$code'"
for ip in $(ip -4 -o addr show scope global | awk '{split($4, a, "/"); print a[1]}'); do
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 "http://$ip:8766/" || true)
  [ "$code" = 200 ] && pass "phones can open http://$ip:8766/" || fail "http://$ip:8766/ answered '$code'"
done

if [ -f /opt/ros/jazzy/setup.bash ]; then
  set +u
  # shellcheck disable=SC1091
  source /opt/ros/jazzy/setup.bash
  set -u
  export ROS_AUTOMATIC_DISCOVERY_RANGE="${ROS_AUTOMATIC_DISCOVERY_RANGE:-LOCALHOST}" ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-42}"
  # The gateway's operator_lock heartbeat (10 Hz) is what lets twist_mux pass any command at all.
  if timeout 6 ros2 topic echo --once /operator_lock std_msgs/msg/Bool >/dev/null 2>&1; then
    pass "operator_lock heartbeat present"
  else
    fail "no operator_lock heartbeat (gateway down: the chassis cannot move)"
  fi
fi

newest=$(find "${BAG_DIR:-$HOME/bags}" -mindepth 1 -maxdepth 1 -type d -name 'run-*' 2>/dev/null | sort | tail -1)
[ -n "$newest" ] && pass "recording: $newest ($(du -sh "$newest" | cut -f1))" || warn "no recording yet in ${BAG_DIR:-$HOME/bags}"
free=$(df -Pm "${BAG_DIR:-$HOME}" 2>/dev/null | awk 'NR==2 {print $4}')
[ "${free:-0}" -ge "${BAG_MIN_FREE_MB:-2000}" ] && pass "free space ${free} MB" || warn "free space ${free:-?} MB (< ${BAG_MIN_FREE_MB:-2000}: recording stops)"

if [ -r /sys/class/thermal/thermal_zone0/temp ]; then
  t=$(( $(cat /sys/class/thermal/thermal_zone0/temp) / 1000 ))
  [ "$t" -lt 75 ] && pass "CPU ${t} °C" || warn "CPU ${t} °C (fan / heatsink?)"
fi
if command -v vcgencmd >/dev/null 2>&1; then
  thr=$(vcgencmd get_throttled | cut -d= -f2)
  [ "$thr" = 0x0 ] && pass "no under-voltage / throttling" || warn "get_throttled=$thr (5.1 V 3 A supply?)"
fi

echo "$fails failure(s)"
[ "$fails" -eq 0 ]
