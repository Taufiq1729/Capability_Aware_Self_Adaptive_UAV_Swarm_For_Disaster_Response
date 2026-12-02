#!/usr/bin/env bash
set -e
export RMW_IMPLEMENTATION=rmw_cyclonedds_cpp
export ROS_LOCALHOST_ONLY=0
source /opt/ros/humble/setup.bash
source /opt/ros2_ws/install/setup.bash

EV="/opt/safe_swarm/simulation-service/app/experiments/outputs/v6_runtime_evidence"
mkdir -p "$EV"

echo "=== VERSIONS ===" | tee "$EV/versions.txt"
cat /etc/os-release | grep PRETTY_NAME | tee -a "$EV/versions.txt"
echo "px4_autopilot: $(git -C /opt/PX4-Autopilot describe --tags)" | tee -a "$EV/versions.txt"
echo "px4_msgs: $(git -C /opt/ros2_ws/src/px4_msgs branch --show-current)" | tee -a "$EV/versions.txt"
gz sim --version | head -n 1 | tee -a "$EV/versions.txt"
python3 -c "import torch, numpy; print('torch:', torch.__version__, 'numpy:', numpy.__version__)" | tee -a "$EV/versions.txt"

echo "=== STARTING MICRO-XRCE-DDS AGENT + PX4 SITL (gz_x500) ==="
MicroXRCEAgent udp4 -p 8888 > "$EV/xrce_agent_single.log" 2>&1 &
AGENT_PID=$!

cd /opt/PX4-Autopilot
HEADLESS=1 make px4_sitl gz_x500 > "$EV/px4_single.log" 2>&1 &
PX4_PID=$!

cleanup() {
  kill "$PX4_PID" "$AGENT_PID" 2>/dev/null || true
  pkill -f "px4" 2>/dev/null || true
  pkill -f "gz" 2>/dev/null || true
}
trap cleanup EXIT

for i in $(seq 1 60); do
  if ros2 topic list 2>/dev/null | grep -q '/fmu/out/vehicle_status'; then
    echo "ROS 2 PX4 topic detected at t=${i}s"
    break
  fi
  sleep 1
done

echo "=== ROS2 NODE LIST ==="
ros2 node list | tee "$EV/ros2_nodes.txt"
echo "=== ROS2 TOPIC LIST ==="
ros2 topic list | tee "$EV/ros2_topics.txt"
echo "=== ROS2 TOPIC ECHO (/fmu/out/vehicle_status once) ==="
timeout 5 ros2 topic echo --once /fmu/out/vehicle_status | tee "$EV/vehicle_status_sample.txt" || true
echo "=== ROS2 TOPIC HZ (/fmu/out/vehicle_odometry 4s) ==="
timeout 4 ros2 topic hz /fmu/out/vehicle_odometry | tee "$EV/vehicle_odometry_hz.txt" || true

echo "=== RUNNING LIVE SAFE-SWARM TCN SHADOW + FAULTS + COMMAND ACK ==="
python3 /opt/sitl_host/sitl_live_runner.py single
