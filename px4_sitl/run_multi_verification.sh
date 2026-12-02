#!/usr/bin/env bash
set -e
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
export ROS_LOCALHOST_ONLY=0
source /opt/ros/humble/setup.bash
source /opt/ros2_ws/install/setup.bash

EV="/opt/safe_swarm/simulation-service/app/experiments/outputs/v6_runtime_evidence"
mkdir -p "$EV"

MicroXRCEAgent udp4 -p 8888 > "$EV/xrce_agent_multi.log" 2>&1 &
AGENT_PID=$!

PIDS=()
cleanup() {
  for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null || true; done
  kill "$AGENT_PID" 2>/dev/null || true
  pkill -f "px4" 2>/dev/null || true
  pkill -f "gz" 2>/dev/null || true
}
trap cleanup EXIT

cd /opt/PX4-Autopilot
HEADLESS=1 PX4_SYS_AUTOSTART=4001 PX4_SIM_MODEL=gz_x500 PX4_GZ_MODEL_POSE="0,0,0,0,0,0" PX4_UXRCE_DDS_NS="uav_1" ./build/px4_sitl_default/bin/px4 -i 0 > "$EV/px4_uav1.log" 2>&1 &
PIDS+=($!)
sleep 12

HEADLESS=1 PX4_SYS_AUTOSTART=4001 PX4_SIM_MODEL=gz_x500 PX4_GZ_MODEL_POSE="0,3,0,0,0,0" PX4_UXRCE_DDS_NS="uav_2" ./build/px4_sitl_default/bin/px4 -i 1 > "$EV/px4_uav2.log" 2>&1 &
PIDS+=($!)
sleep 4

HEADLESS=1 PX4_SYS_AUTOSTART=4001 PX4_SIM_MODEL=gz_x500 PX4_GZ_MODEL_POSE="0,6,0,0,0,0" PX4_UXRCE_DDS_NS="uav_3" ./build/px4_sitl_default/bin/px4 -i 2 > "$EV/px4_uav3.log" 2>&1 &
PIDS+=($!)

for t in $(seq 1 45); do
  TL=$(ros2 topic list 2>/dev/null || true)
  if echo "$TL" | grep -q '/uav_1/fmu/out/vehicle_status' && echo "$TL" | grep -q '/uav_2/fmu/out/vehicle_status' && echo "$TL" | grep -q '/uav_3/fmu/out/vehicle_status'; then
    echo "All 3 UAV namespaces active at t=${t}s"
    break
  fi
  sleep 1
done

ros2 topic list | grep -E '/uav_[123]/fmu/out/(vehicle_status|vehicle_odometry|battery_status)' | tee "$EV/ros2_multi_topics.txt"
python3 /opt/sitl_host/sitl_live_runner.py multi
