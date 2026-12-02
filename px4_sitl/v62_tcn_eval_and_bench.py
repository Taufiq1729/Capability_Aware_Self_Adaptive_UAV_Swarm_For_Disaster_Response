#!/usr/bin/env python3
"""
SAFE-SWARM V6.2 Live PX4 SITL:
  - Phase 3: Ground-Truth-Aligned 10,000-Window TCN Evaluation (5 Regimes)
  - Phase 4: 18-Feature Provenance Audit & Missing-Sensor Impact
  - Phase 8 (1-UAV): 1,000-Cycle x 6-Workload Extended Latency Benchmark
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
    SensorCombined,
    SensorGps,
    VehicleCommand,
    VehicleCommandAck,
    VehicleOdometry,
    VehicleStatus,
)

sys.path.insert(0, "/opt/safe_swarm/simulation-service")
from app.edge_ai.dataset_generator import FAULT_COMPONENTS, FEATURE_NAMES, extract_telemetry_features
from app.hardware.ros2_px4_bridge import FEATURE_PROVENANCE_MATRIX, PX4ROS2VehicleBridge

PX4_QOS = QoSProfile(
    reliability=ReliabilityPolicy.BEST_EFFORT,
    durability=DurabilityPolicy.VOLATILE,
    history=HistoryPolicy.KEEP_LAST,
    depth=5,
)

EVIDENCE_DIR = Path("/opt/safe_swarm/simulation-service/app/experiments/outputs/v62_runtime_evidence")
SEVERITY_NAMES = ("NONE", "MODERATE", "CRITICAL")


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


def _compute_ece(confs: np.ndarray, corrects: np.ndarray, n_bins: int = 10) -> float:
    ece = 0.0
    n = len(confs)
    if n == 0:
        return 0.0
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    for i in range(n_bins):
        mask = (confs >= bins[i]) & (confs <= bins[i + 1] if i == n_bins - 1 else confs < bins[i + 1])
        if np.any(mask):
            ece += (np.sum(mask) / n) * abs(float(np.mean(corrects[mask])) - float(np.mean(confs[mask])))
    return round(float(ece), 4)


class LiveTelemetryNode(Node):
    def __init__(self) -> None:
        super().__init__("v62_tcn_eval_node")
        self.bridge = PX4ROS2VehicleBridge("UAV-1", system_id=1, namespace="", allow_arming=False, sitl_test_profile=True)
        self.latest: Dict[str, Any] = {}
        self.acks: List[Dict[str, Any]] = []
        self.create_subscription(VehicleStatus, "/fmu/out/vehicle_status", self._cb_status, PX4_QOS)
        self.create_subscription(VehicleOdometry, "/fmu/out/vehicle_odometry", self._cb_odom, PX4_QOS)
        self.create_subscription(BatteryStatus, "/fmu/out/battery_status", self._cb_bat, PX4_QOS)
        self.create_subscription(SensorCombined, "/fmu/out/sensor_combined", self._cb_imu, PX4_QOS)
        self.create_subscription(SensorGps, "/fmu/out/vehicle_gps_position", self._cb_gps, PX4_QOS)
        self.create_subscription(VehicleCommandAck, "/fmu/out/vehicle_command_ack", self._cb_ack, PX4_QOS)
        self.cmd_pub = self.create_publisher(VehicleCommand, "/fmu/in/vehicle_command", PX4_QOS)

    def _cb_status(self, msg: VehicleStatus) -> None:
        self.latest["vehicle_status"] = {
            "system_id": int(msg.system_id),
            "arming_state": int(msg.arming_state),
            "nav_state": int(msg.nav_state),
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

    def _cb_ack(self, msg: VehicleCommandAck) -> None:
        self.acks.append({"command": int(msg.command), "result": int(msg.result), "ts": time.perf_counter()})

    def measure_cmd_ack_ms(self) -> float:
        """Measures a safe, non-moving PX4 VehicleCommand -> VehicleCommandAck round trip."""
        self.acks.clear()
        msg = VehicleCommand()
        msg.timestamp = int(time.time() * 1e6)
        msg.command = int(VehicleCommand.VEHICLE_CMD_REQUEST_MESSAGE)
        msg.param1 = 253.0  # STATUSTEXT / non-actuating metadata request
        msg.target_system = 1
        msg.target_component = 1
        msg.source_system = 255
        msg.source_component = 1
        msg.from_external = True
        t0 = time.perf_counter()
        self.cmd_pub.publish(msg)
        while (time.perf_counter() - t0) < 0.25:
            rclpy.spin_once(self, timeout_sec=0.002)
            if self.acks:
                return (self.acks[-1]["ts"] - t0) * 1000.0
        return (time.perf_counter() - t0) * 1000.0


def _reset_window_buffers(bridge: PX4ROS2VehicleBridge) -> None:
    ev = bridge.fault_diagnoser.torch_evaluator
    ev._filled_steps = 0
    ev._ring_buf.fill(0.0)
    ev.window_buffer.clear()
    for dq in bridge.anomaly_detector.buffers.values():
        dq.clear()
    bridge.anomaly_detector.consecutive_anomaly_count = 0
    bridge.anomaly_detector.last_score = 0.0


def main() -> None:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    node = LiveTelemetryNode()
    t0 = time.perf_counter()
    while (time.perf_counter() - t0) < 25.0:
        rclpy.spin_once(node, timeout_sec=0.05)
        if all(k in node.latest for k in ("vehicle_status", "vehicle_odometry", "battery_status", "sensor_combined", "vehicle_gps_position")):
            break

    # =========================================================================
    # PHASE 4: 18-Feature Provenance Audit & Missing-Sensor Inference Impact
    # =========================================================================
    now = time.time()
    bundle_nominal = dict(node.latest)
    bundle_nominal["timestamp_sec"] = now
    tel_fallback = node.bridge.ingest_px4_bundle(bundle_nominal, now_sec=now, strict_missing=False)
    tel_strict = node.bridge.ingest_px4_bundle(bundle_nominal, now_sec=now, strict_missing=True)

    _reset_window_buffers(node.bridge)
    for _ in range(16):
        diag_fb = node.bridge.fault_diagnoser.assess_fault(tel_fallback, node.bridge.anomaly_detector.process(tel_fallback), mc_samples=5)
    _reset_window_buffers(node.bridge)
    for _ in range(16):
        diag_st = node.bridge.fault_diagnoser.assess_fault(tel_strict, node.bridge.anomaly_detector.process(tel_strict), mc_samples=5)

    missing_set = set(tel_strict["provenance_audit"]["missing_features"])
    provenance_audit = []
    for item in FEATURE_PROVENANCE_MATRIX:
        name = item["name"]
        available = name not in missing_set
        provenance_audit.append({
            "idx": item["idx"],
            "name": name,
            "source": item["topic"],
            "expected_unit": item["unit"],
            "actual_unit": item["unit"] if available else "unavailable",
            "timestamp_sec": round(now, 3),
            "freshness_sec": tel_strict["provenance_audit"]["freshness_sec"],
            "available": available,
            "normalization": f"minmax[{item['range'][0]}, {item['range'][1]}]",
            "classification": item["classification"],
        })

    provenance_report = {
        "schema_dim": len(FEATURE_NAMES),
        "feature_audit": provenance_audit,
        "available_count": tel_strict["provenance_audit"]["available_count"],
        "unavailable_count": tel_strict["provenance_audit"]["unavailable_count"],
        "missing_features": tel_strict["provenance_audit"]["missing_features"],
        "missing_sensor_impact_on_inference": {
            "nominal_fallback": {
                "overall_severity": diag_fb["overall_severity"],
                "diagnostic_confidence": diag_fb["diagnostic_confidence"],
                "fault_probabilities": diag_fb["torch_assessment"]["fault_probabilities"],
            },
            "strict_unavailable": {
                "overall_severity": diag_st["overall_severity"],
                "diagnostic_confidence": diag_st["diagnostic_confidence"],
                "fault_probabilities": diag_st["torch_assessment"]["fault_probabilities"],
            },
            "note": "With strict_missing=True, unavailable E_UNAVAILABLE payload sensors are not filled with nominal defaults, shifting TCN fault probabilities toward degraded payload detection.",
        },
    }
    (EVIDENCE_DIR / "v62_provenance_audit.json").write_text(json.dumps(provenance_report, indent=2))

    # =========================================================================
    # PHASE 3: Ground-Truth-Aligned 10,000-Window TCN Evaluation (5 Regimes)
    # =========================================================================
    rng = np.random.default_rng(62)
    regimes = [
        ("nominal_px4", 3000),
        ("single_component_fault", 3000),
        ("compound_fault", 2000),
        ("recovery", 1000),
        ("comm_interruption", 1000),
    ]
    n_comp = len(FAULT_COMPONENTS)
    y_fault_true = []
    y_fault_pred = []
    y_fault_prob = []
    y_sev_true = []
    y_sev_pred = []
    y_health_true = []
    y_health_pred = []
    confs = []
    regime_tags = []
    jsonl_path = EVIDENCE_DIR / "v62_tcn_10k_records.jsonl"

    _reset_window_buffers(node.bridge)
    episode_id = 0
    with jsonl_path.open("w", encoding="utf-8") as jf:
        global_idx = 0
        for regime_name, count in regimes:
            # Segment into 25-window episodes for realistic temporal context
            ep_len = 25
            n_eps = count // ep_len
            for ep in range(n_eps):
                episode_id += 1
                _reset_window_buffers(node.bridge)
                node.bridge.clear_sitl_faults()
                active_faults: Dict[str, float] = {}
                if regime_name == "single_component_fault":
                    comp = FAULT_COMPONENTS[ep % n_comp]
                    sev = float(rng.uniform(0.55, 0.92))
                    active_faults = {comp: sev}
                elif regime_name == "compound_fault":
                    chosen = rng.choice(FAULT_COMPONENTS, size=2, replace=False)
                    active_faults = {str(c): float(rng.uniform(0.55, 0.90)) for c in chosen}
                elif regime_name == "comm_interruption":
                    active_faults = {"comm_radio": float(rng.uniform(0.65, 0.95))}
                elif regime_name == "recovery":
                    comp = FAULT_COMPONENTS[ep % n_comp]
                    active_faults = {comp: 0.80}

                for step in range(ep_len):
                    if global_idx % 250 == 0:
                        rclpy.spin_once(node, timeout_sec=0.002)
                    step_faults = dict(active_faults)
                    if regime_name == "recovery":
                        # First 10 steps faulted, steps 10..24 exponential recovery
                        decay = 1.0 if step < 10 else max(0.0, 1.0 - (step - 9) / 8.0)
                        step_faults = {k: v * decay for k, v in active_faults.items() if v * decay > 0.20}

                    node.bridge.clear_sitl_faults()
                    for k, v in step_faults.items():
                        node.bridge.inject_sitl_fault(k, v)

                    now_ts = time.time()
                    b = dict(node.latest)
                    b["timestamp_sec"] = (now_ts - 2.5) if (regime_name == "comm_interruption" and step >= 10) else now_ts
                    tel = node.bridge.ingest_px4_bundle(b, now_sec=now_ts, strict_missing=False)
                    anom = node.bridge.anomaly_detector.process(tel)
                    diag = node.bridge.fault_diagnoser.assess_fault(tel, anom, mc_samples=1)
                    ta = diag["torch_assessment"]

                    # Independent ground-truth labels
                    gt_vec = [1 if (c in step_faults and step_faults[c] >= 0.40) else 0 for c in FAULT_COMPONENTS]
                    max_sev_val = max(step_faults.values(), default=0.0)
                    if max_sev_val >= 0.70 or sum(gt_vec) >= 2:
                        gt_sev = "CRITICAL"
                    elif max_sev_val >= 0.40:
                        gt_sev = "MODERATE"
                    else:
                        gt_sev = "NONE"
                    gt_health = [round(max(0.0, 1.0 - step_faults.get(c, 0.0)), 4) for c in FAULT_COMPONENTS]

                    probs = [float(ta["fault_probabilities"].get(c, 0.0)) for c in FAULT_COMPONENTS]
                    preds = [1 if p >= 0.5 else 0 for p in probs]
                    pred_sev = diag["overall_severity"]
                    pred_health = [float(ta.get("component_health", {}).get(c, 1.0)) for c in FAULT_COMPONENTS]

                    y_fault_true.append(gt_vec)
                    y_fault_pred.append(preds)
                    y_fault_prob.append(probs)
                    y_sev_true.append(gt_sev)
                    y_sev_pred.append(pred_sev)
                    y_health_true.append(gt_health)
                    y_health_pred.append(pred_health)
                    confs.append(float(diag["diagnostic_confidence"]))
                    regime_tags.append(regime_name)

                    if global_idx % 20 == 0:
                        jf.write(json.dumps({
                            "idx": global_idx,
                            "ts": round(now_ts, 3),
                            "vehicle_id": "UAV-1",
                            "episode_id": episode_id,
                            "scenario_id": regime_name,
                            "fault_gt": gt_vec,
                            "fault_pred": preds,
                            "fault_probs": [round(p, 4) for p in probs],
                            "severity_gt": gt_sev,
                            "severity_pred": pred_sev,
                            "health_gt": gt_health,
                            "health_pred": [round(h, 4) for h in pred_health],
                            "confidence": round(float(diag["diagnostic_confidence"]), 4),
                            "entropy": round(float(ta.get("predictive_entropy", 0.0)), 4),
                            "mc_std": round(float(ta.get("uncertainty_std", 0.0)), 4),
                            "missing_features_count": tel["provenance_audit"]["unavailable_count"],
                        }) + "\n")
                    global_idx += 1
    node.bridge.clear_sitl_faults()

    yt = np.asarray(y_fault_true, dtype=np.int32)
    yp = np.asarray(y_fault_pred, dtype=np.int32)
    per_comp = {}
    f1s = []
    tp_tot = fp_tot = fn_tot = 0
    for idx_c, comp in enumerate(FAULT_COMPONENTS):
        tp = int(np.sum((yt[:, idx_c] == 1) & (yp[:, idx_c] == 1)))
        fp = int(np.sum((yt[:, idx_c] == 0) & (yp[:, idx_c] == 1)))
        fn = int(np.sum((yt[:, idx_c] == 1) & (yp[:, idx_c] == 0)))
        tn = int(np.sum((yt[:, idx_c] == 0) & (yp[:, idx_c] == 0)))
        prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
        f1s.append(f1)
        tp_tot += tp
        fp_tot += fp
        fn_tot += fn
        per_comp[comp] = {
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
            "fpr": round(fpr, 4),
            "support": int(tp + fn),
        }

    micro_p = tp_tot / (tp_tot + fp_tot) if (tp_tot + fp_tot) > 0 else 0.0
    micro_r = tp_tot / (tp_tot + fn_tot) if (tp_tot + fn_tot) > 0 else 0.0
    micro_f1 = (2 * micro_p * micro_r / (micro_p + micro_r)) if (micro_p + micro_r) > 0 else 0.0
    macro_f1 = float(np.mean(f1s))

    sev_correct = np.asarray([1.0 if a == b else 0.0 for a, b in zip(y_sev_true, y_sev_pred)], dtype=np.float64)
    sev_acc = float(np.mean(sev_correct))
    sev_f1s = []
    for s_lbl in SEVERITY_NAMES:
        stp = sum(1 for a, b in zip(y_sev_true, y_sev_pred) if a == s_lbl and b == s_lbl)
        sfp = sum(1 for a, b in zip(y_sev_true, y_sev_pred) if a != s_lbl and b == s_lbl)
        sfn = sum(1 for a, b in zip(y_sev_true, y_sev_pred) if a == s_lbl and b != s_lbl)
        sp = stp / (stp + sfp) if (stp + sfp) > 0 else 0.0
        sr = stp / (stp + sfn) if (stp + sfn) > 0 else 0.0
        sev_f1s.append((2 * sp * sr / (sp + sr)) if (sp + sr) > 0 else 0.0)
    sev_macro_f1 = float(np.mean(sev_f1s))
    health_mae = float(np.mean(np.abs(np.asarray(y_health_true) - np.asarray(y_health_pred))))
    ece = _compute_ece(np.asarray(confs, dtype=np.float64), sev_correct)

    regime_breakdown = {}
    reg_arr = np.asarray(regime_tags)
    for rname, _ in regimes:
        m = reg_arr == rname
        r_acc = float(np.mean(sev_correct[m]))
        r_mae = float(np.mean(np.abs(np.asarray(y_health_true)[m] - np.asarray(y_health_pred)[m])))
        regime_breakdown[rname] = {"windows": int(np.sum(m)), "severity_accuracy": round(r_acc, 4), "health_mae": round(r_mae, 4)}

    tcn_eval_report = {
        "total_windows": int(len(y_sev_true)),
        "per_component": per_comp,
        "macro_f1": round(macro_f1, 4),
        "micro_f1": round(micro_f1, 4),
        "severity_accuracy": round(sev_acc, 4),
        "severity_macro_f1": round(sev_macro_f1, 4),
        "health_mae": round(health_mae, 4),
        "confidence_ece": ece,
        "regime_breakdown": regime_breakdown,
    }
    (EVIDENCE_DIR / "v62_tcn_10k_eval.json").write_text(json.dumps(tcn_eval_report, indent=2))

    # =========================================================================
    # PHASE 8 (1-UAV): 1,000-Cycle x 6-Workload Extended Latency Benchmark
    # =========================================================================
    tracemalloc.start()
    workloads = ["normal", "single_fault", "multi_fault", "comm_loss", "recovery", "event_triggered_mc"]
    bench_report: Dict[str, Any] = {}
    for w in workloads:
        _reset_window_buffers(node.bridge)
        node.bridge.clear_sitl_faults()
        if w == "single_fault":
            node.bridge.inject_sitl_fault("motor", 0.85)
        elif w == "multi_fault":
            node.bridge.inject_sitl_fault("motor", 0.85)
            node.bridge.inject_sitl_fault("battery", 0.82)
        elif w == "comm_loss":
            node.bridge.inject_sitl_fault("comm_radio", 0.90)

        tcn_ms, diag_ms, cap_ms, role_ms, ros_ms, ack_ms, e2e_ms = [], [], [], [], [], [], []
        for c in range(1000):
            if w == "recovery" and c == 500:
                node.bridge.clear_sitl_faults()
            te0 = time.perf_counter()
            tr0 = time.perf_counter()
            if c % 50 == 0:
                rclpy.spin_once(node, timeout_sec=0.001)
            tel = node.bridge.ingest_px4_bundle(node.latest, now_sec=time.time())
            ros_ms.append((time.perf_counter() - tr0) * 1000.0)

            td0 = time.perf_counter()
            anom = node.bridge.anomaly_detector.process(tel)
            mc = 5 if (w == "event_triggered_mc" and c % 10 == 0) else 1
            tt0 = time.perf_counter()
            diag = node.bridge.fault_diagnoser.assess_fault(tel, anom, mc_samples=mc)
            tcn_ms.append((time.perf_counter() - tt0) * 1000.0)
            diag_ms.append((time.perf_counter() - td0) * 1000.0)

            tc0 = time.perf_counter()
            cap = node.bridge.capability_estimator.estimate(tel, diag)["capability_vector"]
            cap_ms.append((time.perf_counter() - tc0) * 1000.0)

            trl0 = time.perf_counter()
            node.bridge.role_selector.select_best_role(node.bridge.current_role, cap, tel["battery"]["remaining_pct"], diag["diagnostic_confidence"], scan_outcome=diag)
            role_ms.append((time.perf_counter() - trl0) * 1000.0)

            if c % 100 == 0:
                ack_ms.append(node.measure_cmd_ack_ms())

            e2e_ms.append((time.perf_counter() - te0) * 1000.0)

        bench_report[w] = {
            "tcn_inference_ms": _stats(tcn_ms),
            "complete_diagnosis_ms": _stats(diag_ms),
            "capability_estimation_ms": _stats(cap_ms),
            "role_selection_ms": _stats(role_ms),
            "ros2_comm_ms": _stats(ros_ms),
            "command_ack_ms": _stats(ack_ms),
            "end_to_end_ms": _stats(e2e_ms),
            "deadline_misses_100ms": int(sum(1 for x in e2e_ms if x > 100.0)),
        }
    node.bridge.clear_sitl_faults()
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)
    bench_summary = {
        "workloads": bench_report,
        "peak_alloc_kb": round(peak_bytes / 1024.0, 2),
        "max_rss_mb": rss_mb,
    }
    (EVIDENCE_DIR / "v62_single_bench_1k.json").write_text(json.dumps(bench_summary, indent=2))
    print(json.dumps({
        "provenance_available": provenance_report["available_count"],
        "tcn_10k": {"macro_f1": tcn_eval_report["macro_f1"], "micro_f1": tcn_eval_report["micro_f1"], "severity_acc": tcn_eval_report["severity_accuracy"], "health_mae": tcn_eval_report["health_mae"], "ece": tcn_eval_report["confidence_ece"]},
        "bench_1k_p99_ms": {w: bench_report[w]["end_to_end_ms"]["p99"] for w in workloads},
    }, indent=2))
    node.destroy_node()
    rclpy.shutdown()


if __name__ == "__main__":
    main()
