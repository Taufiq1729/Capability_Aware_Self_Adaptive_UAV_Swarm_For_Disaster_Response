import os
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

import json
import platform
import time
import tracemalloc
from pathlib import Path
from typing import Dict, Any, List, Tuple

import numpy as np
import torch
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)

from app.edge_ai.dataset_generator import DEFAULT_DATA_DIR, FAULT_COMPONENTS, OOD_REGIMES
from app.edge_ai.torch_health_model import SwarmHealthTCN, DEFAULT_TCN_CKPT
from app.agents.uav_agent import UAVAgent
from app.telemetry.generator import TelemetryGenerator
from app.experiments.evaluator import ResearchExperimentEvaluator
from app.experiments.v3_research_suite import _paired_bootstrap_ci, _holm_bonferroni, _latency_stats
from app.experiments.manifest import generate_experiment_manifest

try:
    from scipy import stats as scipy_stats
except Exception:
    scipy_stats = None

OUT_DIR = Path(__file__).resolve().parent / "outputs"
V2_CKPT = OUT_DIR / "v2_locked_baseline" / "swarm_health_tcn_v2.pt"
V3_CKPT = OUT_DIR / "v3_locked_baseline" / "swarm_health_tcn.pt"


def evaluate_ckpt_on_ood(ckpt_path: Path, ood_npz: Dict[str, np.ndarray], label: str) -> Dict[str, Any]:
    ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    env_dim = int(ckpt.get("env_out_dim", 3))
    model = SwarmHealthTCN(num_features=18, num_components=7, env_out_dim=env_dim)
    model.load_state_dict(ckpt["model_state_dict"])
    model.eval()

    mean = np.array(ckpt["norm_mean"], dtype=np.float32)
    std = np.maximum(np.array(ckpt["norm_std"], dtype=np.float32), 1e-5)
    Xn = (ood_npz["X"] - mean) / std
    with torch.inference_mode():
        fl, sl, hp, _ = model(torch.from_numpy(Xn))

    ft = torch.tensor(ckpt.get("fault_temps", [1.0] * 7), dtype=torch.float32)
    ths = np.array(ckpt.get("fault_thresholds", [0.5] * 7), dtype=np.float32)
    fp = torch.sigmoid(fl / ft).numpy()
    fpred = (fp >= ths).astype(int)
    t_sev = float(ckpt.get("temperature_sev", 1.0))
    spred = np.argmax(torch.softmax(sl / max(0.1, t_sev), dim=-1).numpy(), axis=1)
    hpred = hp.numpy()

    yf = ood_npz["y_fault"].astype(int)
    ys = ood_npz["y_severity"].astype(int)
    yh = ood_npz["y_health"]
    tags = ood_npz["scenario_tags"]

    per_comp = {}
    for i, c in enumerate(FAULT_COMPONENTS):
        tn, fp_c, fn_c, tp_c = confusion_matrix(yf[:, i], fpred[:, i], labels=[0, 1]).ravel()
        per_comp[c] = {
            "precision": round(float(precision_score(yf[:, i], fpred[:, i], zero_division=0)), 4),
            "recall": round(float(recall_score(yf[:, i], fpred[:, i], zero_division=0)), 4),
            "f1": round(float(f1_score(yf[:, i], fpred[:, i], zero_division=0)), 4),
            "tp": int(tp_c), "fp": int(fp_c), "fn": int(fn_c), "tn": int(tn),
        }

    per_regime = {}
    for reg in OOD_REGIMES:
        mask = tags == reg
        if mask.sum() > 0:
            per_regime[reg] = {
                "windows": int(mask.sum()),
                "micro_f1": round(float(f1_score(yf[mask], fpred[mask], average="micro", zero_division=0)), 4),
                "recall_micro": round(float(recall_score(yf[mask], fpred[mask], average="micro", zero_division=0)), 4),
                "severity_acc": round(float(accuracy_score(ys[mask], spred[mask])), 4),
                "health_mae": round(float(mean_absolute_error(yh[mask], hpred[mask])), 4),
            }

    return {
        "label": label,
        "windows": int(len(Xn)),
        "fault_macro_f1": round(float(f1_score(yf, fpred, average="macro", zero_division=0)), 4),
        "fault_micro_f1": round(float(f1_score(yf, fpred, average="micro", zero_division=0)), 4),
        "fault_macro_prec": round(float(precision_score(yf, fpred, average="macro", zero_division=0)), 4),
        "fault_macro_rec": round(float(recall_score(yf, fpred, average="macro", zero_division=0)), 4),
        "severity_acc": round(float(accuracy_score(ys, spred)), 4),
        "severity_macro_f1": round(float(f1_score(ys, spred, average="macro", zero_division=0)), 4),
        "severity_confusion_matrix": confusion_matrix(ys, spred, labels=[0, 1, 2]).tolist(),
        "health_mae": round(float(mean_absolute_error(yh, hpred)), 4),
        "health_rmse": round(float(np.sqrt(mean_squared_error(yh, hpred))), 4),
        "per_component": per_comp,
        "per_regime": per_regime,
    }


def run_ood_detector_evaluation(ckpt_path: Path = DEFAULT_TCN_CKPT) -> Dict[str, Any]:
    """Objective 6: Dedicated OOD detection evaluation (AUROC, AUPR, FPR@95TPR, MC variance).
    Operating threshold is selected strictly on val.npz vs ood_dev.npz (never ood_test.npz).
    """
    ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    env_dim = int(ckpt.get("env_out_dim", 2))
    model = SwarmHealthTCN(num_features=18, num_components=7, env_out_dim=env_dim)
    model.load_state_dict(ckpt["model_state_dict"])
    mean = np.array(ckpt["norm_mean"], dtype=np.float32)
    std = np.maximum(np.array(ckpt["norm_std"], dtype=np.float32), 1e-5)
    t_sev = float(ckpt.get("temperature_sev", 1.0))

    def _scores(X_raw: np.ndarray, mc_samples: int = 5) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        Xn = (X_raw - mean) / std
        model.eval()
        with torch.inference_mode():
            _, sl, _, _ = model(torch.from_numpy(Xn))
            probs = torch.softmax(sl / max(0.1, t_sev), dim=-1).numpy()
        p_clip = np.clip(probs, 1e-7, 1.0)
        entropy = -np.sum(p_clip * np.log(p_clip), axis=1)
        max_conf = np.max(probs, axis=1)

        # MC Dropout variance across 5 passes
        for m in model.modules():
            if isinstance(m, torch.nn.Dropout):
                m.train()
        mc_p = []
        with torch.inference_mode():
            xt = torch.from_numpy(Xn)
            for _ in range(mc_samples):
                _, s_mc, _, _ = model(xt)
                mc_p.append(torch.softmax(s_mc / max(0.1, t_sev), dim=-1).numpy())
        model.eval()
        mc_var = np.mean(np.var(np.stack(mc_p, axis=0), axis=0), axis=1)
        return entropy, max_conf, mc_var

    val_npz = dict(np.load(DEFAULT_DATA_DIR / "val.npz"))
    dev_npz = dict(np.load(DEFAULT_DATA_DIR / "ood_dev.npz"))
    id_test = dict(np.load(DEFAULT_DATA_DIR / "test.npz"))
    ood_test = dict(np.load(DEFAULT_DATA_DIR / "ood_test.npz"))

    # Tune threshold on val vs ood_dev (95% TPR on OOD dev)
    ent_val, _, mc_val = _scores(val_npz["X"][::5])
    ent_dev, _, mc_dev = _scores(dev_npz["X"])
    score_val = ent_val + 2.0 * mc_val
    score_dev = ent_dev + 2.0 * mc_dev
    dev_threshold = float(np.percentile(score_dev, 5.0))  # 95% TPR on OOD dev

    # Evaluate on locked ID test vs OOD test
    ent_id, conf_id, mc_id = _scores(id_test["X"][::5])
    ent_ood, conf_ood, mc_ood = _scores(ood_test["X"])
    score_id = ent_id + 2.0 * mc_id
    score_ood = ent_ood + 2.0 * mc_ood

    y_true = np.concatenate([np.zeros(len(score_id)), np.ones(len(score_ood))])
    y_score = np.concatenate([score_id, score_ood])
    auroc = float(roc_auc_score(y_true, y_score))
    aupr = float(average_precision_score(y_true, y_score))
    fpr, tpr, _ = roc_curve(y_true, y_score)
    idx_95 = int(np.searchsorted(tpr, 0.95))
    fpr_95 = float(fpr[min(idx_95, len(fpr) - 1)])

    per_regime_auroc = {}
    tags = ood_test["scenario_tags"]
    for reg in OOD_REGIMES:
        mask = tags == reg
        if mask.sum() > 0:
            yt_r = np.concatenate([np.zeros(len(score_id)), np.ones(int(mask.sum()))])
            ys_r = np.concatenate([score_id, score_ood[mask]])
            per_regime_auroc[reg] = round(float(roc_auc_score(yt_r, ys_r)), 4)

    return {
        "dev_tuned_threshold": round(dev_threshold, 4),
        "auroc": round(auroc, 4),
        "aupr": round(aupr, 4),
        "fpr_at_95_tpr": round(fpr_95, 4),
        "id_mean_entropy": round(float(np.mean(ent_id)), 4),
        "ood_mean_entropy": round(float(np.mean(ent_ood)), 4),
        "id_mean_mc_variance": round(float(np.mean(mc_id)), 6),
        "ood_mean_mc_variance": round(float(np.mean(mc_ood)), 6),
        "id_mean_confidence": round(float(np.mean(conf_id)), 4),
        "ood_mean_confidence": round(float(np.mean(conf_ood)), 4),
        "per_regime_auroc": per_regime_auroc,
    }


def run_fleet_scale_latency_benchmark(fleet_sizes: List[int] = None, steps: int = 35) -> Dict[str, Any]:
    """Objective 7: Fleet-scale real-time benchmark across 1, 3, 5, 7, 12 UAVs under actual simulation load."""
    fleet_sizes = fleet_sizes or [1, 3, 5, 7, 12]
    torch.set_num_threads(1)
    conditions = ["normal", "single_fault", "compound_faults", "event_triggered_mc"]
    results = {}

    for n_uav in fleet_sizes:
        results[f"{n_uav}_uavs"] = {}
        for cond in conditions:
            drones = [UAVAgent(f"FLT-{i}", 100.0 + i * 30.0, 150.0, "Search and exploration") for i in range(n_uav)]
            # Warmup
            for d in drones:
                tel = d.telemetry_gen.step(local_smoke_density=0.1, flight_speed=10.0)
                d.fault_diagnoser.torch_evaluator.evaluate(tel, mc_samples=1)

            if cond == "single_fault":
                drones[0].telemetry_gen.inject_fault("rgb_camera", "hardware_failure", severity=0.85)
            elif cond == "compound_faults":
                drones[0].telemetry_gen.inject_fault("rgb_camera", "hardware_failure", severity=0.85)
                drones[0].telemetry_gen.inject_fault("motor", "vibration_seizure", severity=0.80)

            per_uav_ms, fleet_step_ms = [], []
            deadline_misses = 0
            tracemalloc.start()
            t_bench0 = time.perf_counter()

            for _ in range(steps):
                t_step0 = time.perf_counter()
                for d in drones:
                    tu0 = time.perf_counter()
                    tel = d.telemetry_gen.step(local_smoke_density=0.15, flight_speed=12.0, current_role=d.current_role)
                    anom = d.anomaly_detector.process(tel)
                    mc = 5 if cond == "event_triggered_mc" else None
                    diag = d.fault_diagnoser.assess_fault(tel, anom, mc_samples=mc)
                    cap = d.capability_estimator.estimate(tel, diag)["capability_vector"]
                    d.role_selector.select_best_role(
                        d.current_role, cap, tel["battery"]["remaining_pct"],
                        diagnostic_confidence=diag["diagnostic_confidence"], scan_outcome=diag,
                    )
                    per_uav_ms.append((time.perf_counter() - tu0) * 1000.0)
                f_ms = (time.perf_counter() - t_step0) * 1000.0
                fleet_step_ms.append(f_ms)
                if f_ms > 100.0:
                    deadline_misses += 1

            total_sec = max(1e-6, time.perf_counter() - t_bench0)
            _, peak_bytes = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            results[f"{n_uav}_uavs"][cond] = {
                "per_uav_latency": _latency_stats(per_uav_ms),
                "fleet_step_latency": _latency_stats(fleet_step_ms),
                "fleet_deadline_misses_100ms": deadline_misses,
                "throughput_uav_steps_per_sec": round((n_uav * steps) / total_sec, 2),
                "peak_memory_mb": round(peak_bytes / (1024.0 * 1024.0), 2),
            }
    return results


def run_v4_15_seed_mission_and_safety() -> Dict[str, Any]:
    """Objectives 4, 5, 9: 15-seed paired mission evaluation, corrected continuity metrics, safety audit, Pareto."""
    ev = ResearchExperimentEvaluator()
    seeds = list(range(42, 57))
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

    bounded = {
        "victimDetectionRate", "areaCoveragePct", "taskReassignmentRate", "taskRecoveryRate",
        "compositePerformanceScore", "handoverSuccessRate", "taskContinuityRate", "v4CorrectedCompositeScore",
    }
    metrics = [
        "victimDetectionRate", "areaCoveragePct", "taskReassignmentRate", "compositePerformanceScore",
        "faultAffectedTasks", "tasksGenuinelyRequiringHandover", "safelyRetainedTasks",
        "validHandoverTransfers", "handoverSuccessRate", "taskContinuityRate", "v4CorrectedCompositeScore",
        "unresolvedTasks", "energyConsumptionJoules", "safetyViolations",
    ]

    summary = {}
    for b in baselines:
        summary[b] = {}
        for m in metrics:
            vals = [float(r.get(m, 0.0)) for r in per_seed[b]]
            summary[b][m] = _paired_bootstrap_ci(vals, bounded_0_100=(m in bounded))

    # Safety violation audit
    safety_audit = {}
    for b in baselines:
        events = [e for r in per_seed[b] for e in r.get("safetyViolationEvents", [])]
        by_type: Dict[str, int] = {}
        uavs = set()
        for e in events:
            vt = e["violation_type"]
            by_type[vt] = by_type.get(vt, 0) + 1
            uavs.add(e["uav_id"])
        safety_audit[b] = {
            "total_violation_drone_steps": len(events),
            "mean_per_seed": round(len(events) / len(seeds), 3),
            "by_type": by_type,
            "unique_uav_ids": sorted(uavs),
        }

    # Holm-corrected paired tests
    comp_targets = ["A_FIXED_ROLES", "B_ANOMALY_ONLY", "C_BASIC_ADAPTATION"]
    comp_metrics = ["compositePerformanceScore", "v4CorrectedCompositeScore", "taskContinuityRate", "energyConsumptionJoules"]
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
    for t, hp in zip(raw_tests, _holm_bonferroni([t["raw_p"] for t in raw_tests])):
        t["holm_adjusted_p"] = hp

    # 3-policy Pareto under common safety contract (8 seeds)
    pareto_policies = {}
    for pol in ["confidence_aware", "risk_energy_aware", "capability_dominant"]:
        runs = [
            ev._run_single_baseline_simulation(
                baseline="D_PROPOSED_CONFIDENCE_AWARE", num_drones=5, num_victims=8,
                fault_prob=0.65, comm_rel=0.90, duration=30, seed=s, disaster_severity="HIGH",
                auction_policy=pol,
            )
            for s in seeds[:8]
        ]
        pareto_policies[pol] = {
            "v4CorrectedCompositeScore": _paired_bootstrap_ci([r["v4CorrectedCompositeScore"] for r in runs], bounded_0_100=True),
            "compositePerformanceScore": _paired_bootstrap_ci([r["compositePerformanceScore"] for r in runs], bounded_0_100=True),
            "taskContinuityRate": _paired_bootstrap_ci([r["taskContinuityRate"] for r in runs], bounded_0_100=True),
            "energyConsumptionJoules": _paired_bootstrap_ci([r["energyConsumptionJoules"] for r in runs]),
            "safetyViolations": sum(r["safetyViolations"] for r in runs),
        }

    return {
        "num_seeds": len(seeds),
        "baselines": summary,
        "safety_audit": safety_audit,
        "holm_paired_comparisons": raw_tests,
        "pareto_policies": pareto_policies,
    }


def run_all_v4_evaluations() -> Dict[str, Any]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest = generate_experiment_manifest(OUT_DIR / "v4_experiment_manifest.json")
    ood_npz = dict(np.load(OUT_DIR / "v3_locked_baseline" / "ood_test.npz"))

    v2_ood = evaluate_ckpt_on_ood(V2_CKPT, ood_npz, "V2_locked_ckpt") if V2_CKPT.exists() else {}
    v3_ood = evaluate_ckpt_on_ood(V3_CKPT, ood_npz, "V3_locked_ckpt") if V3_CKPT.exists() else {}
    v4_ood = evaluate_ckpt_on_ood(DEFAULT_TCN_CKPT, ood_npz, "V4_tcn_ckpt")
    ood_det = run_ood_detector_evaluation(DEFAULT_TCN_CKPT)
    fleet_lat = run_fleet_scale_latency_benchmark()
    mission_v4 = run_v4_15_seed_mission_and_safety()

    report = {
        "version": "4.0",
        "manifest": {
            "git_commit": manifest.get("git_commit"),
            "git_diff_sha256": manifest.get("git_diff_sha256"),
            "tcn_checkpoint_sha256": manifest.get("checkpoints", {}).get("swarm_health_tcn", {}).get("sha256"),
        },
        "fair_v2_v3_v4_ood_comparison": {"v2": v2_ood, "v3": v3_ood, "v4": v4_ood},
        "ood_detector_evaluation": ood_det,
        "fleet_scale_latency": fleet_lat,
        "mission_15_seed_v4": mission_v4,
    }
    (OUT_DIR / "v4_full_evaluation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = run_all_v4_evaluations()
    print("V2/V3/V4 OOD Macro-F1:", {
        k: rep["fair_v2_v3_v4_ood_comparison"][k].get("fault_macro_f1")
        for k in ("v2", "v3", "v4")
    })
    print("V2/V3/V4 OOD Sev Acc:", {
        k: rep["fair_v2_v3_v4_ood_comparison"][k].get("severity_acc")
        for k in ("v2", "v3", "v4")
    })
    print("V2/V3/V4 OOD Health MAE:", {
        k: rep["fair_v2_v3_v4_ood_comparison"][k].get("health_mae")
        for k in ("v2", "v3", "v4")
    })
    print("OOD Detector:", json.dumps(rep["ood_detector_evaluation"], indent=2))
    print("Mission V4 (D vs C):", json.dumps({
        "D_continuity": rep["mission_15_seed_v4"]["baselines"]["D_PROPOSED_CONFIDENCE_AWARE"]["taskContinuityRate"],
        "C_continuity": rep["mission_15_seed_v4"]["baselines"]["C_BASIC_ADAPTATION"]["taskContinuityRate"],
        "D_v4_composite": rep["mission_15_seed_v4"]["baselines"]["D_PROPOSED_CONFIDENCE_AWARE"]["v4CorrectedCompositeScore"],
        "C_v4_composite": rep["mission_15_seed_v4"]["baselines"]["C_BASIC_ADAPTATION"]["v4CorrectedCompositeScore"],
        "safety_audit": rep["mission_15_seed_v4"]["safety_audit"],
    }, indent=2))
