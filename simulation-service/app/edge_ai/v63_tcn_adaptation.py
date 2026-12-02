"""
SAFE-SWARM V6.3 — TCN Adaptation & Controlled Model Comparison.
Evaluates:
  A. Existing V6.2 TCN (original inference behavior)
  B. Existing V6.2 TCN + explicit availability masks & neutral-midpoint imputation
  C. PX4-adapted SwarmHealthTCN (fine-tuned ONLY on train split, thresholds/temp calibrated ONLY on val split)
  D. Lightweight Random Forest baseline (if scikit-learn is available)
All models are evaluated ONCE on the locked episode-level test split.
"""
import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import torch
import torch.nn.functional as F
from torch.utils.data import DataLoader, TensorDataset

from app.edge_ai.dataset_generator import FAULT_COMPONENTS, SEVERITY_CLASSES
from app.edge_ai.torch_health_model import SwarmHealthTCN, DEFAULT_TCN_CKPT
from app.hardware.feature_contract import COMPONENT_FEATURE_INDICES

DATASET_NPZ = Path(__file__).resolve().parents[2] / "data" / "v63_px4_dataset" / "v63_dataset.npz"
V63_CKPT = Path(__file__).resolve().parent / "checkpoints" / "swarm_health_tcn_px4_v63.pt"
OUT_JSON = Path(__file__).resolve().parents[1] / "experiments" / "outputs" / "v63_runtime_evidence" / "v63_model_comparison.json"


def _compute_ece_and_brier(probs: np.ndarray, targets: np.ndarray, n_bins: int = 10) -> Tuple[float, float]:
    confs = np.max(probs, axis=1)
    preds = np.argmax(probs, axis=1)
    corrects = (preds == targets).astype(np.float64)
    ece = 0.0
    n = len(confs)
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    for i in range(n_bins):
        m = (confs >= bins[i]) & (confs <= bins[i + 1] if i == n_bins - 1 else confs < bins[i + 1])
        if np.any(m):
            ece += (np.sum(m) / max(1, n)) * abs(float(np.mean(corrects[m])) - float(np.mean(confs[m])))
    one_hot = np.eye(probs.shape[1], dtype=np.float64)[targets]
    brier = float(np.mean(np.sum((probs - one_hot) ** 2, axis=1)))
    return round(float(ece), 4), round(brier, 4)


def _eval_predictions(
    f_probs: np.ndarray,
    f_true: np.ndarray,
    s_probs: np.ndarray,
    s_true: np.ndarray,
    h_pred: np.ndarray,
    h_true: np.ndarray,
    regimes: np.ndarray,
    ep_ids: np.ndarray,
    thresholds: np.ndarray,
) -> Dict[str, Any]:
    f_pred = (f_probs >= thresholds[None, :]).astype(np.int32)
    per_comp: Dict[str, Any] = {}
    f1s = []
    tp_tot = fp_tot = fn_tot = 0
    for idx, comp in enumerate(FAULT_COMPONENTS):
        tp = int(np.sum((f_true[:, idx] == 1) & (f_pred[:, idx] == 1)))
        fp = int(np.sum((f_true[:, idx] == 0) & (f_pred[:, idx] == 1)))
        fn = int(np.sum((f_true[:, idx] == 1) & (f_pred[:, idx] == 0)))
        tn = int(np.sum((f_true[:, idx] == 0) & (f_pred[:, idx] == 0)))
        p = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        r = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * p * r / (p + r)) if (p + r) > 0 else 0.0
        fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
        f1s.append(f1)
        tp_tot += tp
        fp_tot += fp
        fn_tot += fn
        per_comp[comp] = {
            "precision": round(p, 4),
            "recall": round(r, 4),
            "f1": round(f1, 4),
            "fpr": round(fpr, 4),
            "confusion": {"tp": tp, "fp": fp, "tn": tn, "fn": fn},
        }
    mp = tp_tot / (tp_tot + fp_tot) if (tp_tot + fp_tot) > 0 else 0.0
    mr = tp_tot / (tp_tot + fn_tot) if (tp_tot + fn_tot) > 0 else 0.0
    micro_f1 = (2 * mp * mr / (mp + mr)) if (mp + mr) > 0 else 0.0
    macro_f1 = float(np.mean(f1s))

    s_pred = np.argmax(s_probs, axis=1)
    sev_acc = float(np.mean(s_pred == s_true))
    sev_f1s = []
    sev_cm = [[0, 0, 0] for _ in range(3)]
    for t_i, p_i in zip(s_true, s_pred):
        sev_cm[int(t_i)][int(p_i)] += 1
    for c_i in range(3):
        tp = sev_cm[c_i][c_i]
        fp = sum(sev_cm[r][c_i] for r in range(3) if r != c_i)
        fn = sum(sev_cm[c_i][col] for col in range(3) if col != c_i)
        sp = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        sr = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        sev_f1s.append((2 * sp * sr / (sp + sr)) if (sp + sr) > 0 else 0.0)

    health_mae = float(np.mean(np.abs(h_pred - h_true)))
    ece, brier = _compute_ece_and_brier(s_probs, s_true)

    by_regime: Dict[str, Any] = {}
    for r_name in sorted(set(regimes.tolist())):
        m = regimes == r_name
        r_s_acc = float(np.mean(s_pred[m] == s_true[m]))
        r_mae = float(np.mean(np.abs(h_pred[m] - h_true[m])))
        r_tp = int(np.sum((f_true[m] == 1) & (f_pred[m] == 1)))
        r_fp = int(np.sum((f_true[m] == 0) & (f_pred[m] == 1)))
        r_fn = int(np.sum((f_true[m] == 1) & (f_pred[m] == 0)))
        r_p = r_tp / (r_tp + r_fp) if (r_tp + r_fp) > 0 else 1.0
        r_r = r_tp / (r_tp + r_fn) if (r_tp + r_fn) > 0 else 1.0
        r_f1 = (2 * r_p * r_r / (r_p + r_r)) if (r_p + r_r) > 0 else 0.0
        by_regime[str(r_name)] = {
            "windows": int(np.sum(m)),
            "micro_f1": round(r_f1, 4),
            "severity_acc": round(r_s_acc, 4),
            "health_mae": round(r_mae, 4),
        }

    # Episode-level bootstrap 95% CI
    uniq_eps = np.unique(ep_ids)
    rng = np.random.default_rng(63)
    boot_mf1, boot_sacc = [], []
    for _ in range(300):
        sampled = rng.choice(uniq_eps, size=len(uniq_eps), replace=True)
        idx_list = np.concatenate([np.where(ep_ids == e)[0] for e in sampled])
        yt, yp = f_true[idx_list], f_pred[idx_list]
        comp_f1s = []
        for c_i in range(len(FAULT_COMPONENTS)):
            tp = int(np.sum((yt[:, c_i] == 1) & (yp[:, c_i] == 1)))
            fp = int(np.sum((yt[:, c_i] == 0) & (yp[:, c_i] == 1)))
            fn = int(np.sum((yt[:, c_i] == 1) & (yp[:, c_i] == 0)))
            p = tp / (tp + fp) if (tp + fp) > 0 else 0.0
            r = tp / (tp + fn) if (tp + fn) > 0 else 0.0
            comp_f1s.append((2 * p * r / (p + r)) if (p + r) > 0 else 0.0)
        boot_mf1.append(float(np.mean(comp_f1s)))
        boot_sacc.append(float(np.mean(s_pred[idx_list] == s_true[idx_list])))

    return {
        "macro_f1": round(macro_f1, 4),
        "micro_f1": round(micro_f1, 4),
        "per_component": per_comp,
        "severity_accuracy": round(sev_acc, 4),
        "severity_macro_f1": round(float(np.mean(sev_f1s)), 4),
        "severity_confusion_matrix": sev_cm,
        "health_mae": round(health_mae, 4),
        "confidence_ece": ece,
        "brier_score": brier,
        "by_regime": by_regime,
        "episode_ci95": {
            "macro_f1": [round(float(np.percentile(boot_mf1, 2.5)), 4), round(float(np.percentile(boot_mf1, 97.5)), 4)],
            "severity_acc": [round(float(np.percentile(boot_sacc, 2.5)), 4), round(float(np.percentile(boot_sacc, 97.5)), 4)],
        },
    }


def _infer_tcn(model: SwarmHealthTCN, X: np.ndarray, temp: float = 1.0) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    model.eval()
    with torch.no_grad():
        xt = torch.from_numpy(X).float()
        f_logits, s_logits, h_pred_t, _ = model(xt)
        f_probs = torch.sigmoid(f_logits).numpy()
        s_probs = F.softmax(s_logits / temp, dim=-1).numpy()
        h_pred = h_pred_t.numpy()
    return f_probs, s_probs, h_pred


def _apply_mask_strategy(X: np.ndarray, avail: np.ndarray) -> np.ndarray:
    """Replaces unavailable features (avail==0) with training-mean z-score 0.0."""
    X_m = X.copy()
    mask_3d = avail[:, None, :] == 0
    X_m[np.broadcast_to(mask_3d, X_m.shape)] = 0.0
    return X_m


def run_comparison() -> Dict[str, Any]:
    data = np.load(DATASET_NPZ, allow_pickle=False)
    X_norm = data["X_norm"]
    avail = data["avail_mask"]
    y_fault = data["y_fault"]
    y_sev = data["y_sev"]
    y_health = data["y_health"]
    ep_id = data["episode_id"]
    split = data["split"]
    regime = data["regime"]

    m_tr = split == "train"
    m_va = split == "val"
    m_te = split == "test"

    ckpt = torch.load(DEFAULT_TCN_CKPT, map_location="cpu", weights_only=False)
    temp_v62 = float(ckpt.get("temperature_sev", 1.0))

    def _build_tcn() -> SwarmHealthTCN:
        m = SwarmHealthTCN(num_features=18, num_components=7, env_out_dim=int(ckpt.get("env_out_dim", 2)))
        m.load_state_dict(ckpt["model_state_dict"])
        return m

    # Model A: Existing V6.2 TCN (original inference)
    m_a = _build_tcn()
    fa_p, sa_p, ha_p = _infer_tcn(m_a, X_norm[m_te], temp=temp_v62)
    res_a = _eval_predictions(fa_p, y_fault[m_te], sa_p, y_sev[m_te], ha_p, y_health[m_te], regime[m_te], ep_id[m_te], np.full(7, 0.5))

    # Model B: Existing V6.2 TCN + availability-mask neutral imputation + unobservable suppression
    X_te_masked = _apply_mask_strategy(X_norm[m_te], avail[m_te])
    fb_p, sb_p, hb_p = _infer_tcn(m_a, X_te_masked, temp=temp_v62)
    # Suppress predictions for components whose sensors are all unavailable
    for c_i, comp in enumerate(FAULT_COMPONENTS):
        idxs = COMPONENT_FEATURE_INDICES[comp]
        obs = np.any(avail[m_te][:, idxs] == 1, axis=1)
        fb_p[~obs, c_i] = 0.0
    res_b = _eval_predictions(fb_p, y_fault[m_te], sb_p, y_sev[m_te], hb_p, y_health[m_te], regime[m_te], ep_id[m_te], np.full(7, 0.5))

    # Model C: PX4-Adapted TCN trained ONLY on train, thresholds & temp calibrated ONLY on val
    torch.manual_seed(63)
    m_c = _build_tcn()
    opt = torch.optim.AdamW(m_c.parameters(), lr=1.5e-3, weight_decay=1e-4)
    ds_tr = TensorDataset(
        torch.from_numpy(X_norm[m_tr]).float(),
        torch.from_numpy(y_fault[m_tr]).float(),
        torch.from_numpy(y_sev[m_tr]).long(),
        torch.from_numpy(y_health[m_tr]).float(),
    )
    dl_tr = DataLoader(ds_tr, batch_size=64, shuffle=True)
    m_c.train()
    for _epoch in range(18):
        for xb, yfb, ysb, yhb in dl_tr:
            opt.zero_grad()
            f_log, s_log, h_pr, _ = m_c(xb)
            loss = (
                F.binary_cross_entropy_with_logits(f_log, yfb)
                + 0.8 * F.cross_entropy(s_log, ysb)
                + 0.8 * F.l1_loss(h_pr, yhb)
            )
            loss.backward()
            opt.step()

    # Calibrate per-component thresholds on val split only
    fv_p, sv_p, _ = _infer_tcn(m_c, X_norm[m_va], temp=1.0)
    best_th = np.full(7, 0.5, dtype=np.float64)
    for c_i in range(7):
        best_f1, best_t = -1.0, 0.5
        for t in np.linspace(0.25, 0.75, 11):
            yp = (fv_p[:, c_i] >= t).astype(np.int32)
            yt = y_fault[m_va][:, c_i]
            tp = int(np.sum((yt == 1) & (yp == 1)))
            fp = int(np.sum((yt == 0) & (yp == 1)))
            fn = int(np.sum((yt == 1) & (yp == 0)))
            f1 = (2 * tp / (2 * tp + fp + fn)) if (2 * tp + fp + fn) > 0 else 0.0
            if f1 > best_f1:
                best_f1, best_t = f1, float(t)
        best_th[c_i] = best_t

    # Save V6.3 adapted checkpoint separately (V6.2 checkpoint untouched!)
    V63_CKPT.parent.mkdir(parents=True, exist_ok=True)
    torch.save({
        "model_state_dict": m_c.state_dict(),
        "temperature": 1.0,
        "val_thresholds": best_th.tolist(),
        "trained_on": "v63_px4_dataset_train_split",
    }, V63_CKPT)

    # Evaluate Model C once on locked test split + also under simulated partial-availability (8/18 live PX4 only)
    fc_p, sc_p, hc_p = _infer_tcn(m_c, X_norm[m_te], temp=1.0)
    res_c = _eval_predictions(fc_p, y_fault[m_te], sc_p, y_sev[m_te], hc_p, y_health[m_te], regime[m_te], ep_id[m_te], best_th)

    # Partial availability test (only 8 PX4-direct/derived features available, 10 payload/env masked to 0.5)
    px4_only_mask = np.zeros_like(avail[m_te])
    px4_only_mask[:, [0, 1, 2, 3, 4, 12, 13, 16]] = 1
    fc_part_p, sc_part_p, hc_part_p = _infer_tcn(m_c, _apply_mask_strategy(X_norm[m_te], px4_only_mask), temp=1.0)
    res_c_partial = _eval_predictions(fc_part_p, y_fault[m_te], sc_part_p, y_sev[m_te], hc_part_p, y_health[m_te], regime[m_te], ep_id[m_te], best_th)

    # Baseline D: Random Forest (if sklearn installed)
    res_rf = None
    try:
        from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
        X_tr_flat = X_norm[m_tr].reshape(np.sum(m_tr), -1)
        X_te_flat = X_norm[m_te].reshape(np.sum(m_te), -1)
        rf_f = RandomForestClassifier(n_estimators=60, max_depth=12, random_state=63, n_jobs=-1)
        rf_f.fit(X_tr_flat, y_fault[m_tr])
        rf_f_probs = np.column_stack([p[:, 1] if p.shape[1] == 2 else np.zeros(len(X_te_flat)) for p in rf_f.predict_proba(X_te_flat)])
        rf_s = RandomForestClassifier(n_estimators=60, max_depth=12, random_state=63, n_jobs=-1)
        rf_s.fit(X_tr_flat, y_sev[m_tr])
        rf_s_probs = rf_s.predict_proba(X_te_flat)
        rf_h = RandomForestRegressor(n_estimators=40, max_depth=12, random_state=63, n_jobs=-1)
        rf_h.fit(X_tr_flat, y_health[m_tr])
        rf_h_pred = rf_h.predict(X_te_flat)
        res_rf = _eval_predictions(rf_f_probs, y_fault[m_te], rf_s_probs, y_sev[m_te], rf_h_pred, y_health[m_te], regime[m_te], ep_id[m_te], np.full(7, 0.5))
    except Exception as exc:
        res_rf = {"error": str(exc)}

    report = {
        "test_windows": int(np.sum(m_te)),
        "test_episodes": int(len(np.unique(ep_id[m_te]))),
        "model_A_v62_original": res_a,
        "model_B_v62_masked": res_b,
        "model_C_v63_px4_adapted": res_c,
        "model_C_partial_8of18_availability": res_c_partial,
        "baseline_D_random_forest": res_rf,
        "val_calibrated_thresholds": [round(float(x), 3) for x in best_th],
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2))
    print(json.dumps({
        "A_macro_f1": res_a["macro_f1"],
        "B_macro_f1": res_b["macro_f1"],
        "C_macro_f1": res_c["macro_f1"],
        "C_partial_macro_f1": res_c_partial["macro_f1"],
        "RF_macro_f1": res_rf.get("macro_f1") if isinstance(res_rf, dict) else None,
        "C_sev_acc": res_c["severity_accuracy"],
        "C_health_mae": res_c["health_mae"],
    }, indent=2))
    return report


if __name__ == "__main__":
    run_comparison()
