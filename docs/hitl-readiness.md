# SAFE-SWARM V6 — PX4 SITL Compatibility & HITL Readiness Guide

> **Validation Status**:
> - **Software Simulation**: Verified (`48/48` tests, 15-seed benchmarks).
> - **PX4 SITL**: Docker/Gazebo/ROS 2 Humble/uXRCE-DDS setup and isolated `PX4ROS2VehicleBridge` implemented (`px4_sitl/` + `app/hardware/ros2_px4_bridge.py`). Live container execution requires starting Docker Desktop with >=15 GB free space (host `C:` currently has `11.38 GB` free; relocate Docker WSL data to `D:` before building).
> - **PX4 HITL & Physical Flight**: **Not performed**. Hardware interfaces are readiness specifications only.

## 1. Official PX4 / ROS 2 Compatibility Matrix
| Component | Verified Compatible Version | Notes |
| :--- | :--- | :--- |
| **OS** | Ubuntu 22.04 LTS (Jammy) | Native tier-1 OS for ROS 2 Humble |
| **ROS 2** | Humble Hawksbill (`ros-humble-ros-base`) | `ROS_LOCALHOST_ONLY=1`, `rmw_cyclonedds_cpp` |
| **PX4 Firmware** | `v1.15.2` (`make px4_sitl gz_x500`) | Uses `uxrce_dds_client` |
| **`px4_msgs`** | `release/1.15` | Must match PX4 uORB message definitions |
| **Micro XRCE-DDS Agent** | `v2.4.2` (`udp4 -p 8888`) | Bound to `127.0.0.1` loopback |
| **Simulator** | Gazebo Harmonic (`ros-humble-ros-gzharmonic`) | Multi-instance via `PX4_SYS_AUTOSTART=4001`, `PX4_UXRCE_DDS_NS=uav_i` |

## 2. End-to-End V6 Architecture
```text
Gazebo Harmonic (x500) -> PX4 SITL (v1.15.2) -> uXRCE-DDS (127.0.0.1:8888)
   -> ROS 2 / px4_msgs (BEST_EFFORT/VOLATILE) -> PX4ROS2VehicleBridge
   -> SwarmHealthTCN (18D) -> CapabilityEstimator (8D) -> SafetyConstrainedRoleSelector
   -> HardwareSafetyGuard (9-state FSM, 10 Hz, geofence, RC override) -> PX4 Offboard / RTL
```

## 3. HITL Hardware & Wiring Requirements (Future Physical Validation)
- **Flight Controller**: Pixhawk 6X / Pixhawk 6C running PX4 `v1.15.x` with `UXRCE_DDS_CFG` enabled on `TELEM2` (921600 baud) or USB-C (`/dev/ttyACM0`).
- **Companion Computer**: NVIDIA Jetson Orin Nano / Raspberry Pi 5 (Ubuntu 22.04 + ROS 2 Humble) connected via isolated UART (`TX/RX/GND` + `CTS/RTS`) or Ethernet-to-Pixhawk.
- **Power**: Regulated 5.1V 5A BEC for companion computer; separate 6S LiPo power module (`SMBus`/`I2C` `BATTERY_STATUS` telemetry).
- **10-Point Acceptance Checklist**: Defined programmatically in `app.hardware.px4_sitl_adapter.HITL_ACCEPTANCE_CHECKLIST`.
