#!/usr/bin/env bash
# Started by yachiyo-bag.service: records one run (BAG_DIR/run-YYYYmmdd-HHMMSS) per start, split every BAG_SPLIT_MB.
# Before recording, the oldest runs are deleted so that at most BAG_KEEP_RUNS runs and BAG_MAX_TOTAL_MB remain.
# While recording, free space is checked every 30 s; below BAG_MIN_FREE_MB the recording stops cleanly.
# Recording problems never touch the robot service.
#   record_bag.sh             record (needs ROS)
#   record_bag.sh --prune     only apply the retention rules (no ROS needed; used by the tests)
#   record_bag.sh --topics    print the recorded topics (used by the tests)
set -eo pipefail
BAG_DIR="${BAG_DIR:-$HOME/bags}"
BAG_KEEP_RUNS="${BAG_KEEP_RUNS:-10}"
BAG_MAX_TOTAL_MB="${BAG_MAX_TOTAL_MB:-4000}"
BAG_SPLIT_MB="${BAG_SPLIT_MB:-200}"
BAG_MIN_FREE_MB="${BAG_MIN_FREE_MB:-2000}"
TOPICS=(/odom /odometry/filtered /imu/data /scan /speed_limit
        /diagnostics /cmd_vel /cmd_vel_muxed /cmd_vel_teleop /cmd_vel_nav_smoothed /operator_lock
        /collision_monitor_state /plan /tf /tf_static /navigate_to_pose/_action/status)

# Fitted EP ToF sensors (same TOF_LAYOUT as the robot service): name:x:y:yaw_deg per port -> /range/tof_<name>.
IFS=',' read -r -a _tof <<< "${TOF_LAYOUT:-}"
for _entry in "${_tof[@]}"; do
  _name="${_entry%%:*}"; _name="${_name// /}"
  [ -n "$_name" ] && [ "$_name" != "-" ] && TOPICS+=("/range/tof_${_name}")
done
if [ "${1:-}" = "--topics" ]; then printf '%s\n' "${TOPICS[@]}"; exit 0; fi

case "$BAG_DIR" in
  ""|/|/home|/home/*/|"$HOME"|"$HOME/") echo "refusing BAG_DIR=$BAG_DIR" >&2; exit 2 ;;
esac

free_mb() { df -Pm "$BAG_DIR" | awk 'NR==2 {print $4}'; }

run_dirs() {
  find "$BAG_DIR" -mindepth 1 -maxdepth 1 -type d -regextype posix-extended -regex '.*/run-[0-9]{8}-[0-9]{6}'
}

prune() {
  mkdir -p "$BAG_DIR"
  local runs=() run size i=0 total=0
  # Only directories this script created; newest first (the names sort by time).
  mapfile -t runs < <(run_dirs | sort -r)
  for run in "${runs[@]}"; do
    size=$(du -sm "$run" | cut -f1)
    i=$((i + 1)); total=$((total + size))
    # Keep room for the run about to start: the newest kept runs share BAG_KEEP_RUNS - 1 slots.
    if [ "$i" -ge "$BAG_KEEP_RUNS" ] || [ "$total" -gt "$BAG_MAX_TOTAL_MB" ]; then
      rm -rf -- "$run"; echo "deleted old recording $run (${size} MB)"
    fi
  done
  # Still short of space: delete further runs, oldest first.
  mapfile -t runs < <(run_dirs | sort)
  for run in "${runs[@]}"; do
    [ "$(free_mb)" -ge "$BAG_MIN_FREE_MB" ] && break
    rm -rf -- "$run"; echo "deleted $run for free space"
  done
}

prune
[ "${1:-}" = "--prune" ] && exit 0

if [ "$(free_mb)" -lt "$BAG_MIN_FREE_MB" ]; then
  echo "only $(free_mb) MB free on $BAG_DIR (< $BAG_MIN_FREE_MB): not recording" >&2
  exit 0
fi

set +u
# shellcheck disable=SC1091
source /opt/ros/jazzy/setup.bash
set -u
export ROS_AUTOMATIC_DISCOVERY_RANGE="${ROS_AUTOMATIC_DISCOVERY_RANGE:-LOCALHOST}"
export ROS_DOMAIN_ID="${ROS_DOMAIN_ID:-42}"

out="$BAG_DIR/run-$(date +%Y%m%d-%H%M%S)"
ros2 bag record -o "$out" --max-bag-size $((BAG_SPLIT_MB * 1024 * 1024)) --include-hidden-topics "${TOPICS[@]}" &
rec=$!
# A background job of a non-interactive shell ignores SIGINT, so the recorder is stopped with SIGTERM
# (it then closes the bag and writes metadata.yaml).
trap 'kill -TERM "$rec" 2>/dev/null; wait "$rec"; exit 0' INT TERM
while kill -0 "$rec" 2>/dev/null; do
  sleep 30 &
  wait $! || true
  if [ "$(free_mb)" -lt "$BAG_MIN_FREE_MB" ]; then
    echo "free space below $BAG_MIN_FREE_MB MB: stopping the recording" >&2
    kill -TERM "$rec"; wait "$rec" || true
    exit 0
  fi
done
wait "$rec"
