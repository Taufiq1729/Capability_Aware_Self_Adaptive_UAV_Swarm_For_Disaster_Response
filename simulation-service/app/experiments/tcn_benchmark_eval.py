import os
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

import json
import time
from pathlib import Path
from typing import Dict, Any, List

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import TensorDataset, DataLoader
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.metrics import accuracy_score, f1_score, mean_absolute_error, mean_squared_error, r2_score

from app.edge_ai.dataset_generator import DEFAULT_DATA_DIR, FEATURE_NAMES, FAULT_COMPONENTS, generate_tcn_dataset
from app.edge_ai.torch_health_model import SwarmHealthTCN, Baseline1DCNN, BaselineCNNBiGRU
from app.edge_ai.train_tcn import evaluate_model_on_split, _fit_temperature

OUT_DIR = Path(__file__).resolve().parent / "outputs"


def _rule_baseline_predict(X_raw: np.ndarray) -> Dict[str, np.ndarray]:
    """Old rule-assisted threshold baseline evaluated on the last timestep of each window."""
    last = X_raw[:, -1, :]
    idx = {name: i for i, name in enumerate(FEATURE_NAMES)}
    n = len(last)
    faults = np.zeros((n, 7), dtype=np.int64)
    faults[:, 0] = (last[:, idx["rgb_fps"]] < 15.0).astype(np.int64)
    faults[:, 1] = (last[:, idx["thermal_netd_mk"]] > 100.0).astype(np.int64)
    faults[:, 2] = (last[:, idx["lidar_point_rate_hz"]] < 40000.0).astype(np.int64)
    faults[:, 3] = ((last[:, idx["motor_vibration_g"]] > 2.0) | (last[:, idx["motor_temp_c"]] > 65.0)).astype(np.int64)
    faults[:, 4] = ((last[:, idx["battery_remaining_pct"]] < 20.0) | (last[:, idx["battery_voltage_v"]] < 20.8)).astype(np.int64)
    faults[:, 5] = ((last[:, idx["gps_hdop"]] > 3.0) | (last[:, idx["gps_position_drift_m"]] > 8.0)).astype(np.int64)
    faults[:, 6] = ((last[:, idx["comm_rssi_dbm"]] < -85.0) | (last[:, idx["comm_packet_loss_rate"]] > 0.4)).astype(np.int64)

    sev = np.zeros(n, dtype=np.int64)
    has_any = faults.sum(axis=1) > 0
    sev[has_any] = 1
    crit = (last[:, idx["rgb_fps"]] == 0.0) | (last[:, idx["motor_vibration_g"]] > 4.5) | (last[:, idx["comm_packet_loss_rate"]] > 0.75)
    sev[crit] = 2

    env = np.zeros(n, dtype=np.int64)
    env[(last[:, idx["smoke_density"]] >= 0.40) & (faults[:, 0] == 0)] = 1
    env[faults[:, 0] == 1] = 2
    return {"faults": faults, "sev": sev, "env": env}


def _train_torch_baseline(
    model: nn.Module,
    X_train: np.ndarray,
    train_npz: Dict[str, np.ndarray],
    X_val: np.ndarray,
    val_npz: Dict[str, np.ndarray],
    X_test: np.ndarray,
    test_npz: Dict[str, np.ndarray],
    epochs: int = 12,
    seed: int = 42,
) -> Dict[str, Any]:
    torch.manual_seed(seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = model.to(device)
    pos_counts = np.maximum(train_npz["y_fault"].sum(axis=0), 1.0)
    neg_counts = np.maximum(len(train_npz["y_fault"]) - pos_counts, 1.0)
    pos_w = torch.tensor(np.clip(neg_counts / pos_counts, 1.0, 10.0), dtype=torch.float32, device=device)

    bce = nn.BCEWithLogitsLoss(pos_weight=pos_w)
    ce = nn.CrossEntropyLoss()
    sl1 = nn.SmoothL1Loss()
    opt = torch.optim.AdamW(model.parameters(), lr=1.5e-3, weight_decay=1e-4)

    loader = DataLoader(
        TensorDataset(
            torch.from_numpy(X_train),
            torch.from_numpy(train_npz["y_fault"]),
            torch.from_numpy(train_npz["y_severity"]),
            torch.from_numpy(train_npz["y_health"]),
            torch.from_numpy(train_npz["y_env"]),
        ),
        batch_size=128,
        shuffle=True,
    )

    for _ in range(epochs):
        model.train()
        for bx, bf, bs, bh, be in loader:
            bx, bf, bs, bh, be = bx.to(device), bf.to(device), bs.to(device), bh.to(device), be.to(device)
            opt.zero_grad()
            fl, sl, hp, el = model(bx)
            loss = 1.2 * bce(fl, bf) + 1.0 * ce(sl, bs) + 1.5 * sl1(hp, bh) + 1.0 * ce(el, be)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()

    val_r = evaluate_model_on_split(model, X_val, val_npz, device)
    t_sev = _fit_temperature(val_r["_s_logits"], torch.from_numpy(val_npz["y_severity"]))
    t_env = _fit_temperature(val_r["_e_logits"], torch.from_numpy(val_npz["y_env"]))
    test_r = evaluate_model_on_split(model, X_test, test_npz, device, temp_sev=t_sev, temp_env=t_env)
    test_r.pop("_s_logits", None)
    test_r.pop("_e_logits", None)
    test_r["param_count"] = sum(p.numel() for p in model.parameters())
    return test_r


def run_diagnostic_benchmark(data_dir: Path = DEFAULT_DATA_DIR, seeds: List[int] = None) -> Dict[str, Any]:
    seeds = seeds or [42, 43]
    if not (data_dir / "train.npz").exists():
        generate_tcn_dataset(output_dir=data_dir)

    meta = json.loads((data_dir / "metadata.json").read_text(encoding="utf-8"))
    train_npz = dict(np.load(data_dir / "train.npz"))
    val_npz = dict(np.load(data_dir / "val.npz"))
    test_npz = dict(np.load(data_dir / "test.npz"))

    norm_mean = np.array(meta["norm_mean"], dtype=np.float32)
    norm_std = np.maximum(np.array(meta["norm_std"], dtype=np.float32), 1e-5)
    X_train = (train_npz["X"] - norm_mean) / norm_std
    X_val = (val_npz["X"] - norm_mean) / norm_std
    X_test = (test_npz["X"] - norm_mean) / norm_std

    # A. Rule-assisted baseline
    t0 = time.perf_counter()
    rb = _rule_baseline_predict(test_npz["X"])
    rb_ms = ((time.perf_counter() - t0) * 1000.0) / len(test_npz["X"])
    rule_res = {
        "fault_macro_f1": round(float(f1_score(test_npz["y_fault"], rb["faults"], average="macro", zero_division=0)), 4),
        "severity_accuracy": round(float(accuracy_score(test_npz["y_severity"], rb["sev"])), 4),
        "severity_macro_f1": round(float(f1_score(test_npz["y_severity"], rb["sev"], average="macro", zero_division=0)), 4),
        "env_accuracy": round(float(accuracy_score(test_npz["y_env"], rb["env"])), 4),
        "avg_batch_sample_ms": round(rb_ms, 4),
        "param_count": 0,
    }

    # B. Random Forest baseline (last + mean + std over window)
    def _rf_feats(X):
        return np.concatenate([X[:, -1, :], X.mean(axis=1), X.std(axis=1)], axis=1)

    rf_tr, rf_te = _rf_feats(X_train), _rf_feats(X_test)
    rf_f = RandomForestClassifier(n_estimators=60, max_depth=14, random_state=42, n_jobs=-1).fit(rf_tr, train_npz["y_fault"])
    rf_s = RandomForestClassifier(n_estimators=60, max_depth=14, random_state=42, n_jobs=-1).fit(rf_tr, train_npz["y_severity"])
    rf_e = RandomForestClassifier(n_estimators=60, max_depth=14, random_state=42, n_jobs=-1).fit(rf_tr, train_npz["y_env"])
    rf_h = RandomForestRegressor(n_estimators=40, max_depth=12, random_state=42, n_jobs=-1).fit(rf_tr, train_npz["y_health"])

    t0 = time.perf_counter()
    p_f = np.array(rf_f.predict(rf_te))
    p_s = rf_s.predict(rf_te)
    p_e = rf_e.predict(rf_te)
    p_h = rf_h.predict(rf_te)
    rf_ms = ((time.perf_counter() - t0) * 1000.0) / len(rf_te)
    rf_res = {
        "fault_macro_f1": round(float(f1_score(test_npz["y_fault"], p_f, average="macro", zero_division=0)), 4),
        "severity_accuracy": round(float(accuracy_score(test_npz["y_severity"], p_s)), 4),
        "severity_macro_f1": round(float(f1_score(test_npz["y_severity"], p_s, average="macro", zero_division=0)), 4),
        "env_accuracy": round(float(accuracy_score(test_npz["y_env"], p_e)), 4),
        "health_mae": round(float(mean_absolute_error(test_npz["y_health"], p_h)), 4),
        "health_rmse": round(float(np.sqrt(mean_squared_error(test_npz["y_health"], p_h))), 4),
        "health_r2": round(float(r2_score(test_npz["y_health"], p_h)), 4),
        "avg_batch_sample_ms": round(rf_ms, 4),
    }

    # C. 1D CNN, D. CNN-BiGRU, E. Proposed TCN (with & without attention) across seeds
    models_runs: Dict[str, List[Dict[str, Any]]] = {
        "C_1D_CNN": [],
        "D_CNN_BiGRU": [],
        "E_TCN_Proposed": [],
        "Ablation_TCN_NoAttention": [],
    }
    for s in seeds:
        models_runs["C_1D_CNN"].append(_train_torch_baseline(Baseline1DCNN(), X_train, train_npz, X_val, val_npz, X_test, test_npz, epochs=12, seed=s))
        models_runs["D_CNN_BiGRU"].append(_train_torch_baseline(BaselineCNNBiGRU(), X_train, train_npz, X_val, val_npz, X_test, test_npz, epochs=12, seed=s))
        models_runs["E_TCN_Proposed"].append(_train_torch_baseline(SwarmHealthTCN(use_attention=True), X_train, train_npz, X_val, val_npz, X_test, test_npz, epochs=12, seed=s))
        models_runs["Ablation_TCN_NoAttention"].append(_train_torch_baseline(SwarmHealthTCN(use_attention=False), X_train, train_npz, X_val, val_npz, X_test, test_npz, epochs=12, seed=s))

    def _agg(runs: List[Dict[str, Any]]) -> Dict[str, Any]:
        keys = ["fault_macro_f1", "severity_accuracy", "severity_macro_f1", "env_accuracy", "health_mae", "health_r2", "ece_after", "brier_after", "avg_batch_sample_ms"]
        out = {"param_count": runs[0]["param_count"]}
        for k in keys:
            vals = [float(r[k]) for r in runs]
            out[k] = {"mean": round(float(np.mean(vals)), 4), "std": round(float(np.std(vals)), 4)}
        return out

    summary = {
        "A_Rule_Baseline": rule_res,
        "B_RandomForest": rf_res,
        "C_1D_CNN": _agg(models_runs["C_1D_CNN"]),
        "D_CNN_BiGRU": _agg(models_runs["D_CNN_BiGRU"]),
        "E_TCN_Proposed": _agg(models_runs["E_TCN_Proposed"]),
        "Ablation_TCN_NoAttention": _agg(models_runs["Ablation_TCN_NoAttention"]),
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "tcn_baseline_comparison.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_diagnostic_benchmark()
    print(json.dumps(res, indent=2))
