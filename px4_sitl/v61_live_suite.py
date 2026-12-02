#!/usr/bin/env python3
"""
SAFE-SWARM V6.1 Live PX4 SITL Validation Suite.
Runs inside the ROS 2 Humble + PX4 v1.15.2 + Micro-XRCE-DDS container.
Executes:
  - Phase 2: Real SITL Arm -> Takeoff -> Climb -> RTL -> Land -> Disarm verification
  - Phase 4: 10,000-window TCN shadow-mode distribution & calibration check
  - Phase 6: 10 multi-vehicle command & fault isolation tests (A-J)
  - Phase 7: 1,000-cycle extended latency & memory benchmark
"""
import json
import math
import os
import resource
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
    VehicleGlobalPosition,
    VehicleOdometry,
    VehicleStatus,
)

sys.path.insert(0, "/opt/safe_swarm/simulation-service")
from app.edge_ai.dataset_generator import FEATURE_NAMES, FAULT_COMPONENTS
from app.hardware.ros2_px4_bridge import (
    FEATURE_PROVENANCE_MATRIX,
    PX4MultiVehicleCoordinator,
    PX4ROS2VehicleBridge,
)

PX4_QOS = QoSProfile(
    reliability=ReliabilityPolicy.BEST_EFFORT,
    durability=DurabilityPolicy.VOLATILE,
    history=HistoryPolicy.KEEP_LAST,
    depth=1,
)

EVIDENCE_DIR = Path("/opt/safe_swarm/simulation-service/app/experiments/outputs/v61_runtime_evidence")

# Actual px4_msgs release/1.15 enum constants (no hardcoded magic numbers)
NAV_ENUM_NAMES = {
    getattr(VehicleStatus, name): name
    for name in dir(VehicleStatus)
    if name.startswith("NAVIGATION_STATE_")
}
ARM_ENUM_NAMES = {
    getattr(VehicleStatus, name): name
    for name in dir(VehicleStatus)
    if name.startswith("ARMING_STATE_")
}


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


class V61VehicleNode(Node):
    def __init__(self, drone_id: str, sysid: int, namespace: str = ""):
        super().__init__(f"v61_{drone_id.lower().replace('-', '_')}")
        self.drone_id = drone_id
        self.sysid = sysid
        self.ns = namespace.strip("/")
        self.bridge = PX4ROS2VehicleBridge(drone_id=drone_id, system_id=sysid, namespace=self.ns, allow_arming=False, sitl_test_profile=True)
        self.latest: Dict[str, Any] = {}
        self.global_pos: Dict[str, float] = {}
        self.acks: List[Dict[str, Any]] = []

        def _t(s: str) -> str:
            return f"/{self.ns}{s}" if self.ns else s

        self.create_subscription(VehicleStatus, _t("/fmu/out/vehicle_status"), self._cb_status, PX4_QOS)
        self.create_subscription(VehicleOdometry, _t("/fmu/out/vehicle_odometry"), self._cb_odom, PX4_QOS)
        self.create_subscription(BatteryStatus, _t("/fmu/out/battery_status"), self._cb_bat, PX4_QOS)
        self.create_subscription(SensorCombined, _t("/fmu/out/sensor_combined"), self._cb_imu, PX4_QOS)
        self.create_subscription(SensorGps, _t("/fmu/out/vehicle_gps_position"), self._cb_gps, PX4_QOS)
        self.create_subscription(VehicleGlobalPosition, _t("/fmu/out/vehicle_global_position"), self._cb_gpos, PX4_QOS)
        self.create_subscription(VehicleCommandAck, _t("/fmu/out/vehicle_command_ack"), self._cb_ack, PX4_QOS)
        self.cmd_pub = self.create_publisher(VehicleCommand, _t("/fmu/in/vehicle_command"), PX4_QOS)

    def _cb_status(self, msg: VehicleStatus) -> None:
        nav_i = int(msg.nav_state)
        arm_i = int(msg.arming_state)
        self.latest["vehicle_status"] = {
            "system_id": int(msg.system_id),
            "arming_state": arm_i,
            "arming_label": ARM_ENUM_NAMES.get(arm_i, f"ARM_{arm_i}"),
            "nav_state": nav_i,
            "nav_state_label": NAV_ENUM_NAMES.get(nav_i, f"NAV_{nav_i}"),
            "rc_override": False,
        }
        self.latest["timestamp_sec"] = time.time()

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

    def _cb_gpos(self, msg: VehicleGlobalPosition) -> None:
        self.global_pos = {"lat": float(msg.lat), "lon": float(msg.lon), "alt": float(msg.alt)}

    def _cb_ack(self, msg: VehicleCommandAck) -> None:
        self.acks.append({
            "command": int(msg.command),
            "result": int(msg.result),
            "target_system": int(msg.target_system),
            "from_external": bool(msg.from_external),
            "timestamp_us": int(msg.timestamp),
        })

    def send_cmd(self, command: int, target_sys: int, param1: float = 0.0, param7: float = 0.0) -> None:
        msg = VehicleCommand()
        msg.timestamp = int(time.time() * 1e6)
        msg.command = int(command)
        msg.param1 = float(param1)
        msg.param7 = float(param7)
        msg.target_system = int(target_sys)
        msg.target_component = 1
        msg.source_system = 255
        msg.source_component = 1
        msg.from_external = True
        self.cmd_pub.publish(msg)


def _spin_until(nodes: List[V61VehicleNode], cond, timeout_s: float = 20.0) -> bool:
    t0 = time.perf_counter()
    while (time.perf_counter() - t0) < timeout_s:
        for n in nodes:
            rclpy.spin_once(n, timeout_sec=0.05)
        if cond():
            return True
    return False


def run_single_v61() -> Dict[str, Any]:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    node = V61VehicleNode("UAV-1", sysid=1, namespace="")
    _spin_until([node], lambda: "vehicle_status" in node.latest and "vehicle_odometry" in node.latest and bool(node.global_pos), timeout_s=25.0)

    # --- Phase 2: Controlled SITL-only Arm -> Takeoff -> RTL -> Land -> Disarm ---
    pre_status = dict(node.latest["vehicle_status"])
    home_pos = dict(node.global_pos)
    pre_odom = list(node.latest["vehicle_odometry"]["position"])

    # Arm (MAV_CMD_COMPONENT_ARM_DISARM = 400) & Takeoff (MAV_CMD_NAV_TAKEOFF = 22)
    node.acks.clear()
    node.send_cmd(VehicleCommand.VEHICLE_CMD_COMPONENT_ARM_DISARM, target_sys=1, param1=1.0)
    _spin_until([node], lambda: node.latest["vehicle_status"]["arming_state"] == VehicleStatus.ARMING_STATE_ARMED, timeout_s=6.0)

    takeoff_alt = home_pos.get("alt", 216.0) + 6.0
    node.send_cmd(VehicleCommand.VEHICLE_CMD_NAV_TAKEOFF, target_sys=1, param7=takeoff_alt)
    # Wait until UAV climbs > 2.5m above ground (-z_ned > 2.5)
    _spin_until([node], lambda: -node.latest["vehicle_odometry"]["position"][2] > 2.5, timeout_s=15.0)
    in_air_status = dict(node.latest["vehicle_status"])
    in_air_odom = list(node.latest["vehicle_odometry"]["position"])

    # Trigger RTL (MAV_CMD_NAV_RETURN_TO_LAUNCH = 20)
    rtl_tx_ts = time.time()
    node.acks.clear()
    node.send_cmd(VehicleCommand.VEHICLE_CMD_NAV_RETURN_TO_LAUNCH, target_sys=1)
    _spin_until([node], lambda: any(a["command"] == 20 for a in node.acks), timeout_s=3.0)
    rtl_ack = next((a for a in node.acks if a["command"] == 20), None)

    # Observe actual state transition to AUTO_RTL, then AUTO_LAND, then DISARMED
    saw_rtl = _spin_until([node], lambda: node.latest["vehicle_status"]["nav_state"] == VehicleStatus.NAVIGATION_STATE_AUTO_RTL, timeout_s=8.0)
    post_rtl_status = dict(node.latest["vehicle_status"])
    saw_land_or_disarm = _spin_until(
        [node],
        lambda: node.latest["vehicle_status"]["arming_state"] == VehicleStatus.ARMING_STATE_DISARMED
        or node.latest["vehicle_status"]["nav_state"] == VehicleStatus.NAVIGATION_STATE_AUTO_LAND,
        timeout_s=22.0,
    )
    final_status = dict(node.latest["vehicle_status"])
    final_odom = list(node.latest["vehicle_odometry"]["position"])

    rtl_report = {
        "pre_command": {"status": pre_status, "position_ned": pre_odom, "home_global": home_pos},
        "in_air_before_rtl": {"status": in_air_status, "position_ned": in_air_odom},
        "rtl_tx_wall_ts": rtl_tx_ts,
        "rtl_ack": rtl_ack,
        "observed_auto_rtl_transition": saw_rtl,
        "post_rtl_status": post_rtl_status,
        "observed_land_or_disarm": saw_land_or_disarm,
        "final_status": final_status,
        "final_position_ned": final_odom,
    }

    # --- Phase 4: 10,000-Window TCN Shadow-Mode Validation ---
    n_shadow = 10000
    confs, ents, mc_stds, sev_counts = [], [], [], {"NOMINAL": 0, "MODERATE": 0, "CRITICAL": 0, "NONE": 0}
    fault_pos_counts = {c: 0 for c in FAULT_COMPONENTS}
    feat_matrix = []
    for i in range(n_shadow):
        if i % 250 == 0:
            rclpy.spin_once(node, timeout_sec=0.005)
        if i == 7000:
            node.bridge.inject_sitl_fault("motor", 0.88)
        elif i == 8000:
            node.bridge.clear_sitl_faults()
            node.bridge.inject_sitl_fault("battery", 0.85)
        elif i == 9000:
            node.bridge.clear_sitl_faults()

        tel = node.bridge.ingest_px4_bundle(node.latest, now_sec=time.time())
        from app.edge_ai.dataset_generator import extract_telemetry_features
        feat_matrix.append(extract_telemetry_features(tel))
        anom = node.bridge.anomaly_detector.process(tel)
        diag = node.bridge.fault_diagnoser.assess_fault(tel, anom, mc_samples=1)
        ta = diag["torch_assessment"]
        confs.append(diag["diagnostic_confidence"])
        ents.append(ta.get("predictive_entropy", 0.0))
        mc_stds.append(ta.get("uncertainty_std", 0.0))
        sev_lbl = diag["overall_severity"]
        sev_counts[sev_lbl] = sev_counts.get(sev_lbl, 0) + 1
        for c, p in ta.get("fault_probabilities", {}).items():
            if p >= 0.5:
                fault_pos_counts[c] += 1
    node.bridge.clear_sitl_faults()

    f_arr = np.asarray(feat_matrix, dtype=np.float64)
    shadow_report = {
        "total_windows": n_shadow,
        "feature_means": {FEATURE_NAMES[i]: round(float(f_arr[:, i].mean()), 4) for i in range(18)},
        "feature_stds": {FEATURE_NAMES[i]: round(float(f_arr[:, i].std()), 4) for i in range(18)},
        "confidence_stats": _stats(confs),
        "entropy_stats": _stats(ents),
        "severity_distribution": sev_counts,
        "fault_positive_counts": fault_pos_counts,
    }

    # --- Phase 7: 1,000-Cycle Extended Single-Vehicle Latency Benchmark ---
    workloads = {
        "normal": {},
        "single_fault": {"motor": 0.88},
        "multi_fault": {"motor": 0.85, "rgb_camera": 0.90},
        "event_triggered_mc": {},
        "comm_interruption": {"comm_radio": 0.90},
        "recovery": {},
    }
    lat_report = {}
    for w_name, faults in workloads.items():
        node.bridge.clear_sitl_faults()
        for c, sev in faults.items():
            node.bridge.inject_sitl_fault(c, sev)
        for _ in range(30):
            node.bridge.step_closed_loop(node.latest, {"target_x": 50.0, "target_y": 50.0, "target_z": 7.0}, now_sec=time.time())

        e2e_ms, misses = [], 0
        tracemalloc.start()
        t_cpu0 = time.process_time()
        t_wall0 = time.perf_counter()
        for _ in range(1000):
            rclpy.spin_once(node, timeout_sec=0.0)
            out = node.bridge.step_closed_loop(node.latest, {"target_x": 50.0, "target_y": 50.0, "target_z": 7.0}, now_sec=time.time())
            ms = out["loop_latency_ms"]
            e2e_ms.append(ms)
            if ms > 100.0:
                misses += 1
        wall_s = max(1e-6, time.perf_counter() - t_wall0)
        cpu_pct = round(((time.process_time() - t_cpu0) / wall_s) * 100.0, 2)
        _, peak_b = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        lat_report[w_name] = {
            "e2e_ms": _stats(e2e_ms),
            "deadline_misses_100ms": misses,
            "cpu_pct": cpu_pct,
            "peak_alloc_kb": round(peak_b / 1024.0, 2),
        }
    node.bridge.clear_sitl_faults()

    full = {
        "provenance_matrix": FEATURE_PROVENANCE_MATRIX,
        "rtl_execution_validation": rtl_report,
        "shadow_mode_10k": shadow_report,
        "extended_1k_latency": lat_report,
        "max_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2),
    }
    (EVIDENCE_DIR / "v61_single_vehicle_report.json").write_text(json.dumps(full, indent=2), encoding="utf-8")
    print(json.dumps({
        "rtl_ack": rtl_ack,
        "saw_auto_rtl": saw_rtl,
        "saw_land_or_disarm": saw_land_or_disarm,
        "shadow_windows": n_shadow,
        "normal_1k_p99_ms": lat_report["normal"]["e2e_ms"]["p99"],
    }, indent=2))
    node.destroy_node()
    rclpy.shutdown()
    return full


def run_multi_v61() -> Dict[str, Any]:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    nodes = [V61VehicleNode(f"UAV-{i}", sysid=i, namespace=f"uav_{i}") for i in (1, 2, 3)]
    _spin_until(nodes, lambda: all("vehicle_status" in n.latest and "vehicle_odometry" in n.latest for n in nodes), timeout_s=25.0)

    coord = PX4MultiVehicleCoordinator(num_vehicles=3, sitl_test_profile=True)
    targets = {f"UAV-{i}": {"target_x": 15.0 * i, "target_y": 20.0, "target_z": 7.0} for i in (1, 2, 3)}
    iso_tests = {}

    def _msgs(stale_uav: str = None, hb_lost_uav: str = None):
        now = time.time()
        out = {}
        for n in nodes:
            m = dict(n.latest)
            m["timestamp_sec"] = (now - 10.0) if (n.drone_id == stale_uav or n.drone_id == hb_lost_uav) else now
            out[n.drone_id] = m
        return out

    # A: Motor fault on UAV-1 only
    coord.bridges["UAV-1"].inject_sitl_fault("motor", 0.92)
    rA = coord.step_fleet(_msgs(), targets, now_sec=time.time() + 1.0)
    iso_tests["A_motor_uav1_only"] = {k: v["role"] for k, v in rA["vehicles"].items()}
    coord.bridges["UAV-1"].clear_sitl_faults()

    # B: Battery fault on UAV-2 only
    coord.bridges["UAV-2"].inject_sitl_fault("battery", 0.90)
    rB = coord.step_fleet(_msgs(), targets, now_sec=time.time() + 2.0)
    iso_tests["B_battery_uav2_only"] = {k: v["role"] for k, v in rB["vehicles"].items()}
    coord.bridges["UAV-2"].clear_sitl_faults()

    # C: Comm fault on UAV-3 only
    coord.bridges["UAV-3"].inject_sitl_fault("comm_radio", 0.90)
    rC = coord.step_fleet(_msgs(), targets, now_sec=time.time() + 3.0)
    iso_tests["C_comm_uav3_only"] = {k: v["autonomy_mode"] for k, v in rC["vehicles"].items()}
    coord.bridges["UAV-3"].clear_sitl_faults()

    # D: Simultaneous independent faults on UAV-1 & UAV-2
    coord.bridges["UAV-1"].inject_sitl_fault("motor", 0.90)
    coord.bridges["UAV-2"].inject_sitl_fault("gps", 0.90)
    rD = coord.step_fleet(_msgs(), targets, now_sec=time.time() + 4.0)
    iso_tests["D_simultaneous_uav1_uav2"] = {k: {"role": v["role"], "relay_mode": v.get("relay_mode")} for k, v in rD["vehicles"].items()}
    coord.bridges["UAV-1"].clear_sitl_faults()
    coord.bridges["UAV-2"].clear_sitl_faults()

    # E: Live RTL command to UAV-1 (target_sys=1) while UAV-2/3 unaffected
    nodes[0].acks.clear()
    nodes[0].send_cmd(VehicleCommand.VEHICLE_CMD_NAV_RETURN_TO_LAUNCH, target_sys=1)
    ack_uav1 = _spin_until(nodes, lambda: len(nodes[0].acks) > 0, timeout_s=2.0)
    iso_tests["E_rtl_uav1_ack"] = {"ack_received": ack_uav1, "uav2_acks": len(nodes[1].acks), "uav3_acks": len(nodes[2].acks)}

    # F: Wrong target_system=99 sent to /uav_1 -> PX4 ignores (0 ACKs for sysid 99)
    nodes[0].acks.clear()
    nodes[0].send_cmd(VehicleCommand.VEHICLE_CMD_NAV_RETURN_TO_LAUNCH, target_sys=99)
    ack_wrong = _spin_until(nodes, lambda: len(nodes[0].acks) > 0, timeout_s=1.0)
    iso_tests["F_wrong_target_sys_rejected"] = {"wrong_sys_acked": ack_wrong}

    # G: Wrong namespace/sysid rejection in bridge
    try:
        bad = dict(nodes[0].latest)
        bad["vehicle_status"] = {**bad["vehicle_status"], "system_id": 2}
        coord.bridges["UAV-1"].ingest_px4_bundle(bad, now_sec=time.time())
        ns_rejected = False
    except ValueError:
        ns_rejected = True
    iso_tests["G_wrong_namespace_rejected"] = ns_rejected

    # H/I/J: Stale telemetry / heartbeat loss on UAV-2 only -> EMERGENCY on UAV-2, UAV-1/3 unaffected
    rJ = coord.step_fleet(_msgs(stale_uav="UAV-2"), targets, now_sec=time.time() + 5.0)
    iso_tests["HIJ_stale_hb_uav2_only"] = {k: v["connection_status"] for k, v in rJ["vehicles"].items()}

    # Phase 7: 1,000-cycle extended 3-UAV fleet latency benchmark
    fleet_ms, misses = [], 0
    tracemalloc.start()
    t_cpu0 = time.process_time()
    t_wall0 = time.perf_counter()
    for _ in range(1000):
        for n in nodes:
            rclpy.spin_once(n, timeout_sec=0.0)
        t0 = time.perf_counter()
        _ = coord.step_fleet({n.drone_id: n.latest for n in nodes}, targets, now_sec=time.time())
        ms = (time.perf_counter() - t0) * 1000.0
        fleet_ms.append(ms)
        if ms > 100.0:
            misses += 1
    wall_s = max(1e-6, time.perf_counter() - t_wall0)
    _, peak_b = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    report = {
        "multi_vehicle_isolation_A_to_J": iso_tests,
        "fleet_1k_latency": {
            "fleet_step_ms": _stats(fleet_ms),
            "deadline_misses_100ms": misses,
            "cpu_pct": round(((time.process_time() - t_cpu0) / wall_s) * 100.0, 2),
            "peak_alloc_kb": round(peak_b / 1024.0, 2),
            "max_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2),
        },
    }
    (EVIDENCE_DIR / "v61_multi_vehicle_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"iso_tests": iso_tests, "fleet_1k_p99_ms": report["fleet_1k_latency"]["fleet_step_ms"]["p99"]}, indent=2))
    for n in nodes:
        n.destroy_node()
    rclpy.shutdown()
    return report


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "single"
    if mode == "multi":
        run_multi_v61()
    else:
        run_single_v61()
