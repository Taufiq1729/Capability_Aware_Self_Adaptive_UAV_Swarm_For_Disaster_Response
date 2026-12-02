#!/usr/bin/env bash
set -euo pipefail

source /opt/ros/humble/setup.bash
source /opt/ros2_ws/install/setup.bash

# Start Micro-XRCE-DDS Agent on isolated loopback UDP port 8888
MicroXRCEAgent udp4 -p 8888 &
AGENT_PID=$!

cleanup() {
  kill "$AGENT_PID" 2>/dev/null || true
}
trap cleanup EXIT

cd /opt/PX4-Autopilot
HEADLESS=${HEADLESS:-1} make px4_sitl gz_x500
