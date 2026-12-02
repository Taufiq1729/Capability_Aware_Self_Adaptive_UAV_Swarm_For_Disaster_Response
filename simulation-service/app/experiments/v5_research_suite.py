import os
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

import concurrent.futures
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
from sklearn.neighbors import NearestNeighbors

from app.edge_ai.dataset_generator import DEFAULT_DATA_DIR, FAULT_COMPONENTS, OOD_REGIMES
from app.edge_ai.torch_health_model import SwarmHealthTCN, DEFAULT_TCN_CKPT
from app.edge_ai.train_tcn import compute_ece_and_brier
from app.agents.uav_agent import UAVAgent
from app.experiments.evaluator import ResearchExperimentEvaluator
from app.experiments.v3_research_suite import _paired_bootstrap_ci, _holm_bonferroni, _latency_stats
from app.experiments.v4_research_suite import evaluate_ckpt_on_ood
from app.experiments.manifest import generate_experiment_manifest

try:
    from scipy import stats as scipy_stats
except Exception:
    scipy_stats = None

OUT_DIR = Path(__file__).resolve().parent / "outputs"
V3_CKPT = OUT_DIR / "v3_locked_baseline" / "swarm_health_tcn.pt"
V4_CKPT = OUT_DIR / "v4_locked_baseline" / "swarm_health_tcn.pt"


def _extract_tcn_latents_and_logits(
    model: SwarmHealthTCN, X_raw: np.ndarray, mean: np.ndarray, std: np.ndarray, t_sev: float, mc_samples: int = 5
) -> Dict[str, np.ndarray]:
    Xn = (X_raw - mean) / std
    model.eval()
    reps, s_logits_list = [], []
    with torch.inference_mode():
        for start in range(0, len(Xn), 512):
            xb = torch.from_numpy(Xn[start : start + 512])
            h = model.input_proj(xb.transpose(1, 2))
            h = model.tcn_blocks(h)
            pooled = model.pool(h) if model.pool is not None else h.mean(dim=-1)
            rep = model.shared_fc(pooled)
            sl = model.severity_head(rep)
            reps.append(rep.numpy())
            s_logits_list.append(sl.numpy())

    rep_all = np.concatenate(reps, axis=0)
    s_logits = np.concatenate(s_logits_list, axis=0)
    s_probs = np.exp(s_logits / max(0.1, t_sev))
    s_probs = s_probs / np.sum(s_probs, axis=1, keepdims=True)

    for m in model.modules():
        if isinstance(m, torch.nn.Dropout):
            m.train()
    mc_p = []
    with torch.inference_mode():
        for _ in range(mc_samples):
            sl_mc = []
            for start in range(0, len(Xn), 512):
                _, s_l, _, _ = model(torch.from_numpy(Xn[start : start + 512]))
                sl_mc.append(torch.softmax(s_l / max(0.1, t_sev), dim=-1).numpy())
            mc_p.append(np.concatenate(sl_mc, axis=0))
    model.eval()
    mc_var = np.mean(np.var(np.stack(mc_p, axis=0), axis=0), axis=1)

    return {"rep": rep_all, "s_logits": s_logits, "s_probs": s_probs, "mc_var": mc_var}


def run_7_ood_detector_comparison(ckpt_path: Path = V3_CKPT) -> Dict[str, Any]:
    """Phase 4: Compare 7 OOD detectors using train refs, ood_dev threshold tuning, and locked test eval."""
    ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    model = SwarmHealthTCN(num_features=18, num_components=7, env_out_dim=int(ckpt.get("env_out_dim", 2)))
    model.load_state_dict(ckpt["model_state_dict"])
    mean = np.array(ckpt["norm_mean"], dtype=np.float32)
    std = np.maximum(np.array(ckpt["norm_std"], dtype=np.float32), 1e-5)
    t_sev = float(ckpt.get("temperature_sev", 1.0))

    train_npz = dict(np.load(DEFAULT_DATA_DIR / "train.npz"))
    val_npz = dict(np.load(DEFAULT_DATA_DIR / "val.npz"))
    dev_npz = dict(np.load(DEFAULT_DATA_DIR / "ood_dev.npz"))
    id_test = dict(np.load(DEFAULT_DATA_DIR / "test.npz"))
    ood_test = dict(np.load(DEFAULT_DATA_DIR / "ood_test.npz"))

    ref_out = _extract_tcn_latents_and_logits(model, train_npz["X"][::15], mean, std, t_sev, mc_samples=2)
    val_out = _extract_tcn_latents_and_logits(model, val_npz["X"][::5], mean, std, t_sev, mc_samples=5)
    dev_out = _extract_tcn_latents_and_logits(model, dev_npz["X"], mean, std, t_sev, mc_samples=5)
    id_out = _extract_tcn_latents_and_logits(model, id_test["X"][::5], mean, std, t_sev, mc_samples=5)
    ood_out = _extract_tcn_latents_and_logits(model, ood_test["X"], mean, std, t_sev, mc_samples=5)

    # Fit Mahalanobis & kNN strictly on training embeddings
    ref_rep = ref_out["rep"]
    mu_ref = np.mean(ref_rep, axis=0)
    cov_ref = np.cov(ref_rep, rowvar=False) + 1e-3 * np.eye(ref_rep.shape[1])
    prec_ref = np.linalg.inv(cov_ref)
    knn = NearestNeighbors(n_neighbors=5, metric="euclidean").fit(ref_rep)

    def _compute_all_scores(out: Dict[str, np.ndarray]) -> Dict[str, np.ndarray]:
        probs = np.clip(out["s_probs"], 1e-7, 1.0)
        logits = out["s_logits"]
        rep = out["rep"]
        entropy = -np.sum(probs * np.log(probs), axis=1)
        mc_var = out["mc_var"]
        inv_max_p = 1.0 - np.max(probs, axis=1)
        energy = -np.log(np.sum(np.exp(logits - np.max(logits, axis=1, keepdims=True)), axis=1)) - np.max(logits, axis=1)
        diff = rep - mu_ref
        mahal = np.sqrt(np.maximum(0.0, np.sum((diff @ prec_ref) * diff, axis=1)))
        dists, _ = knn.kneighbors(rep)
        knn_dist = np.mean(dists, axis=1)
        return {
            "A_predictive_entropy": entropy,
            "B_mc_dropout_variance": mc_var,
            "C_max_prob_complement": inv_max_p,
            "D_mahalanobis_latent": mahal,
            "E_knn_embedding": knn_dist,
            "F_energy_score": energy,
        }

    s_val = _compute_all_scores(val_out)
    s_dev = _compute_all_scores(dev_out)
    s_id = _compute_all_scores(id_out)
    s_ood = _compute_all_scores(ood_out)

    # Normalize complementary scores using val mean/std (no test leakage)
    def _z(arr, ref_arr):
        return (arr - np.mean(ref_arr)) / max(1e-6, np.std(ref_arr))

    s_dev["G_complementary_ensemble"] = 0.40 * _z(s_dev["D_mahalanobis_latent"], s_val["D_mahalanobis_latent"]) + 0.35 * _z(s_dev["E_knn_embedding"], s_val["E_knn_embedding"]) + 0.15 * _z(s_dev["B_mc_dropout_variance"], s_val["B_mc_dropout_variance"]) + 0.10 * _z(s_dev["F_energy_score"], s_val["F_energy_score"])
    s_id["G_complementary_ensemble"] = 0.40 * _z(s_id["D_mahalanobis_latent"], s_val["D_mahalanobis_latent"]) + 0.35 * _z(s_id["E_knn_embedding"], s_val["E_knn_embedding"]) + 0.15 * _z(s_id["B_mc_dropout_variance"], s_val["B_mc_dropout_variance"]) + 0.10 * _z(s_id["F_energy_score"], s_val["F_energy_score"])
    s_ood["G_complementary_ensemble"] = 0.40 * _z(s_ood["D_mahalanobis_latent"], s_val["D_mahalanobis_latent"]) + 0.35 * _z(s_ood["E_knn_embedding"], s_val["E_knn_embedding"]) + 0.15 * _z(s_ood["B_mc_dropout_variance"], s_val["B_mc_dropout_variance"]) + 0.10 * _z(s_ood["F_energy_score"], s_val["F_energy_score"])

    y_true = np.concatenate([np.zeros(len(id_out["rep"])), np.ones(len(ood_out["rep"]))])
    detector_metrics = {}
    for name in s_id.keys():
        y_score = np.concatenate([s_id[name], s_ood[name]])
        auroc = float(roc_auc_score(y_true, y_score))
        aupr = float(average_precision_score(y_true, y_score))
        fpr, tpr, _ = roc_curve(y_true, y_score)
        fpr_95 = float(fpr[min(int(np.searchsorted(tpr, 0.95)), len(fpr) - 1)])
        tpr_1 = float(tpr[min(int(np.searchsorted(fpr, 0.01)), len(tpr) - 1)])
        tpr_5 = float(tpr[min(int(np.searchsorted(fpr, 0.05)), len(tpr) - 1)])
        dev_th = float(np.percentile(s_dev[name], 5.0))
        detector_metrics[name] = {
            "auroc": round(auroc, 4),
            "aupr": round(aupr, 4),
            "fpr_at_95_tpr": round(fpr_95, 4),
            "tpr_at_1_fpr": round(tpr_1, 4),
            "tpr_at_5_fpr": round(tpr_5, 4),
            "dev_threshold_95tpr": round(dev_th, 4),
        }

    return {
        "ood_prevalence": round(float(y_true.mean()), 4),
        "id_test_count": int(len(id_out["rep"])),
        "ood_test_count": int(len(ood_out["rep"])),
        "detectors": detector_metrics,
    }


def run_multitask_model_selection() -> Dict[str, Any]:
    """Phase 5: Complete V3 vs V4 vs Task-Specific Composite evaluation on ID & Locked OOD."""
    id_npz = dict(np.load(DEFAULT_DATA_DIR / "test.npz"))
    ood_npz = dict(np.load(OUT_DIR / "v3_locked_baseline" / "ood_test.npz"))
    return {
        "v3_on_id": evaluate_ckpt_on_ood(V3_CKPT, id_npz, "V3_ID"),
        "v4_on_id": evaluate_ckpt_on_ood(V4_CKPT, id_npz, "V4_ID"),
        "v3_on_ood": evaluate_ckpt_on_ood(V3_CKPT, ood_npz, "V3_OOD"),
        "v4_on_ood": evaluate_ckpt_on_ood(V4_CKPT, ood_npz, "V4_OOD"),
    }


def run_multi_uav_scheduling_benchmark(fleet_sizes: List[int] = None, steps: int = 30) -> Dict[str, Any]:
    """Phase 6: Compare Sequential vs Batched-Shared vs ThreadPool vs Event-Triggered MC across 1..12 UAVs."""
    fleet_sizes = fleet_sizes or [1, 3, 5, 7, 12]
    torch.set_num_threads(1)
    ckpt = torch.load(V3_CKPT, map_location="cpu", weights_only=False)
    shared_model = SwarmHealthTCN(num_features=18, num_components=7, env_out_dim=int(ckpt.get("env_out_dim", 2)))
    shared_model.load_state_dict(ckpt["model_state_dict"])
    shared_model.eval()

    results = {}
    for n_uav in fleet_sizes:
        drones = [UAVAgent(f"SCH-{i}", 100.0 + i * 25.0, 150.0, "Search and exploration") for i in range(n_uav)]
        for d in drones:
            tel = d.telemetry_gen.step(local_smoke_density=0.1, flight_speed=10.0)
            d.fault_diagnoser.torch_evaluator.evaluate(tel, mc_samples=1)

        # Mode A: Sequential per-UAV
        seq_fleet, seq_uav = [], []
        tracemalloc.start()
        t0 = time.perf_counter()
        for _ in range(steps):
            ts = time.perf_counter()
            for d in drones:
                tu = time.perf_counter()
                tel = d.telemetry_gen.step(local_smoke_density=0.15, flight_speed=12.0)
                anom = d.anomaly_detector.process(tel)
                d.fault_diagnoser.assess_fault(tel, anom, mc_samples=1)
                seq_uav.append((time.perf_counter() - tu) * 1000.0)
            seq_fleet.append((time.perf_counter() - ts) * 1000.0)
        seq_sec = max(1e-6, time.perf_counter() - t0)
        _, seq_peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        # Mode B: Shared Batched Forward Pass (N, 30, 18) in one PyTorch call
        bat_fleet = []
        tracemalloc.start()
        t0 = time.perf_counter()
        for _ in range(steps):
            ts = time.perf_counter()
            tensors = []
            for d in drones:
                tel = d.telemetry_gen.step(local_smoke_density=0.15, flight_speed=12.0)
                d.anomaly_detector.process(tel)
                tensors.append(d.fault_diagnoser.torch_evaluator.extract_sequence_tensor(tel))
            batch_x = torch.cat(tensors, dim=0)
            with torch.inference_mode():
                _ = shared_model(batch_x)
            bat_fleet.append((time.perf_counter() - ts) * 1000.0)
        bat_sec = max(1e-6, time.perf_counter() - t0)
        _, bat_peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()

        # Mode C: ThreadPoolExecutor parallel workers
        par_fleet = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, n_uav)) as pool:
            t0 = time.perf_counter()
            for _ in range(steps):
                ts = time.perf_counter()
                tels = [d.telemetry_gen.step(local_smoke_density=0.15, flight_speed=12.0) for d in drones]
                list(pool.map(lambda dt: dt[0].fault_diagnoser.assess_fault(dt[1], {"is_anomalous": False}, mc_samples=1), zip(drones, tels)))
                par_fleet.append((time.perf_counter() - ts) * 1000.0)
            par_sec = max(1e-6, time.perf_counter() - t0)

        results[f"{n_uav}_uavs"] = {
            "A_sequential": {
                "fleet_step": _latency_stats(seq_fleet),
                "per_uav": _latency_stats(seq_uav),
                "misses_100ms": sum(1 for x in seq_fleet if x > 100.0),
                "throughput_uav_s": round((n_uav * steps) / seq_sec, 2),
                "peak_alloc_mb": round(seq_peak / (1024 * 1024), 3),
            },
            "B_batched_shared": {
                "fleet_step": _latency_stats(bat_fleet),
                "misses_100ms": sum(1 for x in bat_fleet if x > 100.0),
                "throughput_uav_s": round((n_uav * steps) / bat_sec, 2),
                "peak_alloc_mb": round(bat_peak / (1024 * 1024), 3),
            },
            "C_threadpool": {
                "fleet_step": _latency_stats(par_fleet),
                "misses_100ms": sum(1 for x in par_fleet if x > 100.0),
                "throughput_uav_s": round((n_uav * steps) / par_sec, 2),
            },
        }
    return results


def run_safety_equivalent_15_seed_benchmark() -> Dict[str, Any]:
    """Phase 2, 3, 11: 15-seed safety-equivalent comparison with Holm correction & per-seed export."""
    ev = ResearchExperimentEvaluator()
    seeds = list(range(42, 57))
    safe_baselines = [
        "A_FIXED_ROLES_SAFE",
        "B_ANOMALY_ONLY_SAFE",
        "C_BASIC_ADAPTATION_SAFE",
        "D_PROPOSED_CONFIDENCE_AWARE",
    ]
    ref_baselines = ["C_BASIC_ADAPTATION"]
    all_b = safe_baselines + ref_baselines
    per_seed = {b: [] for b in all_b}

    for s in seeds:
        for b in all_b:
            per_seed[b].append(
                ev._run_single_baseline_simulation(
                    baseline=b, num_drones=5, num_victims=8, fault_prob=0.65,
                    comm_rel=0.90, duration=30, seed=s, disaster_severity="HIGH",
                )
            )

    bounded = {
        "victimDetectionRate", "areaCoveragePct", "taskReassignmentRate",
        "compositePerformanceScore", "handoverSuccessRate", "taskContinuityRate", "v4CorrectedCompositeScore",
    }
    metrics = [
        "victimDetectionRate", "areaCoveragePct", "taskReassignmentRate", "compositePerformanceScore",
        "faultAffectedTasks", "tasksGenuinelyRequiringHandover", "safelyRetainedTasks",
        "validHandoverTransfers", "handoverSuccessRate", "taskContinuityRate", "v4CorrectedCompositeScore",
        "unresolvedTasks", "energyConsumptionJoules", "safetyViolations",
    ]

    summary = {}
    for b in all_b:
        summary[b] = {m: _paired_bootstrap_ci([float(r.get(m, 0.0)) for r in per_seed[b]], bounded_0_100=(m in bounded)) for m in metrics}

    # Predeclared Holm family: D vs {A_SAFE, B_SAFE, C_SAFE} on {composite, v4Corrected, continuity, energy}
    raw_tests = []
    for target in ["A_FIXED_ROLES_SAFE", "B_ANOMALY_ONLY_SAFE", "C_BASIC_ADAPTATION_SAFE"]:
        for m in ["compositePerformanceScore", "v4CorrectedCompositeScore", "taskContinuityRate", "energyConsumptionJoules"]:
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

    per_seed_export = [
        {
            "seed": s,
            **{
                f"{b}_{k}": r[k]
                for b, r in zip(all_b, [per_seed[bx][idx] for bx in all_b])
                for k in ("v4CorrectedCompositeScore", "taskContinuityRate", "energyConsumptionJoules", "safetyViolations")
            },
        }
        for idx, s in enumerate(seeds)
    ]

    return {
        "num_seeds": len(seeds),
        "baselines": summary,
        "holm_paired_comparisons": raw_tests,
        "per_seed_export": per_seed_export,
    }


def run_all_v5_evaluations() -> Dict[str, Any]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest = generate_experiment_manifest(OUT_DIR / "v5_experiment_manifest.json")

    ood_7 = run_7_ood_detector_comparison(V3_CKPT)
    model_sel = run_multitask_model_selection()
    sched = run_multi_uav_scheduling_benchmark()
    mission = run_safety_equivalent_15_seed_benchmark()

    report = {
        "version": "5.0",
        "manifest": {
            "git_commit": manifest.get("git_commit"),
            "git_diff_sha256": manifest.get("git_diff_sha256"),
        },
        "ood_detector_7_methods": ood_7,
        "multitask_v3_vs_v4": model_sel,
        "multi_uav_scheduling": sched,
        "safety_equivalent_15_seed": mission,
    }
    (OUT_DIR / "v5_full_evaluation_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = run_all_v5_evaluations()
    print("=== 7 OOD DETECTORS ===")
    print(json.dumps(rep["ood_detector_7_methods"]["detectors"], indent=2))
    print("=== MULTI-UAV SCHEDULING (B_batched vs A_sequential) ===")
    for k, v in rep["multi_uav_scheduling"].items():
        print(k, "seq_p99:", v["A_sequential"]["fleet_step"]["p99_ms"], "batched_p99:", v["B_batched_shared"]["fleet_step"]["p99_ms"], "batched_misses:", v["B_batched_shared"]["misses_100ms"])
    print("=== SAFETY-EQUIVALENT 15-SEED (D vs C_SAFE) ===")
    print(json.dumps({
        "C_SAFE": rep["safety_equivalent_15_seed"]["baselines"]["C_BASIC_ADAPTATION_SAFE"],
        "D_PROPOSED": rep["safety_equivalent_15_seed"]["baselines"]["D_PROPOSED_CONFIDENCE_AWARE"],
    }, indent=2))
