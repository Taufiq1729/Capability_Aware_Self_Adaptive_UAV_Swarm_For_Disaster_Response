#!/usr/bin/env python3
"""
SAFE-SWARM V6.3 Multi-Vehicle Live PX4 SITL Suite:
  - Section 7: Revalidate 3-UAV Isolation (Heartbeat A-E, XRCE disconnect/reconnect,
    Command Isolation, Stationary Relay, plus Missing-Telemetry Cross-UAV Isolation)
  - Section 8 (3-UAV): Corrected 1,000-Cycle Fleet Latency Benchmark
"""
import json
import math
import resource
import subprocess
import sys
import time
import tracemalloc
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy, HistoryPolicy
from px4_msgs.msg import (
    BatteryStatus,
    SensorCombined,
    SensorGps,
    VehicleCommand,
    VehicleCommandAck,
    VehicleOdometry,
    VehicleStatus,
)

sys.path.insert(0, "/opt/safe_swarm/simulation-service")
from app.hardware.ros2_px4_bridge import PX4MultiVehicleCoordinator

PX4_QOS = QoSProfile(
    reliability=ReliabilityPolicy.BEST_EFFORT,
    durability=DurabilityPolicy.VOLATILE,
    history=HistoryPolicy.KEEP_LAST,
    depth=5,
)

EVIDENCE_DIR = Path("/opt/safe_swarm/simulation-service/app/experiments/outputs/v63_runtime_evidence")
NAV_ENUM_NAMES = {getattr(VehicleStatus, n): n for n in dir(VehicleStatus) if n.startswith("NAVIGATION_STATE_")}


def _stats(vals: List[float]) -> Dict[str, float]:
    if not vals:
        return {"mean": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0, "count": 0}
    arr = np.asarray(vals, dtype=np.float64)
    return {
        "mean": round(float(np.mean(arr)), 4),
        "p50": round(float(np.percentile(arr, 50)), 4),
        "p95": round(float(np.percentile(arr, 95)), 4),
        "p99": round(float(np.percentile(arr, 99)), 4),
        "max": round(float(np.max(arr)), 4),
        "count": int(len(arr)),
    }


class MultiNode(Node):
    def __init__(self, drone_id: str, sysid: int, ns: str):
        super().__init__(f"v63_multi_{ns}")
        self.drone_id, self.sysid, self.ns = drone_id, sysid, ns
        self.latest: Dict[str, Any] = {}
        self.last_msg_mono = 0.0
        self.acks: List[Dict[str, Any]] = []
        self.create_subscription(VehicleStatus, f"/{ns}/fmu/out/vehicle_status", self._cb_status, PX4_QOS)
        self.create_subscription(VehicleOdometry, f"/{ns}/fmu/out/vehicle_odometry", self._cb_odom, PX4_QOS)
        self.create_subscription(BatteryStatus, f"/{ns}/fmu/out/battery_status", self._cb_bat, PX4_QOS)
        self.create_subscription(SensorCombined, f"/{ns}/fmu/out/sensor_combined", self._cb_imu, PX4_QOS)
        self.create_subscription(SensorGps, f"/{ns}/fmu/out/vehicle_gps_position", self._cb_gps, PX4_QOS)
        self.create_subscription(VehicleCommandAck, f"/{ns}/fmu/out/vehicle_command_ack", self._cb_ack, PX4_QOS)
        self.cmd_pub = self.create_publisher(VehicleCommand, f"/{ns}/fmu/in/vehicle_command", PX4_QOS)

    def _cb_status(self, msg: VehicleStatus) -> None:
        nav_i = int(msg.nav_state)
        self.latest["vehicle_status"] = {
            "system_id": int(msg.system_id),
            "arming_state": int(msg.arming_state),
            "nav_state": nav_i,
            "nav_label": NAV_ENUM_NAMES.get(nav_i, f"NAV_{nav_i}"),
            "rc_override": False,
        }
        self.latest["timestamp_sec"] = time.time()
        self.last_msg_mono = time.monotonic()

    def _cb_odom(self, msg: VehicleOdometry) -> None:
        self.latest["vehicle_odometry"] = {
            "position": [float(msg.position[0]), float(msg.position[1]), float(msg.position[2])],
            "velocity": [float(msg.velocity[0]), float(msg.velocity[1]), float(msg.velocity[2])],
        }

    def _cb_bat(self, msg: BatteryStatus) -> None:
        self.latest["battery_status"] = {
            "remaining": float(msg.remaining),
            "voltage_v": float(msg.voltage_v),
            "temperature": float(msg.temperature) if math.isfinite(float(msg.temperature)) else 28.0,
        }

    def _cb_imu(self, msg: SensorCombined) -> None:
        self.latest["sensor_combined"] = {
            "accelerometer_m_s2": [float(msg.accelerometer_m_s2[0]), float(msg.accelerometer_m_s2[1]), float(msg.accelerometer_m_s2[2])],
        }

    def _cb_gps(self, msg: SensorGps) -> None:
        self.latest["vehicle_gps_position"] = {"hdop": float(msg.hdop), "fix_type": int(msg.fix_type)}

    def _cb_ack(self, msg: VehicleCommandAck) -> None:
        self.acks.append({"command": int(msg.command), "result": int(msg.result)})

    def send_cmd(self, command: int, target_sys: int) -> None:
        msg = VehicleCommand()
        msg.timestamp = int(time.time() * 1e6)
        msg.command, msg.target_system, msg.target_component = int(command), int(target_sys), 1
        msg.source_system, msg.source_component, msg.from_external = 255, 1, True
        self.cmd_pub.publish(msg)


def _spin_all(nodes: List[MultiNode], duration_s: float = 0.4) -> None:
    t0 = time.perf_counter()
    while (time.perf_counter() - t0) < duration_s:
        for n in nodes:
            rclpy.spin_once(n, timeout_sec=0.02)


def main() -> None:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    nodes = [MultiNode("UAV-1", 1, "uav_1"), MultiNode("UAV-2", 2, "uav_2"), MultiNode("UAV-3", 3, "uav_3")]
    t0 = time.perf_counter()
    while (time.perf_counter() - t0) < 30.0:
        for n in nodes:
            rclpy.spin_once(n, timeout_sec=0.05)
        if all("vehicle_status" in n.latest and "vehicle_odometry" in n.latest for n in nodes):
            break

    coord = PX4MultiVehicleCoordinator(num_vehicles=3, sitl_test_profile=True)
    nav_targets = {n.drone_id: {"target_x": 0.0, "target_y": 0.0, "target_z": 7.0} for n in nodes}

    def _snap(override_ts: Dict[str, float] = None) -> Dict[str, Dict[str, Any]]:
        now = time.time()
        return {
            n.drone_id: {**json.loads(json.dumps(n.latest)), "timestamp_sec": override_ts[n.drone_id] if (override_ts and n.drone_id in override_ts) else now}
            for n in nodes
        }

    # 1. Missing-telemetry cross-UAV isolation (drop UAV-2 battery & GPS, verify UAV-1 & UAV-3 unaffected)
    b_drop = _snap()
    b_drop["UAV-2"]["battery_status"] = {}
    b_drop["UAV-2"]["vehicle_gps_position"] = {}
    res_drop = coord.step_fleet(b_drop, nav_targets)
    missing_isolation = {
        did: {
            "connection": v["connection_status"],
            "role": v["role"],
            "c_Localization": round(v["capabilities"]["c_Localization"], 3),
        }
        for did, v in res_drop["vehicles"].items()
    }

    # 2. Heartbeat & XRCE isolation (Tests A-E)
    _spin_all(nodes, 0.3)
    now_b = time.time()
    res_b = coord.step_fleet(_snap({"UAV-2": now_b - 3.5}), nav_targets, now_sec=now_b)
    subprocess.run(["/opt/PX4-Autopilot/build/px4_sitl_default/bin/px4-uxrce_dds_client", "--instance", "0", "stop"], check=False, capture_output=True)
    _spin_all(nodes, 2.2)
    mono_d = time.monotonic()
    ages_d = {n.drone_id: round(mono_d - n.last_msg_mono, 3) for n in nodes}
    subprocess.run(["/opt/PX4-Autopilot/build/px4_sitl_default/bin/px4-uxrce_dds_client", "--instance", "0", "start", "-t", "udp", "-p", "8888", "-n", "uav_1"], check=False, capture_output=True)
    t_rec = time.perf_counter()
    while (time.perf_counter() - t_rec) < 12.0:
        _spin_all(nodes, 0.25)
        if (time.monotonic() - nodes[0].last_msg_mono) < 0.5:
            break
    mono_e = time.monotonic()
    ages_e = {n.drone_id: round(mono_e - n.last_msg_mono, 3) for n in nodes}

    # 3. Command isolation (/uav_1..3 + wrong sysid/ns + duplicate)
    cmd_iso = {}
    for target_node in nodes:
        for n in nodes:
            n.acks.clear()
        target_node.send_cmd(VehicleCommand.VEHICLE_CMD_NAV_RETURN_TO_LAUNCH, target_sys=target_node.sysid)
        _spin_all(nodes, 0.8)
        cmd_iso[target_node.drone_id] = {
            "target_acks": len(target_node.acks),
            "target_nav": target_node.latest["vehicle_status"]["nav_label"],
            "other_acks": {n.drone_id: len(n.acks) for n in nodes if n is not target_node},
        }
    nodes[0].acks.clear()
    nodes[0].send_cmd(VehicleCommand.VEHICLE_CMD_NAV_RETURN_TO_LAUNCH, target_sys=99)
    _spin_all(nodes, 0.5)
    cmd_iso["wrong_sysid_99_acks"] = len(nodes[0].acks)

    # 4. Stationary relay check under localization loss
    rb = coord.bridges["UAV-2"]
    rb.clear_sitl_faults()
    rb.safety_guard.state = rb.safety_guard.state.__class__.ARMED
    rb.safety_guard._last_cmd_ts = 0.0
    rb.inject_sitl_fault("gps", 0.90)
    t_rel = time.time() + 10.0
    tel_rel = rb.ingest_px4_bundle(_snap()["UAV-2"], now_sec=t_rel)
    cap_rel = rb.capability_estimator.estimate(tel_rel, rb.fault_diagnoser.assess_fault(tel_rel, rb.anomaly_detector.process(tel_rel)))["capability_vector"]
    g_rel = rb.safety_guard.validate_and_clamp({"target_x": 20.0, "target_y": 10.0, "target_z": 7.0, "c_Localization": cap_rel["c_Localization"], "relay_mode": "STATIONARY_RELAY"}, tel_rel, "Communication relay", now_sec=t_rel)
    rb.clear_sitl_faults()

    # 5. Corrected 1,000-cycle 3-UAV fleet latency benchmark
    tracemalloc.start()
    t_cpu0 = time.process_time()
    fleet_ms = []
    for c in range(1000):
        if c % 100 == 0:
            for n in nodes:
                rclpy.spin_once(n, timeout_sec=0.001)
        tf0 = time.perf_counter()
        coord.step_fleet(_snap(), nav_targets)
        fleet_ms.append((time.perf_counter() - tf0) * 1000.0)
    cpu_s = time.process_time() - t_cpu0
    _, peak_b = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    report = {
        "missing_telemetry_isolation": missing_isolation,
        "heartbeat_uav2_stale": {d: v["connection_status"] for d, v in res_b["vehicles"].items()},
        "xrce_stop_uav1_ages_sec": ages_d,
        "xrce_reconnect_uav1_ages_sec": ages_e,
        "command_isolation": cmd_iso,
        "stationary_relay_check": {"command": g_rel.get("command"), "reason": g_rel.get("reason")},
        "fleet_1000_cycles": {
            "control_cycles_executed": 1000,
            "control_deadline_misses_100ms": int(sum(1 for x in fleet_ms if x > 100.0)),
            "latency_ms": _stats(fleet_ms),
            "cpu_pct": round((cpu_s / max(1e-6, sum(fleet_ms) / 1000.0)) * 100.0, 2),
            "peak_alloc_kb": round(peak_b / 1024.0, 2),
            "max_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2),
        },
    }
    (EVIDENCE_DIR / "v63_multi_vehicle_report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps({
        "hb_uav2_stale": report["heartbeat_uav2_stale"],
        "xrce_ages_stop": ages_d,
        "xrce_ages_rec": ages_e,
        "fleet_p99_ms": report["fleet_1000_cycles"]["latency_ms"]["p99"],
        "fleet_misses": report["fleet_1000_cycles"]["control_deadline_misses_100ms"],
    }, indent=2))
    for n in nodes:
        n.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
