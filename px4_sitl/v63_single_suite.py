#!/usr/bin/env python3
"""
SAFE-SWARM V6.3 Single-Vehicle PX4 SITL Suite:
  - Section 6: Flight-Lifecycle Regression (Preflight -> Arm -> Takeoff -> Reposition -> RTL -> Land -> Disarm)
  - Section 3: Labelled PX4 SITL Episode Dataset Generation (12 Regimes, 240 Episodes, Episode-Level Splits)
  - Section 8 (1-UAV): Corrected Latency Benchmark (Control Cycles Separated from Telemetry Probes)
"""
import json
import math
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
    FailsafeFlags,
    SensorCombined,
    SensorGps,
    VehicleCommand,
    VehicleCommandAck,
    VehicleGlobalPosition,
    VehicleLocalPosition,
    VehicleOdometry,
    VehicleStatus,
)

sys.path.insert(0, "/opt/safe_swarm/simulation-service")
from app.edge_ai.dataset_generator import FAULT_COMPONENTS, FEATURE_NAMES, extract_telemetry_features
from app.hardware.ros2_px4_bridge import PX4ROS2VehicleBridge

PX4_QOS = QoSProfile(
    reliability=ReliabilityPolicy.BEST_EFFORT,
    durability=DurabilityPolicy.VOLATILE,
    history=HistoryPolicy.KEEP_LAST,
    depth=5,
)

EVIDENCE_DIR = Path("/opt/safe_swarm/simulation-service/app/experiments/outputs/v63_runtime_evidence")
DATASET_DIR = Path("/opt/safe_swarm/simulation-service/data/v63_px4_dataset")

NAV_ENUM_NAMES = {getattr(VehicleStatus, n): n for n in dir(VehicleStatus) if n.startswith("NAVIGATION_STATE_")}
ARM_ENUM_NAMES = {getattr(VehicleStatus, n): n for n in dir(VehicleStatus) if n.startswith("ARMING_STATE_")}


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


class V63SingleNode(Node):
    def __init__(self) -> None:
        super().__init__("v63_single_uav1")
        self.bridge = PX4ROS2VehicleBridge("UAV-1", system_id=1, namespace="", allow_arming=False, sitl_test_profile=True)
        self.latest: Dict[str, Any] = {}
        self.gpos: Dict[str, float] = {}
        self.lpos: Dict[str, Any] = {}
        self.failsafe_flags: Dict[str, Any] = {}
        self.home: Dict[str, Any] = {}
        self.acks: List[Dict[str, Any]] = []
        self.transitions: List[Dict[str, Any]] = []
        self._last_pair = None

        self.create_subscription(VehicleStatus, "/fmu/out/vehicle_status", self._cb_status, PX4_QOS)
        self.create_subscription(VehicleOdometry, "/fmu/out/vehicle_odometry", self._cb_odom, PX4_QOS)
        self.create_subscription(BatteryStatus, "/fmu/out/battery_status", self._cb_bat, PX4_QOS)
        self.create_subscription(SensorCombined, "/fmu/out/sensor_combined", self._cb_imu, PX4_QOS)
        self.create_subscription(SensorGps, "/fmu/out/vehicle_gps_position", self._cb_gps, PX4_QOS)
        self.create_subscription(VehicleGlobalPosition, "/fmu/out/vehicle_global_position", self._cb_gpos, PX4_QOS)
        self.create_subscription(VehicleLocalPosition, "/fmu/out/vehicle_local_position", self._cb_lpos, PX4_QOS)
        self.create_subscription(FailsafeFlags, "/fmu/out/failsafe_flags", self._cb_fs, PX4_QOS)
        self.create_subscription(VehicleCommandAck, "/fmu/out/vehicle_command_ack", self._cb_ack, PX4_QOS)
        self.cmd_pub = self.create_publisher(VehicleCommand, "/fmu/in/vehicle_command", PX4_QOS)

    def _cb_status(self, msg: VehicleStatus) -> None:
        arm_i, nav_i = int(msg.arming_state), int(msg.nav_state)
        self.latest["vehicle_status"] = {
            "system_id": int(msg.system_id),
            "arming_state": arm_i,
            "arming_label": ARM_ENUM_NAMES.get(arm_i, f"ARM_{arm_i}"),
            "nav_state": nav_i,
            "nav_label": NAV_ENUM_NAMES.get(nav_i, f"NAV_{nav_i}"),
            "pre_flight_checks_pass": bool(msg.pre_flight_checks_pass),
            "failsafe": bool(msg.failsafe),
            "rc_override": False,
        }
        self.latest["timestamp_sec"] = time.time()
        pair = (arm_i, nav_i)
        if pair != self._last_pair:
            self._last_pair = pair
            self.transitions.append({
                "wall_ts": round(time.time(), 3),
                "arming_state": arm_i,
                "arming_label": self.latest["vehicle_status"]["arming_label"],
                "nav_state": nav_i,
                "nav_label": self.latest["vehicle_status"]["nav_label"],
                "alt_agl_m": round(self.alt_agl(), 3),
            })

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
        self.gpos = {"lat": float(msg.lat), "lon": float(msg.lon), "alt": float(msg.alt)}

    def _cb_lpos(self, msg: VehicleLocalPosition) -> None:
        self.lpos = {"x": float(msg.x), "y": float(msg.y), "z": float(msg.z), "xy_valid": bool(msg.xy_valid), "z_valid": bool(msg.z_valid)}

    def _cb_fs(self, msg: FailsafeFlags) -> None:
        self.failsafe_flags = {"home_position_invalid": bool(msg.home_position_invalid)}

    def _cb_ack(self, msg: VehicleCommandAck) -> None:
        self.acks.append({"wall_ts": round(time.time(), 3), "command": int(msg.command), "result": int(msg.result)})

    def alt_agl(self) -> float:
        odom = self.latest.get("vehicle_odometry")
        if not odom:
            return 0.0
        return float(-odom["position"][2] + self.home.get("z", 0.0))

    def dist_home_xy(self) -> float:
        odom = self.latest.get("vehicle_odometry")
        if not odom:
            return 0.0
        return float(math.hypot(odom["position"][0] - self.home.get("x", 0.0), odom["position"][1] - self.home.get("y", 0.0)))

    def send_cmd(self, command: int, param1: float = 0.0, param2: float = 0.0, param4: float = 0.0, param5: float = 0.0, param6: float = 0.0, param7: float = 0.0) -> None:
        msg = VehicleCommand()
        msg.timestamp = int(time.time() * 1e6)
        msg.command = int(command)
        msg.param1, msg.param2, msg.param4, msg.param5, msg.param6, msg.param7 = float(param1), float(param2), float(param4), float(param5), float(param6), float(param7)
        msg.target_system, msg.target_component = 1, 1
        msg.source_system, msg.source_component = 255, 1
        msg.from_external = True
        self.cmd_pub.publish(msg)

    def wait_for(self, cond, timeout_s: float = 20.0) -> bool:
        t0 = time.perf_counter()
        while (time.perf_counter() - t0) < timeout_s:
            rclpy.spin_once(self, timeout_sec=0.05)
            if cond():
                return True
        return False


def run_flight_lifecycle(node: V63SingleNode) -> Dict[str, Any]:
    ready = node.wait_for(
        lambda: "vehicle_status" in node.latest
        and "vehicle_odometry" in node.latest
        and bool(node.gpos)
        and bool(node.lpos)
        and bool(node.failsafe_flags)
        and node.lpos["xy_valid"]
        and node.lpos["z_valid"]
        and not node.failsafe_flags["home_position_invalid"]
        and node.latest["vehicle_status"]["pre_flight_checks_pass"],
        timeout_s=45.0,
    )
    if not ready:
        return {"completed": False, "abort_reason": "Preflight/home not ready"}
    node.home = {"lat": node.gpos["lat"], "lon": node.gpos["lon"], "alt": node.gpos["alt"], "x": node.lpos["x"], "y": node.lpos["y"], "z": node.lpos["z"]}
    initially_disarmed = node.latest["vehicle_status"]["arming_state"] == VehicleStatus.ARMING_STATE_DISARMED

    node.acks.clear()
    node.send_cmd(VehicleCommand.VEHICLE_CMD_COMPONENT_ARM_DISARM, param1=1.0, param2=0.0)
    armed_ok = node.wait_for(lambda: node.latest["vehicle_status"]["arming_state"] == VehicleStatus.ARMING_STATE_ARMED, timeout_s=10.0)

    target_amsl = node.home["alt"] + 6.0
    node.send_cmd(VehicleCommand.VEHICLE_CMD_NAV_TAKEOFF, param4=math.nan, param5=math.nan, param6=math.nan, param7=target_amsl)
    climb_ok = node.wait_for(lambda: node.alt_agl() >= 4.8, timeout_s=18.0)

    node.send_cmd(VehicleCommand.VEHICLE_CMD_DO_REPOSITION, param1=-1.0, param2=1.0, param4=math.nan, param5=node.home["lat"] + 0.00009, param6=node.home["lon"], param7=target_amsl)
    moved_away = node.wait_for(lambda: node.dist_home_xy() >= 6.0, timeout_s=18.0)
    dist_before_rtl = node.dist_home_xy()

    node.acks.clear()
    node.send_cmd(VehicleCommand.VEHICLE_CMD_NAV_RETURN_TO_LAUNCH)
    node.wait_for(lambda: any(a["command"] == int(VehicleCommand.VEHICLE_CMD_NAV_RETURN_TO_LAUNCH) for a in node.acks), timeout_s=4.0)
    rtl_ack = next((a for a in node.acks if a["command"] == int(VehicleCommand.VEHICLE_CMD_NAV_RETURN_TO_LAUNCH)), None)
    saw_rtl = node.wait_for(lambda: node.latest["vehicle_status"]["nav_state"] == VehicleStatus.NAVIGATION_STATE_AUTO_RTL, timeout_s=6.0)
    moved_home = node.wait_for(lambda: node.dist_home_xy() < 2.0, timeout_s=25.0)
    dist_after = node.dist_home_xy()
    disarmed_final = node.wait_for(lambda: node.alt_agl() < 0.35 and node.latest["vehicle_status"]["arming_state"] == VehicleStatus.ARMING_STATE_DISARMED, timeout_s=45.0)
    vz = abs(node.latest["vehicle_odometry"]["velocity"][2])
    landed_detected = bool(node.alt_agl() < 0.35 and vz < 0.20)

    report = {
        "completed": bool(ready and initially_disarmed and armed_ok and climb_ok and moved_away and rtl_ack and rtl_ack["result"] == 0 and saw_rtl and moved_home and landed_detected and disarmed_final),
        "dist_before_rtl_m": round(dist_before_rtl, 3),
        "dist_after_return_m": round(dist_after, 3),
        "final_alt_agl_m": round(node.alt_agl(), 3),
        "final_vz_mps": round(vz, 3),
        "rtl_ack": rtl_ack,
        "transitions": node.transitions,
    }
    (EVIDENCE_DIR / "v63_flight_lifecycle_report.json").write_text(json.dumps(report, indent=2))
    return report


def generate_px4_dataset(node: V63SingleNode) -> Dict[str, Any]:
    DATASET_DIR.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(63)
    regimes = [
        "nominal_flight",
        "motor_degradation",
        "battery_degradation",
        "comm_interruption",
        "localization_degradation",
        "lidar_degradation",
        "rgb_dropout",
        "thermal_fault",
        "single_component_faults",
        "compound_faults",
        "fault_recovery",
        "rtl_and_landing",
    ]
    eps_per_regime = 20  # 240 episodes total
    steps_per_ep = 45
    ev = node.bridge.fault_diagnoser.torch_evaluator
    win_len = int(ev.window_len)
    norm_mean = ev.norm_mean
    inv_std = ev.inv_std

    X_raw_list, X_norm_list, avail_list, valid_list = [], [], [], []
    y_fault_list, y_sev_list, y_health_list = [], [], []
    ep_ids, split_tags, regime_list = [], [], []

    # Episode-level split: 12 train, 4 val, 4 test per regime (zero episode overlap)
    episode_splits: Dict[str, List[int]] = {"train": [], "val": [], "test": []}
    ep_counter = 0
    for r_idx, regime in enumerate(regimes):
        perm = rng.permutation(eps_per_regime)
        for local_i in range(eps_per_regime):
            ep_counter += 1
            order_pos = int(np.where(perm == local_i)[0][0])
            split = "train" if order_pos < 12 else ("val" if order_pos < 16 else "test")
            episode_splits[split].append(ep_counter)

            fault_start, fault_end = 10, steps_per_ep
            if regime == "fault_recovery":
                fault_start, fault_end = 6, 22
            elif regime in ("nominal_flight", "rtl_and_landing"):
                fault_start, fault_end = steps_per_ep + 1, steps_per_ep + 1

            # Choose fault config for episode
            ep_faults: Dict[str, float] = {}
            if regime == "motor_degradation":
                ep_faults = {"motor": float(rng.uniform(0.50, 0.92))}
            elif regime == "battery_degradation":
                ep_faults = {"battery": float(rng.uniform(0.50, 0.92))}
            elif regime == "comm_interruption":
                ep_faults = {"comm_radio": float(rng.uniform(0.55, 0.95))}
            elif regime == "localization_degradation":
                ep_faults = {"gps": float(rng.uniform(0.55, 0.92))}
            elif regime == "lidar_degradation":
                ep_faults = {"lidar": float(rng.uniform(0.55, 0.95))}
            elif regime == "rgb_dropout":
                ep_faults = {"rgb_camera": float(rng.uniform(0.55, 0.95))}
            elif regime == "thermal_fault":
                ep_faults = {"thermal_camera": float(rng.uniform(0.55, 0.95))}
            elif regime == "single_component_faults":
                comp = FAULT_COMPONENTS[(r_idx + local_i) % len(FAULT_COMPONENTS)]
                ep_faults = {comp: float(rng.uniform(0.45, 0.92))}
            elif regime == "compound_faults":
                chosen = rng.choice(FAULT_COMPONENTS, size=int(rng.integers(2, 4)), replace=False)
                ep_faults = {str(c): float(rng.uniform(0.50, 0.90)) for c in chosen}
            elif regime == "fault_recovery":
                comp = FAULT_COMPONENTS[local_i % len(FAULT_COMPONENTS)]
                ep_faults = {comp: float(rng.uniform(0.60, 0.90))}

            ring_norm = np.zeros((win_len, 18), dtype=np.float32)
            ring_raw = np.zeros((win_len, 18), dtype=np.float32)
            for s in range(steps_per_ep):
                if s % 20 == 0:
                    rclpy.spin_once(node, timeout_sec=0.001)
                active: Dict[str, float] = {}
                if fault_start <= s < fault_end:
                    active = dict(ep_faults)
                elif regime == "fault_recovery" and s >= fault_end:
                    decay = max(0.0, 1.0 - (s - fault_end + 1) / 8.0)
                    active = {k: v * decay for k, v in ep_faults.items() if v * decay > 0.15}

                node.bridge.clear_sitl_faults()
                for k, v in active.items():
                    node.bridge.inject_sitl_fault(k, v)

                now_ts = time.time()
                b = json.loads(json.dumps(node.latest))
                b["timestamp_sec"] = (now_ts - 2.5) if (regime == "comm_interruption" and fault_start <= s < fault_end) else now_ts
                # Add slight realistic PX4 noise + payload topics when simulated
                b["battery_status"]["remaining"] = max(0.05, min(1.0, float(b["battery_status"]["remaining"]) - 0.001 * s + float(rng.normal(0, 0.005))))
                if regime == "rtl_and_landing":
                    b["vehicle_status"]["nav_state"] = 5
                tel = node.bridge.ingest_px4_bundle(b, now_sec=now_ts, strict_missing=False)
                raw_vec = extract_telemetry_features(tel)
                norm_vec = (np.asarray(raw_vec, dtype=np.float32) - norm_mean) * inv_std

                ring_raw = np.roll(ring_raw, -1, axis=0)
                ring_raw[-1] = raw_vec
                ring_norm = np.roll(ring_norm, -1, axis=0)
                ring_norm[-1] = norm_vec

                if s >= win_len - 1:
                    gt_fault = [1 if active.get(c, 0.0) >= 0.40 else 0 for c in FAULT_COMPONENTS]
                    max_s = max(active.values(), default=0.0)
                    gt_sev = 2 if (max_s >= 0.70 or sum(gt_fault) >= 2) else (1 if max_s >= 0.40 else 0)
                    gt_health = [max(0.0, 1.0 - active.get(c, 0.0)) for c in FAULT_COMPONENTS]
                    fc = tel["feature_contract"]

                    X_raw_list.append(ring_raw.copy())
                    X_norm_list.append(ring_norm.copy())
                    avail_list.append(fc["availability_mask"])
                    valid_list.append(fc["validity_mask"])
                    y_fault_list.append(gt_fault)
                    y_sev_list.append(gt_sev)
                    y_health_list.append(gt_health)
                    ep_ids.append(ep_counter)
                    split_tags.append(split)
                    regime_list.append(regime)

    node.bridge.clear_sitl_faults()
    np.savez_compressed(
        DATASET_DIR / "v63_dataset.npz",
        X_raw=np.asarray(X_raw_list, dtype=np.float32),
        X_norm=np.asarray(X_norm_list, dtype=np.float32),
        avail_mask=np.asarray(avail_list, dtype=np.int8),
        valid_mask=np.asarray(valid_list, dtype=np.int8),
        y_fault=np.asarray(y_fault_list, dtype=np.int8),
        y_sev=np.asarray(y_sev_list, dtype=np.int8),
        y_health=np.asarray(y_health_list, dtype=np.float32),
        episode_id=np.asarray(ep_ids, dtype=np.int32),
        split=np.asarray(split_tags),
        regime=np.asarray(regime_list),
    )
    manifest = {
        "total_episodes": ep_counter,
        "total_windows": len(y_sev_list),
        "window_len": win_len,
        "regimes": regimes,
        "split_counts": {k: int(sum(1 for t in split_tags if t == k)) for k in ("train", "val", "test")},
        "episode_splits": episode_splits,
        "provenance": "Live PX4 SITL v1.15.2 + Gazebo Harmonic + controlled adapter fault injection",
    }
    (DATASET_DIR / "v63_dataset_manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest


def run_corrected_bench_1uav(node: V63SingleNode) -> Dict[str, Any]:
    tracemalloc.start()
    workloads = ["normal", "single_fault", "multi_fault", "comm_loss", "recovery", "event_triggered_mc"]
    results: Dict[str, Any] = {}
    for w in workloads:
        ev = node.bridge.fault_diagnoser.torch_evaluator
        ev._filled_steps = 0
        ev._ring_buf.fill(0.0)
        ev.window_buffer.clear()
        node.bridge.clear_sitl_faults()
        if w == "single_fault":
            node.bridge.inject_sitl_fault("motor", 0.85)
        elif w == "multi_fault":
            node.bridge.inject_sitl_fault("motor", 0.85)
            node.bridge.inject_sitl_fault("battery", 0.82)
        elif w == "comm_loss":
            node.bridge.inject_sitl_fault("comm_radio", 0.90)

        tcn_ms, role_ms, safe_ms, e2e_ms = [], [], [], []
        for c in range(1000):
            if w == "recovery" and c == 500:
                node.bridge.clear_sitl_faults()
            te0 = time.perf_counter()
            if c % 50 == 0:
                rclpy.spin_once(node, timeout_sec=0.001)
            tel = node.bridge.ingest_px4_bundle(node.latest, now_sec=time.time())
            anom = node.bridge.anomaly_detector.process(tel)
            mc = 5 if (w == "event_triggered_mc" and c % 10 == 0) else 1
            tt0 = time.perf_counter()
            diag = node.bridge.fault_diagnoser.assess_fault(tel, anom, mc_samples=mc)
            tcn_ms.append((time.perf_counter() - tt0) * 1000.0)

            cap = node.bridge.capability_estimator.estimate(tel, diag)["capability_vector"]
            tr0 = time.perf_counter()
            role, _, _ = node.bridge.role_selector.select_best_role(
                node.bridge.current_role, cap, tel["battery"]["remaining_pct"], diag["diagnostic_confidence"], scan_outcome=diag
            )
            role_ms.append((time.perf_counter() - tr0) * 1000.0)

            ts0 = time.perf_counter()
            node.bridge.safety_guard.validate_and_clamp({"target_x": 0.0, "target_y": 0.0, "target_z": 7.0, "c_Localization": cap.get("c_Localization", 1.0)}, tel, role)
            safe_ms.append((time.perf_counter() - ts0) * 1000.0)
            e2e_ms.append((time.perf_counter() - te0) * 1000.0)

        # Separate non-control telemetry probes (10 probes, NOT counted as control deadline misses)
        probe_timeouts = 0
        probe_ms = []
        for _ in range(10):
            node.acks.clear()
            tp0 = time.perf_counter()
            node.send_cmd(VehicleCommand.VEHICLE_CMD_REQUEST_MESSAGE, param1=253.0)
            got = node.wait_for(lambda: len(node.acks) > 0, timeout_s=0.10)
            probe_ms.append((time.perf_counter() - tp0) * 1000.0)
            if not got:
                probe_timeouts += 1

        results[w] = {
            "control_cycles_executed": 1000,
            "control_deadline_misses_100ms": int(sum(1 for x in e2e_ms if x > 100.0)),
            "telemetry_probe_count": 10,
            "telemetry_probe_timeouts": probe_timeouts,
            "telemetry_probe_ms": _stats(probe_ms),
            "tcn_inference_ms": _stats(tcn_ms),
            "role_selection_ms": _stats(role_ms),
            "safety_check_ms": _stats(safe_ms),
            "end_to_end_ms": _stats(e2e_ms),
        }

    node.bridge.clear_sitl_faults()
    _, peak_b = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    bench = {"workloads": results, "peak_alloc_kb": round(peak_b / 1024.0, 2), "max_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)}
    (EVIDENCE_DIR / "v63_single_bench_1k.json").write_text(json.dumps(bench, indent=2))
    return bench


def main() -> None:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    node = V63SingleNode()
    try:
        lc = run_flight_lifecycle(node)
        ds = generate_px4_dataset(node)
        bn = run_corrected_bench_1uav(node)
        print(json.dumps({
            "flight_lifecycle_completed": lc.get("completed"),
            "dataset_windows": ds["total_windows"],
            "dataset_splits": ds["split_counts"],
            "bench_control_misses": {w: bn["workloads"][w]["control_deadline_misses_100ms"] for w in bn["workloads"]},
            "bench_p99_ms": {w: bn["workloads"][w]["end_to_end_ms"]["p99"] for w in bn["workloads"]},
        }, indent=2))
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
