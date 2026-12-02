#!/usr/bin/env bash
set -e
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
export ROS_LOCALHOST_ONLY=0
source /opt/ros/humble/setup.bash
source /opt/ros2_ws/install/setup.bash

EV="/opt/safe_swarm/simulation-service/app/experiments/outputs/v61_runtime_evidence"
mkdir -p "$EV"

MicroXRCEAgent udp4 -p 8888 > "$EV/xrce_agent_v61_single.log" 2>&1 &
AGENT_PID=$!

cd /opt/PX4-Autopilot
HEADLESS=1 make px4_sitl gz_x500 > "$EV/px4_v61_single.log" 2>&1 &
PX4_PID=$!

cleanup() {
  kill "$PX4_PID" "$AGENT_PID" 2>/dev/null || true
  pkill -f "px4" 2>/dev/null || true
  pkill -f "gz" 2>/dev/null || true
}
trap cleanup EXIT

for i in $(seq 1 45); do
  if ros2 topic list 2>/dev/null | grep -q '/fmu/out/vehicle_status'; then
    echo "PX4 topic ready at t=${i}s"
    break
  fi
  sleep 1
done

python3 /opt/sitl_host/v61_live_suite.py single
