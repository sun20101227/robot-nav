#!/usr/bin/env bash
# Checks of the deployment kit that need no Pi and no root:  bash ros2/deploy/test_deploy.sh
# Staged install (--root), unit files (systemd-analyze verify), udev rules (udevadm verify), bag retention.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$(dirname "$HERE")")"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
fails=0
check() { if eval "$2"; then echo "PASS $1"; else echo "FAIL $1"; fails=$((fails + 1)); fi; }

for f in "$HERE"/*.sh "$HERE"/debian/*.sh; do bash -n "$f" || fails=$((fails + 1)); done
check "scripts parse" "[ $fails -eq 0 ]"

bash "$HERE/install_pi.sh" --root "$T/stage" --user "$(id -un)" >/dev/null
check "staged install puts every file in place" \
  "[ -x $T/stage/opt/yachiyo/run_robot.sh ] && [ -x $T/stage/opt/yachiyo/record_bag.sh ] && [ -x $T/stage/opt/yachiyo/check_pi.sh ] \
   && [ -f $T/stage/etc/udev/rules.d/99-yachiyo-serial.rules ] && [ -f $T/stage/etc/yachiyo/robot.env ] \
   && grep -q '^User=$(id -un)$' $T/stage/etc/systemd/system/yachiyo-robot.service"
echo "# changed by hand" >> "$T/stage/etc/yachiyo/robot.env"
bash "$HERE/install_pi.sh" --root "$T/stage" >/dev/null
check "a second install keeps the edited robot.env" "grep -q 'changed by hand' $T/stage/etc/yachiyo/robot.env"

# --- Debian / Orange Pi 5 Plus (container) kit ---
bash "$HERE/install_debian.sh" --root "$T/debian-stage" --user "$(id -un)" --no-build >/dev/null
check "Debian staged install puts every host file in place" \
  "[ -x $T/debian-stage/opt/yachiyo/run_robot_container.sh ] && [ -x $T/debian-stage/opt/yachiyo/run_bag_container.sh ] \
   && [ -x $T/debian-stage/opt/yachiyo/check_debian.sh ] && [ -x $T/debian-stage/opt/yachiyo/record_bag.sh ] \
   && [ -f $T/debian-stage/etc/udev/rules.d/99-yachiyo-serial.rules ] \
   && [ -f $T/debian-stage/etc/yachiyo/robot.env ] \
   && [ -f $T/debian-stage/etc/systemd/system/yachiyo-robot.service ] \
   && grep -q '^YACHIYO_IMAGE=yachiyo-robot:jazzy$' $T/debian-stage/etc/yachiyo/robot.env"
echo "# changed by hand" >> "$T/debian-stage/etc/yachiyo/robot.env"
bash "$HERE/install_debian.sh" --root "$T/debian-stage" --no-build >/dev/null
check "a second Debian install keeps the edited robot.env" "grep -q 'changed by hand' $T/debian-stage/etc/yachiyo/robot.env"

# The Debian units ExecStart=/usr/bin/docker, so systemd-analyze verify is only meaningful on the board with Docker
# installed; the staging check above covers paths and file modes here.

# Static checks of the image definition (the image itself cannot be built without Docker).
check "Dockerfile uses the official Jazzy base" "grep -q '^FROM ros:jazzy-ros-base' '$HERE/debian/Dockerfile'"
missing=0
while read -r _ src _; do
  [ -e "$REPO/$src" ] || { echo "missing COPY source: $src"; missing=1; }
done < <(awk '$1 == "COPY" {print}' "$HERE/debian/Dockerfile")
check "every Dockerfile COPY source exists" "[ $missing -eq 0 ]"

mkdir -p "$T/units"
for u in yachiyo-robot yachiyo-bag; do
  sed "s#/opt/yachiyo/#$T/stage/opt/yachiyo/#; s#/etc/yachiyo/#$T/stage/etc/yachiyo/#; s#^User=.*#User=$(id -un)#" \
    "$HERE/$u.service" > "$T/units/$u.service"
done
if command -v systemd-analyze >/dev/null; then
  check "systemd units verify" "systemd-analyze verify $T/units/yachiyo-robot.service $T/units/yachiyo-bag.service 2>&1 | tee $T/verify.log | (! grep -q .)"
fi
if udevadm verify --help >/dev/null 2>&1; then
  check "udev rules verify" "udevadm verify $HERE/99-yachiyo-serial.rules >/dev/null 2>&1"
fi

# --- bag retention ---
B="$T/bags"
mkrun() { mkdir -p "$B/$1"; dd if=/dev/zero of="$B/$1/data.mcap" bs=1M count="$2" status=none; }
for i in $(seq -w 1 12); do mkrun "run-202610${i}-120000" 1; done
mkdir -p "$B/notes" "$B/run-abc"
BAG_DIR="$B" BAG_KEEP_RUNS=10 BAG_MAX_TOTAL_MB=1000 BAG_MIN_FREE_MB=0 bash "$HERE/record_bag.sh" --prune >/dev/null
check "keeps the newest 9 runs (+ the one about to start = 10)" \
  "[ \$(ls -d $B/run-2026*-120000 | wc -l) -eq 9 ] && [ -d $B/run-20261012-120000 ] && [ ! -d $B/run-20261003-120000 ]"
check "leaves directories it did not create" "[ -d $B/notes ] && [ -d $B/run-abc ]"

rm -rf "$B"; for i in 1 2 3 4 5; do mkrun "run-2026102${i}-080000" 3; done
one=$(du -sm "$B/run-20261021-080000" | cut -f1)       # du rounds up: a 3 MB run counts as ~4 MB
BAG_DIR="$B" BAG_KEEP_RUNS=10 BAG_MAX_TOTAL_MB=$((2 * one + 1)) BAG_MIN_FREE_MB=0 bash "$HERE/record_bag.sh" --prune >/dev/null
check "total size cap keeps the newest runs that fit" \
  "[ \$(ls -d $B/run-* | wc -l) -eq 2 ] && [ -d $B/run-20261025-080000 ] && [ -d $B/run-20261024-080000 ]"

BAG_DIR="$B" BAG_KEEP_RUNS=10 BAG_MAX_TOTAL_MB=1000 BAG_MIN_FREE_MB=999999999 bash "$HERE/record_bag.sh" --prune >/dev/null
check "low disk space deletes old runs" "[ -z \"\$(ls -A $B | grep '^run-')\" ]"

out=$(BAG_DIR=/ bash "$HERE/record_bag.sh" --prune 2>&1); rc=$?
check "refuses a dangerous BAG_DIR" "[ $rc -eq 2 ] && echo '$out' | grep -q refusing"

topics=$(TOF_LAYOUT='-,rear:-0.16:0:180, left:0:0.12:90' bash "$HERE/record_bag.sh" --topics)
check "records the speed limit and every fitted ToF, no ESP32 ultrasonics" \
  "echo '$topics' | grep -qx /speed_limit && echo '$topics' | grep -qx /range/tof_rear && echo '$topics' | grep -qx /range/tof_left \
   && ! echo '$topics' | grep -q '/range/BL'"
check "no TOF_LAYOUT: no ToF topics" "! TOF_LAYOUT= bash '$HERE/record_bag.sh' --topics | grep -q tof_"

echo "$fails failure(s)"
[ "$fails" -eq 0 ]
