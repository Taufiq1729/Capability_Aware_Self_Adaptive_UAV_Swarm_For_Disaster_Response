import os
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

import json
import math
import platform
import random
import statistics
import time
from pathlib import Path
from typing import Dict, Any, List

import numpy as np
import torch
from sklearn.metrics import f1_score, accuracy_score, mean_absolute_error

from app.edge_ai.dataset_generator import _simulate_episode, FAULT_COMPONENTS
from app.edge_ai.torch_health_model import PyTorchHealthEvaluator
from app.edge_ai.fault_diagnoser import EdgeFaultDiagnoser
from app.telemetry.generator import TelemetryGenerator
from app.experiments.evaluator import ResearchExperimentEvaluator, _mean_std_ci95
from app.experiments.manifest import generate_experiment_manifest

try:
    from scipy import stats as scipy_stats
except Exception:
    scipy_stats = None

OUT_DIR = Path(__file__).resolve().parent / "outputs"


def run_ood_generalization_eval(seeds: List[int] = None) -> Dict[str, Any]:
    """
    Phase 6: Evaluates trained SwarmHealthTCN on unseen OOD scenarios:
    - Simultaneous dense smoke (0.75) + physical RGB hardware failure
    - Unseen compound 3-fault combinations
    - Intermittent faults + progressive wear
    """
    seeds = seeds or [9001, 9002, 9003, 9004, 9005, 9006]
    evaluator = PyTorchHealthEvaluator()

    y_fault_true, y_fault_pred = [], []
    y_sev_true, y_sev_pred = [], []
    y_health_true, y_health_pred = [], []
    smoke_hw_correct = 0
    smoke_hw_total = 0

    for s in seeds:
        rng = random.Random(s)
        tgen = TelemetryGenerator(f"OOD-{s}")
        evaluator.window_buffer.clear()
        for step in range(45):
            smoke_t = 0.78 if step >= 10 else 0.1
            if step == 12:
                tgen.inject_fault("rgb_camera", "hardware_failure", severity=rng.uniform(0.65, 0.96))
            if step == 20:
                tgen.inject_fault("motor", "vibration_seizure", severity=rng.uniform(0.55, 0.90))
            if step == 28:
                tgen.inject_fault("lidar", "hardware_failure", severity=rng.uniform(0.50, 0.85))

            tel = tgen.step(local_smoke_density=smoke_t, flight_speed=14.0)
            res = evaluator.evaluate(tel, mc_samples=1)

            if step >= 15:
                gt_fault = [
                    1 if (c in tgen.injected_faults and tgen.injected_faults[c]["current_severity"] >= 0.15) else 0
                    for c in FAULT_COMPONENTS
                ]
                pred_fault = [1 if res["fault_probabilities"][c] >= 0.5 else 0 for c in FAULT_COMPONENTS]
                y_fault_true.append(gt_fault)
                y_fault_pred.append(pred_fault)

                max_sev = max((f["current_severity"] for f in tgen.injected_faults.values()), default=0.0)
                gt_sev = 0 if max_sev < 0.15 else (2 if max_sev >= 0.70 else 1)
                y_sev_true.append(gt_sev)
                y_sev_pred.append(evaluator.SEVERITY_CLASSES.index(res["severity_class"]))

                gt_h = [
                    tel["rgb_camera"]["hardware_health"],
                    tel["thermal_camera"]["hardware_health"],
                    tel["lidar"]["hardware_health"],
                    tel["motor"]["health"],
                    tel["battery"]["remaining_pct"] / 100.0,
                    tel["localization"]["accuracy"],
                    tel["communication"]["radio_health"],
                ]
                pred_h = [res["component_health"][c] for c in FAULT_COMPONENTS]
                y_health_true.append(gt_h)
                y_health_pred.append(pred_h)

                if step >= 14 and step < 20:
                    smoke_hw_total += 1
                    if res["fault_probabilities"]["rgb_camera"] >= 0.5:
                        smoke_hw_correct += 1

    return {
        "ood_samples": len(y_fault_true),
        "ood_fault_macro_f1": round(float(f1_score(np.array(y_fault_true), np.array(y_fault_pred), average="macro", zero_division=0)), 4),
        "ood_severity_accuracy": round(float(accuracy_score(y_sev_true, y_sev_pred)), 4),
        "ood_health_mae": round(float(mean_absolute_error(np.array(y_health_true), np.array(y_health_pred))), 4),
        "simultaneous_smoke_plus_rgb_hw_recall": round(smoke_hw_correct / max(1, smoke_hw_total), 4),
    }


def run_cpu_edge_latency_benchmark(repeats: int = 300, warmup: int = 40) -> Dict[str, Any]:
    """
    Phase 11: Benchmarks single-sample CPU latency:
    - Model-only inference (mc=1)
    - Preprocessing + rolling window + model (mc=1 vs mc=3)
    - Full EdgeFaultDiagnoser pipeline
    """
    tgen = TelemetryGenerator("LAT-UAV")
    tgen.inject_fault("rgb_camera", "hardware_failure", severity=0.9)
    tgen.inject_fault("motor", "vibration_seizure", severity=0.7)
    tel = tgen.step(local_smoke_density=0.5)

    ev = PyTorchHealthEvaluator()
    diag = EdgeFaultDiagnoser("LAT-UAV")

    # Warmup
    for _ in range(warmup):
        ev.evaluate(tel, mc_samples=1)
        diag.assess_fault(tel, {"channel_scores": {}})

    model_only_ms, mc1_ms, mc3_ms, full_diag_ms = [], [], [], []
    x_dummy = ev.extract_sequence_tensor(tel)
    for _ in range(repeats):
        t0 = time.perf_counter()
        with torch.no_grad():
            ev.model(x_dummy)
        model_only_ms.append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        ev.evaluate(tel, mc_samples=1)
        mc1_ms.append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        ev.evaluate(tel, mc_samples=3)
        mc3_ms.append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        diag.assess_fault(tel, {"channel_scores": {}})
        full_diag_ms.append((time.perf_counter() - t0) * 1000.0)

    def _stats(arr: List[float]) -> Dict[str, float]:
        s = sorted(arr)
        return {
            "mean_ms": round(float(statistics.mean(s)), 3),
            "median_ms": round(float(statistics.median(s)), 3),
            "p95_ms": round(float(np.percentile(s, 95)), 3),
            "p99_ms": round(float(np.percentile(s, 99)), 3),
        }

    return {
        "hardware_env": {
            "os": platform.platform(),
            "cpu": platform.processor() or "unknown",
            "torch_version": torch.__version__,
            "torch_num_threads": torch.get_num_threads(),
            "batch_size": 1,
            "warmup_iters": warmup,
            "repeats": repeats,
        },
        "model_only_mc1": _stats(model_only_ms),
        "preprocess_window_plus_model_mc1": _stats(mc1_ms),
        "preprocess_window_plus_model_mc3": _stats(mc3_ms),
        "full_fault_diagnosis_pipeline": _stats(full_diag_ms),
    }


def run_12_seed_swarm_benchmark(num_seeds: int = 12) -> Dict[str, Any]:
    """
    Phase 10: Runs 12 matched seeds across all 4 paradigms with 95% CIs,
    paired t-tests, Wilcoxon tests, Cohen's d effect size, and auction rejection histograms.
    """
    ev = ResearchExperimentEvaluator()
    seeds = [42 + i for i in range(num_seeds)]
    baselines = ev.BASELINES
    per_base = {b: [] for b in baselines}

    for s in seeds:
        for b in baselines:
            per_base[b].append(
                ev._run_single_baseline_simulation(b, num_drones=6, num_victims=8, fault_prob=0.35, comm_rel=0.90, duration=30, seed=s, disaster_severity="MEDIUM")
            )

    metrics = [
        "detectionPrecision", "detectionRecall", "f1Score",
        "victimDetectionRate", "areaCoveragePct",
        "taskReassignmentRate", "taskRecoveryRate", "unresolvedTasks",
        "compositePerformanceScore", "energyConsumptionJoules", "commOverheadMsgs",
        "modelInferenceTimeMs", "diagnosticPipelineTimeMs",
    ]

    summary = {}
    for b in baselines:
        runs = per_base[b]
        agg_hist: Dict[str, int] = {}
        for r in runs:
            for rk, rv in r.get("rejectionHistogram", {}).items():
                agg_hist[rk] = agg_hist.get(rk, 0) + int(rv)
        summary[b] = {
            mk: _mean_std_ci95([float(r[mk]) for r in runs]) for mk in metrics
        }
        summary[b]["aggregated_rejection_histogram"] = agg_hist

    # Paired stats: D vs C and D vs A
    prop_runs = per_base["D_PROPOSED_CONFIDENCE_AWARE"]
    paired_comparisons = {}
    for comp in ["A_FIXED_ROLES", "B_ANOMALY_ONLY", "C_BASIC_ADAPTATION"]:
        base_runs = per_base[comp]
        comp_stats = {}
        for mk in ["compositePerformanceScore", "taskReassignmentRate", "victimDetectionRate", "areaCoveragePct", "energyConsumptionJoules"]:
            p_vals = [float(r[mk]) for r in prop_runs]
            b_vals = [float(r[mk]) for r in base_runs]
            diffs = [p - b for p, b in zip(p_vals, b_vals)]
            sd_diff = statistics.stdev(diffs) if len(diffs) > 1 else 0.0
            cohens_d = (statistics.mean(diffs) / sd_diff) if sd_diff > 1e-9 else 0.0
            t_p, w_p = None, None
            if scipy_stats is not None and sd_diff > 1e-9:
                t_res = scipy_stats.ttest_rel(p_vals, b_vals)
                t_p = round(float(t_res.pvalue), 6) if not math.isnan(t_res.pvalue) else None
                try:
                    w_res = scipy_stats.wilcoxon(p_vals, b_vals)
                    w_p = round(float(w_res.pvalue), 6) if not math.isnan(w_res.pvalue) else None
                except Exception:
                    w_p = None
            comp_stats[mk] = {
                "mean_diff": round(statistics.mean(diffs), 3),
                "cohens_d": round(cohens_d, 3),
                "paired_ttest_p": t_p,
                "wilcoxon_p": w_p,
            }
        paired_comparisons[f"D_vs_{comp}"] = comp_stats

    return {
        "num_seeds": num_seeds,
        "seeds": seeds,
        "baselines": summary,
        "paired_comparisons": paired_comparisons,
    }


def run_all_v2_evaluations() -> Dict[str, Any]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest = generate_experiment_manifest(OUT_DIR / "experiment_manifest.json")
    ood = run_ood_generalization_eval()
    cpu_lat = run_cpu_edge_latency_benchmark()
    swarm_12 = run_12_seed_swarm_benchmark(num_seeds=12)

    full_report = {
        "git_commit": manifest["git_commit"],
        "tcn_checkpoint_sha256": manifest["checkpoints"]["swarm_health_tcn"]["sha256"],
        "ood_generalization": ood,
        "cpu_edge_latency": cpu_lat,
        "swarm_12_seed_benchmark": swarm_12,
    }
    (OUT_DIR / "v2_full_evaluation_report.json").write_text(json.dumps(full_report, indent=2), encoding="utf-8")
    return full_report


if __name__ == "__main__":
    rep = run_all_v2_evaluations()
    print("OOD:", json.dumps(rep["ood_generalization"], indent=2))
    print("CPU Latency:", json.dumps(rep["cpu_edge_latency"]["full_fault_diagnosis_pipeline"], indent=2))
    print("12-Seed D vs C:", json.dumps({
        "D_reassignment": rep["swarm_12_seed_benchmark"]["baselines"]["D_PROPOSED_CONFIDENCE_AWARE"]["taskReassignmentRate"],
        "C_reassignment": rep["swarm_12_seed_benchmark"]["baselines"]["C_BASIC_ADAPTATION"]["taskReassignmentRate"],
        "D_composite": rep["swarm_12_seed_benchmark"]["baselines"]["D_PROPOSED_CONFIDENCE_AWARE"]["compositePerformanceScore"],
        "C_composite": rep["swarm_12_seed_benchmark"]["baselines"]["C_BASIC_ADAPTATION"]["compositePerformanceScore"],
    }, indent=2))
