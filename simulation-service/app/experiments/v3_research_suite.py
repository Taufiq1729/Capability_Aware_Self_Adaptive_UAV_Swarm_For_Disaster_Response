import os
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

import json
import math
import platform
import random
import statistics
import time
from pathlib import Path
from typing import Dict, Any, List, Tuple

import numpy as np
import torch
import torch.nn as nn
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.metrics import f1_score, accuracy_score, mean_absolute_error, precision_score, recall_score, confusion_matrix

from app.edge_ai.dataset_generator import (
    DEFAULT_DATA_DIR,
    FAULT_COMPONENTS,
    OOD_REGIMES,
    extract_telemetry_features,
)
from app.edge_ai.torch_health_model import PyTorchHealthEvaluator, SwarmHealthTCN, DEFAULT_TCN_CKPT
from app.edge_ai.train_tcn import train_tcn_model, evaluate_model_on_split, compute_ece_and_brier
from app.edge_ai.fault_diagnoser import EdgeFaultDiagnoser
from app.edge_ai.anomaly_detector import EdgeAnomalyDetector
from app.edge_ai.capability_estimator import CapabilityEstimator
from app.adaptation.role_selector import SafetyConstrainedRoleSelector
from app.telemetry.generator import TelemetryGenerator
from app.experiments.evaluator import ResearchExperimentEvaluator, _mean_std_ci95
from app.experiments.manifest import generate_experiment_manifest
import hashlib

def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""

try:
    from scipy import stats as scipy_stats
except Exception:
    scipy_stats = None

OUT_DIR = Path(__file__).resolve().parent / "outputs"


def _paired_bootstrap_ci(values: List[float], bounded_0_100: bool = False, n_boot: int = 2000, seed: int = 42) -> Dict[str, float]:
    arr = np.asarray(values, dtype=np.float64)
    n = len(arr)
    if n == 0:
        return {"mean": 0.0, "std": 0.0, "ci_95_low": 0.0, "ci_95_high": 0.0, "n": 0}
    mean_v = float(np.mean(arr))
    std_v = float(np.std(arr, ddof=1)) if n > 1 else 0.0
    if n == 1:
        lo, hi = mean_v, mean_v
    else:
        rng = np.random.default_rng(seed)
        boots = rng.choice(arr, size=(n_boot, n), replace=True).mean(axis=1)
        lo = float(np.percentile(boots, 2.5))
        hi = float(np.percentile(boots, 97.5))
    if bounded_0_100:
        lo = max(0.0, lo)
        hi = min(100.0, hi)
    return {
        "mean": round(mean_v, 3),
        "std": round(std_v, 3),
        "ci_95_low": round(lo, 3),
        "ci_95_high": round(hi, 3),
        "n": n,
    }


def _holm_bonferroni(p_values: List[float]) -> List[float]:
    m = len(p_values)
    indexed = sorted(enumerate(p_values), key=lambda x: x[1])
    adjusted = [1.0] * m
    prev_max = 0.0
    for rank, (idx, p) in enumerate(indexed):
        adj = min(1.0, p * (m - rank))
        adj = max(prev_max, adj)
        prev_max = adj
        adjusted[idx] = round(float(adj), 6)
    return adjusted


def _latency_stats(times_ms: List[float]) -> Dict[str, float]:
    arr = np.asarray(times_ms, dtype=np.float64)
    return {
        "mean_ms": round(float(np.mean(arr)), 4),
        "median_ms": round(float(np.median(arr)), 4),
        "p95_ms": round(float(np.percentile(arr, 95)), 4),
        "p99_ms": round(float(np.percentile(arr, 99)), 4),
    }


def run_locked_ood_evaluation() -> Dict[str, Any]:
    """Evaluates the saved V3 TCN checkpoint on the locked OOD Test Set (1,860 windows, 10 regimes)."""
    meta = json.loads((DEFAULT_DATA_DIR / "metadata.json").read_text(encoding="utf-8"))
    ood_test = dict(np.load(DEFAULT_DATA_DIR / "ood_test.npz"))
    id_test = dict(np.load(DEFAULT_DATA_DIR / "test.npz"))
    norm_mean = np.array(meta["norm_mean"], dtype=np.float32)
    norm_std = np.maximum(np.array(meta["norm_std"], dtype=np.float32), 1e-5)

    X_ood = (ood_test["X"] - norm_mean) / norm_std
    X_id = (id_test["X"] - norm_mean) / norm_std

    ckpt = torch.load(DEFAULT_TCN_CKPT, map_location="cpu", weights_only=False)
    env_out_dim = int(ckpt.get("env_out_dim", 2))
    model = SwarmHealthTCN(num_features=18, num_components=7, env_out_dim=env_out_dim)
    model.load_state_dict(ckpt["model_state_dict"])
    model.eval()

    fault_temps = np.array(ckpt.get("fault_temps", [1.0] * 7), dtype=np.float32)
    fault_ths = np.array(ckpt.get("fault_thresholds", [0.5] * 7), dtype=np.float32)
    temp_sev = float(ckpt.get("temperature_sev", 1.0))

    ood_res = evaluate_model_on_split(
        model, X_ood, ood_test, torch.device("cpu"),
        temp_sev=temp_sev, fault_temps=fault_temps, fault_thresholds=fault_ths, env_out_dim=env_out_dim,
    )
    id_res = evaluate_model_on_split(
        model, X_id, id_test, torch.device("cpu"),
        temp_sev=temp_sev, fault_temps=fault_temps, fault_thresholds=fault_ths, env_out_dim=env_out_dim,
    )

    # OOD confidence & entropy discrimination
    def _entropy_and_conf(s_logits: torch.Tensor) -> Tuple[float, float]:
        probs = torch.softmax(s_logits / max(0.1, temp_sev), dim=-1).numpy()
        p_clip = np.clip(probs, 1e-7, 1.0)
        ent = -np.sum(p_clip * np.log(p_clip), axis=1)
        conf = np.max(probs, axis=1)
        return round(float(np.mean(ent)), 4), round(float(np.mean(conf)), 4)

    id_ent, id_conf = _entropy_and_conf(id_res["_s_logits"])
    ood_ent, ood_conf = _entropy_and_conf(ood_res["_s_logits"])

    # Per-regime OOD breakdown
    tags = ood_test["scenario_tags"]
    f_probs = torch.sigmoid(ood_res["_f_logits"] / torch.from_numpy(fault_temps)).numpy()
    f_preds = (f_probs >= fault_ths).astype(np.int64)
    y_fault = ood_test["y_fault"].astype(np.int64)
    per_regime = {}
    for reg in OOD_REGIMES:
        mask = tags == reg
        if mask.sum() > 0:
            per_regime[reg] = {
                "windows": int(mask.sum()),
                "micro_f1": round(float(f1_score(y_fault[mask], f_preds[mask], average="micro", zero_division=0)), 4),
                "recall_micro": round(float(recall_score(y_fault[mask], f_preds[mask], average="micro", zero_division=0)), 4),
            }

    for d in (ood_res, id_res):
        d.pop("_f_logits", None)
        d.pop("_s_logits", None)
        d.pop("_e_logits", None)

    return {
        "ood_windows": int(len(X_ood)),
        "id_test_metrics": id_res,
        "ood_test_metrics": ood_res,
        "ood_per_regime": per_regime,
        "uncertainty_discrimination": {
            "id_mean_entropy": id_ent,
            "ood_mean_entropy": ood_ent,
            "id_mean_max_conf": id_conf,
            "ood_mean_max_conf": ood_conf,
            "entropy_separation": round(ood_ent - id_ent, 4),
        },
    }


def run_loss_and_ablation_study() -> Dict[str, Any]:
    """Compares multi-label losses on Val, 5-seed TCN stability, and Random Forest comparison."""
    meta = json.loads((DEFAULT_DATA_DIR / "metadata.json").read_text(encoding="utf-8"))
    norm_mean = np.array(meta["norm_mean"], dtype=np.float32)
    norm_std = np.maximum(np.array(meta["norm_std"], dtype=np.float32), 1e-5)

    loss_results = {}
    for loss_type in ["bce", "weighted_bce", "focal", "asymmetric"]:
        res = train_tcn_model(epochs=5, batch_size=512, seed=42, fault_loss_type=loss_type, save_checkpoint=False, train_subsample_stride=4)
        loss_results[loss_type] = {
            "val_fault_macro_f1": res["best_val"]["fault_macro_f1"],
            "val_fault_recall_macro": res["best_val"]["fault_recall_macro"],
            "val_health_mae": res["best_val"]["health_mae"],
        }

    # 5-seed stability of the V3 configuration
    seed_runs = []
    for s in [42, 43, 44, 45, 46]:
        r = train_tcn_model(epochs=5, batch_size=512, seed=s, fault_loss_type="weighted_bce", save_checkpoint=False, train_subsample_stride=4)
        seed_runs.append({
            "seed": s,
            "test_fault_macro_f1": r["test"]["fault_macro_f1"],
            "test_severity_accuracy": r["test"]["severity_accuracy"],
            "test_health_mae": r["test"]["health_mae"],
            "test_ece_after": r["test"]["ece_after"],
        })

    # Random Forest tabular baseline on last-step features (subsampled for speed)
    train_npz = dict(np.load(DEFAULT_DATA_DIR / "train.npz"))
    test_npz = dict(np.load(DEFAULT_DATA_DIR / "test.npz"))
    ood_npz = dict(np.load(DEFAULT_DATA_DIR / "ood_test.npz"))
    X_tr_rf = ((train_npz["X"][:, -1, :] - norm_mean) / norm_std)[::4]
    y_tr_flt = train_npz["y_fault"][::4]
    y_tr_sev = train_npz["y_severity"][::4]
    y_tr_hlth = train_npz["y_health"][::4]

    X_te_rf = (test_npz["X"][:, -1, :] - norm_mean) / norm_std
    X_ood_rf = (ood_npz["X"][:, -1, :] - norm_mean) / norm_std

    rf_flt = RandomForestClassifier(n_estimators=60, max_depth=16, random_state=42, n_jobs=-1)
    rf_flt.fit(X_tr_rf, y_tr_flt)
    rf_sev = RandomForestClassifier(n_estimators=60, max_depth=16, random_state=42, n_jobs=-1)
    rf_sev.fit(X_tr_rf, y_tr_sev)
    rf_hlth = RandomForestRegressor(n_estimators=60, max_depth=16, random_state=42, n_jobs=-1)
    rf_hlth.fit(X_tr_rf, y_tr_hlth)

    return {
        "loss_comparison_val": loss_results,
        "five_seed_tcn_stability": {
            "runs": seed_runs,
            "fault_macro_f1": _mean_std_ci95([r["test_fault_macro_f1"] for r in seed_runs]),
            "severity_accuracy": _mean_std_ci95([r["test_severity_accuracy"] for r in seed_runs]),
            "health_mae": _mean_std_ci95([r["test_health_mae"] for r in seed_runs]),
        },
        "random_forest_comparison": {
            "id_fault_macro_f1": round(float(f1_score(test_npz["y_fault"], rf_flt.predict(X_te_rf), average="macro", zero_division=0)), 4),
            "id_severity_accuracy": round(float(accuracy_score(test_npz["y_severity"], rf_sev.predict(X_te_rf))), 4),
            "id_health_mae": round(float(mean_absolute_error(test_npz["y_health"], rf_hlth.predict(X_te_rf))), 4),
            "ood_fault_macro_f1": round(float(f1_score(ood_npz["y_fault"], rf_flt.predict(X_ood_rf), average="macro", zero_division=0)), 4),
            "ood_severity_accuracy": round(float(accuracy_score(ood_npz["y_severity"], rf_sev.predict(X_ood_rf))), 4),
            "ood_health_mae": round(float(mean_absolute_error(ood_npz["y_health"], rf_hlth.predict(X_ood_rf))), 4),
        },
    }


def run_edge_latency_benchmark(warmup: int = 60, repeats: int = 1000) -> Dict[str, Any]:
    """Phase 7: CPU edge inference benchmark (batch_size=1, cpu_threads=1, 1,000 repeats)."""
    torch.set_num_threads(1)
    evaluator = PyTorchHealthEvaluator(cpu_threads=1)
    diagnoser = EdgeFaultDiagnoser("LAT-BENCH")
    anomaly_det = EdgeAnomalyDetector("LAT-BENCH")
    cap_est = CapabilityEstimator("LAT-BENCH")
    role_sel = SafetyConstrainedRoleSelector("LAT-BENCH")
    tgen = TelemetryGenerator("LAT-BENCH")

    tel_sample = tgen.step(local_smoke_density=0.25, flight_speed=12.0)
    for _ in range(30):
        evaluator.extract_sequence_tensor(tel_sample)
        diagnoser.torch_evaluator.extract_sequence_tensor(tel_sample)
    x_dummy = evaluator.extract_sequence_tensor(tel_sample)

    # Dynamic INT8 quantized model benchmark
    q_model = torch.quantization.quantize_dynamic(evaluator.model, {nn.Linear}, dtype=torch.qint8)
    q_model.eval()

    for _ in range(warmup):
        with torch.inference_mode():
            _ = evaluator.model(x_dummy)
            _ = q_model(x_dummy)
        _ = evaluator.evaluate(tel_sample, mc_samples=1)

    t_feat, t_buf, t_model, t_qmodel, t_mc1, t_mc5, t_diag, t_full = [], [], [], [], [], [], [], []
    for _ in range(repeats):
        t0 = time.perf_counter()
        _ = extract_telemetry_features(tel_sample)
        t_feat.append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        _ = evaluator.extract_sequence_tensor(tel_sample)
        t_buf.append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        with torch.inference_mode():
            _ = evaluator.model(x_dummy)
        t_model.append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        with torch.inference_mode():
            _ = q_model(x_dummy)
        t_qmodel.append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        _ = evaluator.evaluate(tel_sample, mc_samples=1)
        t_mc1.append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        _ = diagnoser.assess_fault(tel_sample, {"is_anomalous": False}, mc_samples=1)
        t_diag.append((time.perf_counter() - t0) * 1000.0)

        t0 = time.perf_counter()
        anom = anomaly_det.process(tel_sample)
        diag = diagnoser.assess_fault(tel_sample, anom)
        cap = cap_est.estimate(tel_sample, diag)["capability_vector"]
        _ = role_sel.select_best_role("Search and exploration", cap, tel_sample["battery"]["remaining_pct"], diagnostic_confidence=diag["diagnostic_confidence"])
        t_full.append((time.perf_counter() - t0) * 1000.0)

    for _ in range(200):
        t0 = time.perf_counter()
        _ = evaluator.evaluate(tel_sample, mc_samples=5)
        t_mc5.append((time.perf_counter() - t0) * 1000.0)

    diag_stats = _latency_stats(t_diag)
    full_stats = _latency_stats(t_full)
    return {
        "hardware_env": {
            "os": platform.platform(),
            "cpu": platform.processor(),
            "torch_version": torch.__version__,
            "torch_num_threads": torch.get_num_threads(),
            "batch_size": 1,
            "warmup": warmup,
            "repeats": repeats,
        },
        "control_loop_deadline_ms": 100.0,
        "feature_preprocessing": _latency_stats(t_feat),
        "rolling_window_construction": _latency_stats(t_buf),
        "model_only_fp32": _latency_stats(t_model),
        "model_only_int8_dynamic": _latency_stats(t_qmodel),
        "single_pass_mc1": _latency_stats(t_mc1),
        "uncertainty_mc5": _latency_stats(t_mc5),
        "event_triggered_diagnosis_pipeline": diag_stats,
        "complete_uav_decision_pipeline": full_stats,
        "meets_10hz_deadline_p99": bool(full_stats["p99_ms"] < 100.0),
    }


def run_15_seed_mission_and_policies() -> Dict[str, Any]:
    """Phase 5, 6, 8: 15-seed matched swarm benchmark + Holm correction + 3 auction policies."""
    ev = ResearchExperimentEvaluator()
    seeds = list(range(42, 57))  # 15 matched seeds
    baselines = ["A_FIXED_ROLES", "B_ANOMALY_ONLY", "C_BASIC_ADAPTATION", "D_PROPOSED_CONFIDENCE_AWARE"]
    per_seed = {b: [] for b in baselines}

    for s in seeds:
        for b in baselines:
            per_seed[b].append(
                ev._run_single_baseline_simulation(
                    baseline=b, num_drones=5, num_victims=8, fault_prob=0.65,
                    comm_rel=0.90, duration=30, seed=s, disaster_severity="HIGH",
                )
            )

    bounded_metrics = {"victimDetectionRate", "areaCoveragePct", "taskReassignmentRate", "taskRecoveryRate", "compositePerformanceScore"}
    all_metrics = [
        "victimDetectionRate", "areaCoveragePct", "taskReassignmentRate", "taskRecoveryRate",
        "compositePerformanceScore", "energyConsumptionJoules", "unresolvedTasks",
        "auctionAttempts", "firstAttemptTransfers", "successfulRetries", "roleTransitions", "safetyViolations",
    ]

    summary = {}
    for b in baselines:
        summary[b] = {}
        for m in all_metrics:
            vals = [float(r.get(m, 0.0)) for r in per_seed[b]]
            summary[b][m] = _paired_bootstrap_ci(vals, bounded_0_100=(m in bounded_metrics))

    # Paired comparisons + Holm correction across family of comparisons
    comp_targets = ["A_FIXED_ROLES", "B_ANOMALY_ONLY", "C_BASIC_ADAPTATION"]
    comp_metrics = ["compositePerformanceScore", "taskReassignmentRate", "victimDetectionRate", "energyConsumptionJoules"]
    raw_tests = []
    for target in comp_targets:
        for m in comp_metrics:
            d_vals = np.array([float(r[m]) for r in per_seed["D_PROPOSED_CONFIDENCE_AWARE"]])
            b_vals = np.array([float(r[m]) for r in per_seed[target]])
            diff = d_vals - b_vals
            sd = float(np.std(diff, ddof=1)) if len(diff) > 1 else 0.0
            cohens_d = float(np.mean(diff) / sd) if sd > 1e-9 else 0.0
            p_val = float(scipy_stats.ttest_rel(d_vals, b_vals).pvalue) if (scipy_stats and sd > 1e-9) else 1.0
            raw_tests.append({
                "comparison": f"D_vs_{target}",
                "metric": m,
                "mean_diff": round(float(np.mean(diff)), 3),
                "cohens_d": round(cohens_d, 3),
                "raw_p": round(p_val, 6),
            })

    holm_ps = _holm_bonferroni([t["raw_p"] for t in raw_tests])
    for t, hp in zip(raw_tests, holm_ps):
        t["holm_adjusted_p"] = hp

    # Phase 6: 3-policy auction comparison on 8 seeds
    policy_summary = {}
    for pol in ["confidence_aware", "capability_dominant", "risk_energy_aware"]:
        runs = [
            ev._run_single_baseline_simulation(
                baseline="D_PROPOSED_CONFIDENCE_AWARE", num_drones=5, num_victims=8,
                fault_prob=0.65, comm_rel=0.90, duration=30, seed=s, disaster_severity="HIGH",
                auction_policy=pol,
            )
            for s in seeds[:8]
        ]
        policy_summary[pol] = {
            "compositePerformanceScore": _paired_bootstrap_ci([r["compositePerformanceScore"] for r in runs], bounded_0_100=True),
            "taskReassignmentRate": _paired_bootstrap_ci([r["taskReassignmentRate"] for r in runs], bounded_0_100=True),
            "energyConsumptionJoules": _paired_bootstrap_ci([r["energyConsumptionJoules"] for r in runs]),
            "safetyViolations": sum(r["safetyViolations"] for r in runs),
        }

    return {
        "num_seeds": len(seeds),
        "seeds": seeds,
        "baselines": summary,
        "holm_paired_comparisons": raw_tests,
        "auction_policy_comparison": policy_summary,
        "per_seed_D_vs_C": [
            {
                "seed": s,
                "D_composite": d["compositePerformanceScore"],
                "C_composite": c["compositePerformanceScore"],
                "D_reassignment": d["taskReassignmentRate"],
                "C_reassignment": c["taskReassignmentRate"],
                "D_energy": d["energyConsumptionJoules"],
                "C_energy": c["energyConsumptionJoules"],
            }
            for s, d, c in zip(seeds, per_seed["D_PROPOSED_CONFIDENCE_AWARE"], per_seed["C_BASIC_ADAPTATION"])
        ],
    }


def run_multistorey_generalization() -> Dict[str, Any]:
    """Phase 9: Full-system generalization across severities/storeys and fleet sizes."""
    ev = ResearchExperimentEvaluator()
    configs = [
        {"label": "2storey_3uav_LOW", "severity": "LOW", "num_drones": 3, "num_victims": 6},
        {"label": "3storey_5uav_MEDIUM", "severity": "MEDIUM", "num_drones": 5, "num_victims": 8},
        {"label": "5storey_7uav_HIGH", "severity": "HIGH", "num_drones": 7, "num_victims": 10},
    ]
    results = {}
    for cfg in configs:
        d_runs = [
            ev._run_single_baseline_simulation(
                baseline="D_PROPOSED_CONFIDENCE_AWARE", num_drones=cfg["num_drones"],
                num_victims=cfg["num_victims"], fault_prob=0.65, comm_rel=0.85,
                duration=28, seed=100 + i, disaster_severity=cfg["severity"],
            )
            for i in range(4)
        ]
        c_runs = [
            ev._run_single_baseline_simulation(
                baseline="C_BASIC_ADAPTATION", num_drones=cfg["num_drones"],
                num_victims=cfg["num_victims"], fault_prob=0.65, comm_rel=0.85,
                duration=28, seed=100 + i, disaster_severity=cfg["severity"],
            )
            for i in range(4)
        ]
        results[cfg["label"]] = {
            "D_composite": _paired_bootstrap_ci([r["compositePerformanceScore"] for r in d_runs], bounded_0_100=True),
            "C_composite": _paired_bootstrap_ci([r["compositePerformanceScore"] for r in c_runs], bounded_0_100=True),
            "D_energy_J": _paired_bootstrap_ci([r["energyConsumptionJoules"] for r in d_runs]),
            "C_energy_J": _paired_bootstrap_ci([r["energyConsumptionJoules"] for r in c_runs]),
            "D_safety_violations": sum(r["safetyViolations"] for r in d_runs),
        }
    return results


def run_all_v3_evaluations() -> Dict[str, Any]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest = generate_experiment_manifest(OUT_DIR / "v3_experiment_manifest.json")
    manifest["ood_test_npz_sha256"] = _file_sha256(DEFAULT_DATA_DIR / "ood_test.npz")
    manifest["ood_dev_npz_sha256"] = _file_sha256(DEFAULT_DATA_DIR / "ood_dev.npz")
    (OUT_DIR / "v3_experiment_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    ood_eval = run_locked_ood_evaluation()
    ablation_eval = run_loss_and_ablation_study()
    latency_eval = run_edge_latency_benchmark()
    mission_eval = run_15_seed_mission_and_policies()
    multistorey_eval = run_multistorey_generalization()

    report = {
        "version": "3.0",
        "git_commit": manifest.get("git_commit"),
        "tcn_checkpoint_sha256": manifest.get("checkpoints", {}).get("swarm_health_tcn", {}).get("sha256"),
        "locked_ood_evaluation": ood_eval,
        "loss_ablation_and_rf": ablation_eval,
        "edge_latency_benchmark": latency_eval,
        "mission_15_seed_benchmark": mission_eval,
        "multistorey_generalization": multistorey_eval,
    }
    (OUT_DIR / "v3_full_evaluation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = run_all_v3_evaluations()
    print("OOD Test:", json.dumps({
        "ood_windows": rep["locked_ood_evaluation"]["ood_windows"],
        "ood_fault_macro_f1": rep["locked_ood_evaluation"]["ood_test_metrics"]["fault_macro_f1"],
        "ood_health_mae": rep["locked_ood_evaluation"]["ood_test_metrics"]["health_mae"],
        "ood_severity_accuracy": rep["locked_ood_evaluation"]["ood_test_metrics"]["severity_accuracy"],
        "env_multilabel": rep["locked_ood_evaluation"]["ood_test_metrics"]["env_multilabel_metrics"],
    }, indent=2))
    print("Latency (ms):", json.dumps({
        "model_fp32": rep["edge_latency_benchmark"]["model_only_fp32"],
        "single_pass_mc1": rep["edge_latency_benchmark"]["single_pass_mc1"],
        "event_diag_pipeline": rep["edge_latency_benchmark"]["event_triggered_diagnosis_pipeline"],
        "full_uav_pipeline": rep["edge_latency_benchmark"]["complete_uav_decision_pipeline"],
    }, indent=2))
    print("15-Seed D vs C:", json.dumps({
        "D_composite": rep["mission_15_seed_benchmark"]["baselines"]["D_PROPOSED_CONFIDENCE_AWARE"]["compositePerformanceScore"],
        "C_composite": rep["mission_15_seed_benchmark"]["baselines"]["C_BASIC_ADAPTATION"]["compositePerformanceScore"],
        "D_reassignment": rep["mission_15_seed_benchmark"]["baselines"]["D_PROPOSED_CONFIDENCE_AWARE"]["taskReassignmentRate"],
        "C_reassignment": rep["mission_15_seed_benchmark"]["baselines"]["C_BASIC_ADAPTATION"]["taskReassignmentRate"],
        "D_energy": rep["mission_15_seed_benchmark"]["baselines"]["D_PROPOSED_CONFIDENCE_AWARE"]["energyConsumptionJoules"],
        "C_energy": rep["mission_15_seed_benchmark"]["baselines"]["C_BASIC_ADAPTATION"]["energyConsumptionJoules"],
    }, indent=2))
