#!/usr/bin/env bash
set -euo pipefail

source /opt/ros/humble/setup.bash
source /opt/ros2_ws/install/setup.bash

MicroXRCEAgent udp4 -p 8888 &
AGENT_PID=$!

PIDS=()
cleanup() {
  for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null || true; done
  kill "$AGENT_PID" 2>/dev/null || true
}
trap cleanup EXIT

cd /opt/PX4-Autopilot
for i in 1 2 3; do
  PX4_SYS_AUTOSTART=4001 \
  PX4_GZ_MODEL_POSE="0,$(( (i - 1) * 3 )),0,0,0,0" \
  PX4_GZ_MODEL=x500 \
  PX4_UXRCE_DDS_NS="uav_${i}" \
  ./build/px4_sitl_default/bin/px4 -i "$i" &
  PIDS+=($!)
  sleep 2
done

wait
