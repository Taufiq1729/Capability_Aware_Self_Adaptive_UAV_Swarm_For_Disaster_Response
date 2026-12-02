#!/usr/bin/env python3
"""
Live PX4 SITL ROS 2 Runner for SAFE-SWARM V6.
Executes inside the ROS 2 Humble + PX4 v1.15.2 + Micro-XRCE-DDS container.
Subscribes to genuine /fmu/out/* topics via rclpy + px4_msgs, runs SwarmHealthTCN
in shadow mode, tests controlled fault injection, verifies bounded VehicleCommandAck,
and logs genuine live latencies and telemetry samples.
"""
import json
import math
import os
import resource
import sys
import time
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
from app.edge_ai.dataset_generator import FEATURE_NAMES
from app.edge_ai.torch_health_model import PyTorchHealthEvaluator
from app.hardware.ros2_px4_bridge import PX4ROS2VehicleBridge, PX4MultiVehicleCoordinator

PX4_QOS = QoSProfile(
    reliability=ReliabilityPolicy.BEST_EFFORT,
    durability=DurabilityPolicy.VOLATILE,
    history=HistoryPolicy.KEEP_LAST,
    depth=1,
)

EVIDENCE_DIR = Path("/opt/safe_swarm/simulation-service/app/experiments/outputs/v6_runtime_evidence")


def _stats(vals: List[float]) -> Dict[str, float]:
    if not vals:
        return {"mean": 0.0, "median": 0.0, "p95": 0.0, "p99": 0.0, "count": 0}
    arr = np.asarray(vals, dtype=np.float64)
    return {
        "mean": round(float(np.mean(arr)), 4),
        "median": round(float(np.median(arr)), 4),
        "p95": round(float(np.percentile(arr, 95)), 4),
        "p99": round(float(np.percentile(arr, 99)), 4),
        "count": int(len(arr)),
    }


class LivePX4VehicleListener(Node):
    def __init__(self, drone_id: str, sysid: int, namespace: str = "", sitl_test_profile: bool = False):
        node_name = f"safe_swarm_live_{drone_id.lower().replace('-', '_')}"
        super().__init__(node_name)
        self.drone_id = drone_id
        self.sysid = sysid
        self.ns = namespace.strip("/")
        self.bridge = PX4ROS2VehicleBridge(
            drone_id=drone_id,
            system_id=sysid,
            namespace=self.ns,
            allow_arming=False,
            sitl_test_profile=sitl_test_profile,
        )
        self.latest: Dict[str, Any] = {}
        self.rx_counts: Dict[str, int] = {}
        self.acks: List[Dict[str, Any]] = []
        self.rx_timestamps: List[float] = []

        def _t(suffix: str) -> str:
            return f"/{self.ns}{suffix}" if self.ns else suffix

        self.create_subscription(VehicleStatus, _t("/fmu/out/vehicle_status"), self._cb_status, PX4_QOS)
        self.create_subscription(VehicleOdometry, _t("/fmu/out/vehicle_odometry"), self._cb_odom, PX4_QOS)
        self.create_subscription(BatteryStatus, _t("/fmu/out/battery_status"), self._cb_bat, PX4_QOS)
        self.create_subscription(SensorCombined, _t("/fmu/out/sensor_combined"), self._cb_imu, PX4_QOS)
        self.create_subscription(SensorGps, _t("/fmu/out/vehicle_gps_position"), self._cb_gps, PX4_QOS)
        self.create_subscription(VehicleCommandAck, _t("/fmu/out/vehicle_command_ack"), self._cb_ack, PX4_QOS)
        self.cmd_pub = self.create_publisher(VehicleCommand, _t("/fmu/in/vehicle_command"), PX4_QOS)

    def _mark(self, key: str) -> None:
        self.rx_counts[key] = self.rx_counts.get(key, 0) + 1
        self.rx_timestamps.append(time.perf_counter())

    def _cb_status(self, msg: VehicleStatus) -> None:
        self._mark("vehicle_status")
        self.latest["vehicle_status"] = {
            "system_id": int(msg.system_id),
            "arming_state": int(msg.arming_state),
            "nav_state": int(msg.nav_state),
            "nav_state_label": f"NAV_{int(msg.nav_state)}",
            "rc_override": False,
        }
        self.latest["timestamp_sec"] = time.time()

    def _cb_odom(self, msg: VehicleOdometry) -> None:
        self._mark("vehicle_odometry")
        self.latest["vehicle_odometry"] = {
            "position": [float(msg.position[0]), float(msg.position[1]), float(msg.position[2])],
            "velocity": [float(msg.velocity[0]), float(msg.velocity[1]), float(msg.velocity[2])],
        }

    def _cb_bat(self, msg: BatteryStatus) -> None:
        self._mark("battery_status")
        self.latest["battery_status"] = {
            "remaining": float(msg.remaining),
            "voltage_v": float(msg.voltage_v),
            "temperature": float(msg.temperature) if math.isfinite(float(msg.temperature)) else 28.0,
        }

    def _cb_imu(self, msg: SensorCombined) -> None:
        self._mark("sensor_combined")
        self.latest["sensor_combined"] = {
            "accelerometer_m_s2": [float(msg.accelerometer_m_s2[0]), float(msg.accelerometer_m_s2[1]), float(msg.accelerometer_m_s2[2])],
        }

    def _cb_gps(self, msg: SensorGps) -> None:
        self._mark("vehicle_gps_position")
        self.latest["vehicle_gps_position"] = {
            "hdop": float(msg.hdop),
            "fix_type": int(msg.fix_type),
        }

    def _cb_ack(self, msg: VehicleCommandAck) -> None:
        self._mark("vehicle_command_ack")
        self.acks.append({
            "command": int(msg.command),
            "result": int(msg.result),
            "target_system": int(msg.target_system),
            "timestamp_us": int(msg.timestamp),
            "rx_wall_ts": time.time(),
        })

    def send_rtl_command(self) -> float:
        cmd = VehicleCommand()
        cmd.timestamp = int(time.time() * 1e6)
        cmd.command = 20  # MAV_CMD_NAV_RETURN_TO_LAUNCH
        cmd.target_system = self.sysid
        cmd.target_component = 1
        cmd.source_system = 255
        cmd.source_component = 1
        cmd.from_external = True
        t_tx = time.perf_counter()
        self.cmd_pub.publish(cmd)
        return t_tx


def run_single_vehicle_live(duration_sec: float = 20.0) -> Dict[str, Any]:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    node = LivePX4VehicleListener("UAV-1", sysid=1, namespace="", sitl_test_profile=True)

    # Wait up to 25s for real PX4 telemetry
    t_wait = time.perf_counter()
    while (time.perf_counter() - t_wait) < 25.0:
        rclpy.spin_once(node, timeout_sec=0.1)
        if "vehicle_status" in node.latest and "vehicle_odometry" in node.latest and "sensor_combined" in node.latest:
            break

    shadow_samples, loop_ms, tcn_ms, cap_ms, role_ms = [], [], [], [], []
    fault_reports = {}

    # Phase 7: Read-only shadow mode (35 steps @ ~4 Hz)
    for step in range(35):
        rclpy.spin_once(node, timeout_sec=0.2)
        if "vehicle_status" not in node.latest:
            continue
        t0 = time.perf_counter()
        tel = node.bridge.ingest_px4_bundle(node.latest, now_sec=time.time())
        t1 = time.perf_counter()
        anom = node.bridge.anomaly_detector.process(tel)
        diag = node.bridge.fault_diagnoser.assess_fault(tel, anom)
        t2 = time.perf_counter()
        cap = node.bridge.capability_estimator.estimate(tel, diag)["capability_vector"]
        t3 = time.perf_counter()
        role, _, _ = node.bridge.role_selector.select_best_role(
            node.bridge.current_role, cap, tel["battery"]["remaining_pct"], diagnostic_confidence=diag["diagnostic_confidence"], scan_outcome=diag
        )
        t4 = time.perf_counter()
        loop_ms.append((t4 - t0) * 1000.0)
        tcn_ms.append((t2 - t1) * 1000.0)
        cap_ms.append((t3 - t2) * 1000.0)
        role_ms.append((t4 - t3) * 1000.0)
        if step in (5, 20, 34):
            shadow_samples.append({
                "step": step,
                "px4_nav_state": node.bridge.px4_nav_state,
                "position_enu": dict(node.bridge.position_enu),
                "battery_pct": tel["battery"]["remaining_pct"],
                "tcn_confidence": diag["diagnostic_confidence"],
                "tcn_severity": diag["overall_severity"],
                "tcn_faults": diag.get("torch_assessment", {}).get("fault_probabilities", {}),
                "predictive_entropy": diag.get("torch_assessment", {}).get("predictive_entropy", 0.0),
                "uncertainty_std": diag.get("torch_assessment", {}).get("uncertainty_std", 0.0),
                "capabilities": cap,
                "shadow_role": role,
            })

    # Phase 8: Controlled fault injection scenarios on live PX4 telemetry
    scenarios = [
        ("healthy", {}),
        ("battery_degradation", {"battery": 0.88}),
        ("motor_vibration", {"motor": 0.88}),
        ("comm_interruption", {"comm_radio": 0.90}),
        ("localization_degradation", {"gps": 0.88}),
        ("simultaneous_motor_rgb", {"motor": 0.85, "rgb_camera": 0.90}),
    ]
    for name, faults in scenarios:
        node.bridge.clear_sitl_faults()
        for c, sev in faults.items():
            node.bridge.inject_sitl_fault(c, sev)
        out = None
        for _ in range(10):
            rclpy.spin_once(node, timeout_sec=0.1)
            out = node.bridge.step_closed_loop(node.latest, {"target_x": 50.0, "target_y": 50.0, "target_z": 7.0}, now_sec=time.time())
        fault_reports[name] = {
            "ground_truth_injected": faults,
            "tcn_fault_probs": out["predicted_faults"],
            "diagnostic_confidence": out["diagnostic_confidence"],
            "capabilities": out["capabilities"],
            "selected_role": out["role"],
            "autonomy_mode": out["autonomy_mode"],
            "safety_state": out["guard_result"]["state"],
            "px4_nav_state": out["px4_nav_state"],
        }
    node.bridge.clear_sitl_faults()

    # Phase 9: Bounded SITL Command & ACK Verification
    ack_lat_ms = []
    t_tx = node.send_rtl_command()
    t_wait_ack = time.perf_counter()
    while (time.perf_counter() - t_wait_ack) < 3.0 and not node.acks:
        rclpy.spin_once(node, timeout_sec=0.05)
    if node.acks:
        ack_lat_ms.append((time.perf_counter() - t_tx) * 1000.0)

    rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)
    report = {
        "rx_topic_counts": node.rx_counts,
        "shadow_samples": shadow_samples,
        "fault_injection_results": fault_reports,
        "command_acks": node.acks,
        "latency_ms": {
            "e2e_loop": _stats(loop_ms),
            "tcn_inference": _stats(tcn_ms),
            "capability_est": _stats(cap_ms),
            "role_selection": _stats(role_ms),
            "command_ack_ms": ack_lat_ms,
        },
        "max_rss_mb": rss_mb,
    }
    (EVIDENCE_DIR / "single_vehicle_live_sitl.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"rx_topic_counts": node.rx_counts, "acks": len(node.acks), "e2e_p99_ms": report["latency_ms"]["e2e_loop"]["p99"]}, indent=2))
    node.destroy_node()
    rclpy.shutdown()
    return report


def run_multi_vehicle_live() -> Dict[str, Any]:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    nodes = [
        LivePX4VehicleListener(f"UAV-{i}", sysid=i, namespace=f"uav_{i}", sitl_test_profile=True)
        for i in (1, 2, 3)
    ]
    t_wait = time.perf_counter()
    while (time.perf_counter() - t_wait) < 25.0:
        for n in nodes:
            rclpy.spin_once(n, timeout_sec=0.05)
        if all("vehicle_status" in n.latest and "vehicle_odometry" in n.latest for n in nodes):
            break

    coord = PX4MultiVehicleCoordinator(num_vehicles=3, sitl_test_profile=True)
    coord.bridges["UAV-1"].inject_sitl_fault("motor", 0.92)
    fleet_lat_ms = []
    last_res = None
    for _ in range(15):
        t0 = time.perf_counter()
        for n in nodes:
            rclpy.spin_once(n, timeout_sec=0.05)
        msgs = {n.drone_id: n.latest for n in nodes if "vehicle_status" in n.latest}
        targets = {n.drone_id: {"target_x": 15.0 * n.sysid, "target_y": 20.0, "target_z": 7.0} for n in nodes}
        if len(msgs) == 3:
            last_res = coord.step_fleet(msgs, targets, now_sec=time.time())
            fleet_lat_ms.append((time.perf_counter() - t0) * 1000.0)

    out = {
        "rx_counts": {n.drone_id: n.rx_counts for n in nodes},
        "fleet_latency_ms": _stats(fleet_lat_ms),
        "isolation_snapshot": last_res,
    }
    (EVIDENCE_DIR / "multi_vehicle_live_sitl.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps({"rx_counts": out["rx_counts"], "fleet_p99_ms": out["fleet_latency_ms"]["p99"]}, indent=2))
    for n in nodes:
        n.destroy_node()
    rclpy.shutdown()
    return out


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "single"
    if mode == "multi":
        run_multi_vehicle_live()
    else:
        run_single_vehicle_live()
