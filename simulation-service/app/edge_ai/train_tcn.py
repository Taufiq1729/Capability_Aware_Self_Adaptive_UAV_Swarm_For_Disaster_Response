import json
import time
from pathlib import Path
from typing import Dict, Any, List, Tuple, Optional

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import TensorDataset, DataLoader
from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    confusion_matrix,
    roc_auc_score,
    average_precision_score,
    mean_absolute_error,
    mean_squared_error,
    r2_score,
)

from app.edge_ai.dataset_generator import (
    DEFAULT_DATA_DIR,
    FEATURE_NAMES,
    FAULT_COMPONENTS,
    SEVERITY_CLASSES,
    ENV_CLASSES,
    ENV_MULTILABEL_NAMES,
    generate_tcn_dataset,
)
from app.edge_ai.torch_health_model import SwarmHealthTCN, DEFAULT_TCN_CKPT

CKPT_DIR = DEFAULT_TCN_CKPT.parent


class FocalMultiLabelLoss(nn.Module):
    def __init__(self, gamma: float = 2.0, pos_weight: Optional[torch.Tensor] = None):
        super().__init__()
        self.gamma = gamma
        self.pos_weight = pos_weight

    def forward(self, logits: torch.Tensor, targets: torch.Tensor) -> torch.Tensor:
        bce = F.binary_cross_entropy_with_logits(logits, targets, reduction="none", pos_weight=self.pos_weight)
        probs = torch.sigmoid(logits)
        pt = targets * probs + (1.0 - targets) * (1.0 - probs)
        focal_weight = (1.0 - pt) ** self.gamma
        return (focal_weight * bce).mean()


class AsymmetricMultiLabelLoss(nn.Module):
    def __init__(self, gamma_neg: float = 2.0, gamma_pos: float = 0.0, clip: float = 0.05):
        super().__init__()
        self.gamma_neg = gamma_neg
        self.gamma_pos = gamma_pos
        self.clip = clip

    def forward(self, logits: torch.Tensor, targets: torch.Tensor) -> torch.Tensor:
        xs_pos = torch.sigmoid(logits)
        xs_neg = 1.0 - xs_pos
        if self.clip > 0:
            xs_neg = (xs_neg + self.clip).clamp(max=1.0)
        los_pos = targets * torch.log(xs_pos.clamp(min=1e-7))
        los_neg = (1.0 - targets) * torch.log(xs_neg.clamp(min=1e-7))
        loss = los_pos + los_neg
        if self.gamma_neg > 0 or self.gamma_pos > 0:
            pt0 = xs_pos * targets
            pt1 = xs_neg * (1.0 - targets)
            pt = pt0 + pt1
            one_sided_gamma = self.gamma_pos * targets + self.gamma_neg * (1.0 - targets)
            one_sided_w = torch.pow(1.0 - pt, one_sided_gamma)
            loss = loss * one_sided_w
        return -loss.mean()


def compute_ece_and_brier(probs: np.ndarray, labels: np.ndarray, n_bins: int = 10) -> Tuple[float, float, List[Dict[str, float]]]:
    """Computes Expected Calibration Error (ECE), Brier score, and reliability diagram bins."""
    confs = np.max(probs, axis=1)
    preds = np.argmax(probs, axis=1)
    accs = (preds == labels).astype(np.float32)

    ece = 0.0
    bins_data = []
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    for i in range(n_bins):
        mask = (confs > edges[i]) & (confs <= edges[i + 1]) if i > 0 else (confs >= edges[i]) & (confs <= edges[i + 1])
        cnt = int(mask.sum())
        if cnt > 0:
            avg_c = float(confs[mask].mean())
            avg_a = float(accs[mask].mean())
            ece += (cnt / len(labels)) * abs(avg_a - avg_c)
            bins_data.append({"bin_low": round(float(edges[i]), 2), "bin_high": round(float(edges[i + 1]), 2), "count": cnt, "avg_conf": round(avg_c, 4), "avg_acc": round(avg_a, 4)})
        else:
            bins_data.append({"bin_low": round(float(edges[i]), 2), "bin_high": round(float(edges[i + 1]), 2), "count": 0, "avg_conf": 0.0, "avg_acc": 0.0})

    one_hot = np.eye(probs.shape[1])[labels]
    brier = float(np.mean(np.sum((probs - one_hot) ** 2, axis=1)))
    return round(float(ece), 4), round(float(brier), 4), bins_data


def _fit_temperature(logits: torch.Tensor, labels: torch.Tensor) -> float:
    temp = nn.Parameter(torch.ones(1) * 1.0)
    opt = torch.optim.LBFGS([temp], lr=0.05, max_iter=50)

    def _closure():
        opt.zero_grad()
        loss = F.cross_entropy(logits / torch.clamp(temp, min=0.2, max=5.0), labels)
        loss.backward()
        return loss

    opt.step(_closure)
    return float(torch.clamp(temp, min=0.2, max=5.0).item())


def _fit_per_class_fault_temps(f_logits: torch.Tensor, y_fault: torch.Tensor) -> np.ndarray:
    temps = []
    for i in range(f_logits.shape[1]):
        t = nn.Parameter(torch.ones(1) * 1.0)
        opt = torch.optim.LBFGS([t], lr=0.05, max_iter=40)
        li = f_logits[:, i]
        yi = y_fault[:, i]

        def _closure():
            opt.zero_grad()
            loss = F.binary_cross_entropy_with_logits(li / torch.clamp(t, min=0.25, max=4.0), yi)
            loss.backward()
            return loss

        opt.step(_closure)
        temps.append(float(torch.clamp(t, min=0.25, max=4.0).item()))
    return np.array(temps, dtype=np.float32)


def _tune_per_class_thresholds(
    f_probs: np.ndarray,
    y_fault: np.ndarray,
    min_recall: float = 0.85,
    low: float = 0.35,
    high: float = 0.60,
) -> np.ndarray:
    thresholds = np.full(y_fault.shape[1], 0.50, dtype=np.float32)
    candidates = np.linspace(low, high, 11)
    for i in range(y_fault.shape[1]):
        yt = y_fault[:, i]
        if len(np.unique(yt)) < 2:
            continue
        best_th = 0.50
        best_f1 = -1.0
        for th in candidates:
            yp = (f_probs[:, i] >= th).astype(np.int64)
            rec = recall_score(yt, yp, zero_division=0)
            f1 = f1_score(yt, yp, zero_division=0)
            if rec >= min_recall and f1 > best_f1:
                best_f1 = f1
                best_th = float(th)
        if best_f1 < 0:
            for th in candidates:
                yp = (f_probs[:, i] >= th).astype(np.int64)
                f1 = f1_score(yt, yp, zero_division=0)
                if f1 > best_f1:
                    best_f1 = f1
                    best_th = float(th)
        thresholds[i] = best_th
    return thresholds


def evaluate_model_on_split(
    model: nn.Module,
    X_norm: np.ndarray,
    data: Dict[str, np.ndarray],
    device: torch.device,
    temp_sev: float = 1.0,
    temp_env: float = 1.0,
    fault_temps: Optional[np.ndarray] = None,
    fault_thresholds: Optional[np.ndarray] = None,
    env_out_dim: int = 2,
) -> Dict[str, Any]:
    model.eval()
    loader = DataLoader(TensorDataset(torch.from_numpy(X_norm)), batch_size=256, shuffle=False)
    f_logits_all, s_logits_all, h_pred_all, e_logits_all = [], [], [], []
    latencies_ms = []

    with torch.inference_mode():
        for (bx,) in loader:
            bx = bx.to(device)
            t0 = time.perf_counter()
            fl, sl, hp, el = model(bx)
            latencies_ms.append(((time.perf_counter() - t0) * 1000.0) / max(1, bx.size(0)))
            f_logits_all.append(fl.cpu())
            s_logits_all.append(sl.cpu())
            h_pred_all.append(hp.cpu())
            e_logits_all.append(el.cpu())

    f_logits = torch.cat(f_logits_all, dim=0)
    s_logits = torch.cat(s_logits_all, dim=0)
    h_pred = torch.cat(h_pred_all, dim=0).numpy()
    e_logits = torch.cat(e_logits_all, dim=0)

    ft = torch.from_numpy(fault_temps) if fault_temps is not None else torch.ones(f_logits.shape[1])
    f_probs = torch.sigmoid(f_logits / ft).numpy()
    ths = fault_thresholds if fault_thresholds is not None else np.full(f_logits.shape[1], 0.50)
    f_preds = (f_probs >= ths).astype(np.int64)
    y_fault = data["y_fault"].astype(np.int64)

    s_probs_raw = F.softmax(s_logits, dim=-1).numpy()
    s_probs_cal = F.softmax(s_logits / max(0.1, temp_sev), dim=-1).numpy()
    s_preds = np.argmax(s_probs_cal, axis=1)
    y_sev = data["y_severity"]

    y_health = data["y_health"]
    y_env = data["y_env"]

    if env_out_dim == 2 and "y_env_multilabel" in data:
        e_probs_ml = torch.sigmoid(e_logits / max(0.1, temp_env)).numpy()
        e_preds_ml = (e_probs_ml >= 0.5).astype(np.int64)
        y_env_ml = data["y_env_multilabel"].astype(np.int64)
        # Simultaneous smoke + optical hardware failure
        gt_both = ((y_env_ml[:, 0] == 1) & (y_env_ml[:, 1] == 1)).astype(np.int64)
        pr_both = ((e_preds_ml[:, 0] == 1) & (e_preds_ml[:, 1] == 1)).astype(np.int64)
        sim_prec = round(float(precision_score(gt_both, pr_both, zero_division=0)), 4)
        sim_rec = round(float(recall_score(gt_both, pr_both, zero_division=0)), 4)
        sim_f1 = round(float(f1_score(gt_both, pr_both, zero_division=0)), 4)
        sim_support = int(gt_both.sum())
        # Backward-compatible 3-class projection for comparison
        e_preds = np.where(e_preds_ml[:, 1] == 1, 2, np.where(e_preds_ml[:, 0] == 1, 1, 0))
        env_ml_metrics = {
            "smoke_f1": round(float(f1_score(y_env_ml[:, 0], e_preds_ml[:, 0], zero_division=0)), 4),
            "optical_hw_f1": round(float(f1_score(y_env_ml[:, 1], e_preds_ml[:, 1], zero_division=0)), 4),
            "simultaneous_support": sim_support,
            "simultaneous_precision": sim_prec,
            "simultaneous_recall": sim_rec,
            "simultaneous_f1": sim_f1,
            "simultaneous_confusion": confusion_matrix(gt_both, pr_both, labels=[0, 1]).tolist(),
        }
    else:
        e_probs_cal = F.softmax(e_logits / max(0.1, temp_env), dim=-1).numpy()
        e_preds = np.argmax(e_probs_cal, axis=1)
        env_ml_metrics = {}

    ece_before, brier_before, _ = compute_ece_and_brier(s_probs_raw, y_sev)
    ece_after, brier_after, rel_bins = compute_ece_and_brier(s_probs_cal, y_sev)

    per_fault_f1 = {}
    per_fault_recall = {}
    roc_aucs, pr_aucs = [], []
    for i, cname in enumerate(FAULT_COMPONENTS):
        per_fault_f1[cname] = round(float(f1_score(y_fault[:, i], f_preds[:, i], zero_division=0)), 4)
        per_fault_recall[cname] = round(float(recall_score(y_fault[:, i], f_preds[:, i], zero_division=0)), 4)
        if len(np.unique(y_fault[:, i])) == 2:
            roc_aucs.append(roc_auc_score(y_fault[:, i], f_probs[:, i]))
            pr_aucs.append(average_precision_score(y_fault[:, i], f_probs[:, i]))

    return {
        "fault_macro_f1": round(float(f1_score(y_fault, f_preds, average="macro", zero_division=0)), 4),
        "fault_micro_f1": round(float(f1_score(y_fault, f_preds, average="micro", zero_division=0)), 4),
        "fault_precision_macro": round(float(precision_score(y_fault, f_preds, average="macro", zero_division=0)), 4),
        "fault_recall_macro": round(float(recall_score(y_fault, f_preds, average="macro", zero_division=0)), 4),
        "fault_roc_auc_macro": round(float(np.mean(roc_aucs)) if roc_aucs else 0.0, 4),
        "fault_pr_auc_macro": round(float(np.mean(pr_aucs)) if pr_aucs else 0.0, 4),
        "per_class_f1": per_fault_f1,
        "per_class_recall": per_fault_recall,
        "severity_accuracy": round(float(accuracy_score(y_sev, s_preds)), 4),
        "severity_macro_f1": round(float(f1_score(y_sev, s_preds, average="macro", zero_division=0)), 4),
        "severity_confusion_matrix": confusion_matrix(y_sev, s_preds, labels=[0, 1, 2]).tolist(),
        "env_accuracy": round(float(accuracy_score(y_env, e_preds)), 4),
        "env_macro_f1": round(float(f1_score(y_env, e_preds, average="macro", zero_division=0)), 4),
        "env_multilabel_metrics": env_ml_metrics,
        "health_mae": round(float(mean_absolute_error(y_health, h_pred)), 4),
        "health_rmse": round(float(np.sqrt(mean_squared_error(y_health, h_pred))), 4),
        "health_r2": round(float(r2_score(y_health, h_pred)), 4),
        "ece_before": ece_before,
        "ece_after": ece_after,
        "brier_before": brier_before,
        "brier_after": brier_after,
        "reliability_bins": rel_bins,
        "avg_batch_sample_ms": round(float(np.mean(latencies_ms)), 4),
        "p95_batch_sample_ms": round(float(np.percentile(latencies_ms, 95)), 4),
        "_f_logits": f_logits,
        "_s_logits": s_logits,
        "_e_logits": e_logits,
    }


def train_tcn_model(
    data_dir: Path = DEFAULT_DATA_DIR,
    epochs: int = 12,
    batch_size: int = 512,
    lr: float = 2.0e-3,
    patience: int = 4,
    seed: int = 42,
    use_attention: bool = True,
    fault_loss_type: str = "weighted_bce",
    env_out_dim: int = 2,
    use_uncertainty_aug: bool = True,
    tune_thresholds: bool = True,
    save_checkpoint: bool = True,
    train_subsample_stride: int = 1,
    max_pos_weight: float = 4.0,
    sev_label_smoothing: float = 0.05,
    ckpt_out: Path = DEFAULT_TCN_CKPT,
) -> Dict[str, Any]:
    torch.manual_seed(seed)
    np.random.seed(seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if device.type == "cpu":
        try:
            torch.set_num_threads(4)
        except Exception:
            pass

    if not (data_dir / "train.npz").exists():
        generate_tcn_dataset(output_dir=data_dir)

    meta = json.loads((data_dir / "metadata.json").read_text(encoding="utf-8"))
    train_npz = dict(np.load(data_dir / "train.npz"))
    val_npz = dict(np.load(data_dir / "val.npz"))
    test_npz = dict(np.load(data_dir / "test.npz"))

    norm_mean = np.array(meta["norm_mean"], dtype=np.float32)
    norm_std = np.maximum(np.array(meta["norm_std"], dtype=np.float32), 1e-5)

    X_train = ((train_npz["X"] - norm_mean) / norm_std)[::train_subsample_stride]
    X_val = (val_npz["X"] - norm_mean) / norm_std
    X_test = (test_npz["X"] - norm_mean) / norm_std

    y_f_tr = train_npz["y_fault"][::train_subsample_stride]
    y_s_tr = train_npz["y_severity"][::train_subsample_stride]
    y_h_tr = train_npz["y_health"][::train_subsample_stride]
    pos_counts = np.maximum(y_f_tr.sum(axis=0), 1.0)
    neg_counts = np.maximum(len(y_f_tr) - pos_counts, 1.0)
    pos_weight = torch.tensor(np.clip(neg_counts / pos_counts, 1.0, max_pos_weight), dtype=torch.float32, device=device)

    y_env_full = train_npz["y_env_multilabel"] if (env_out_dim == 2 and "y_env_multilabel" in train_npz) else train_npz["y_env"]
    y_env_train = y_env_full[::train_subsample_stride]
    train_loader = DataLoader(
        TensorDataset(
            torch.from_numpy(X_train),
            torch.from_numpy(y_f_tr),
            torch.from_numpy(y_s_tr),
            torch.from_numpy(y_h_tr),
            torch.from_numpy(y_env_train),
        ),
        batch_size=batch_size,
        shuffle=True,
    )

    model = SwarmHealthTCN(
        num_features=len(FEATURE_NAMES),
        hidden_dim=64,
        num_components=len(FAULT_COMPONENTS),
        use_attention=use_attention,
        env_out_dim=env_out_dim,
    ).to(device)

    if fault_loss_type == "bce":
        fault_loss_fn = nn.BCEWithLogitsLoss()
    elif fault_loss_type == "focal":
        fault_loss_fn = FocalMultiLabelLoss(gamma=2.0, pos_weight=pos_weight)
    elif fault_loss_type == "asymmetric":
        fault_loss_fn = AsymmetricMultiLabelLoss(gamma_neg=2.0, gamma_pos=0.0, clip=0.05)
    else:
        fault_loss_fn = nn.BCEWithLogitsLoss(pos_weight=pos_weight)

    sev_counts = np.bincount(y_s_tr, minlength=3).astype(np.float32)
    sev_w = torch.tensor(np.clip(sev_counts.mean() / np.maximum(sev_counts, 1.0), 0.75, 1.5), dtype=torch.float32, device=device)
    ce_loss = nn.CrossEntropyLoss(weight=sev_w, label_smoothing=sev_label_smoothing)
    env_bce = nn.BCEWithLogitsLoss()
    health_loss = nn.SmoothL1Loss()

    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(optimizer, mode="max", factor=0.5, patience=2)

    history: List[Dict[str, float]] = []
    best_val_score = -1.0
    best_state = None
    no_improve = 0

    for ep in range(1, epochs + 1):
        model.train()
        total_loss = 0.0
        for bx, bf, bs, bh, be in train_loader:
            bx, bf, bs, bh, be = bx.to(device), bf.to(device), bs.to(device), bh.to(device), be.to(device)
            if use_uncertainty_aug:
                bx = bx + 0.03 * torch.randn_like(bx)
            optimizer.zero_grad()
            fl, sl, hp, el = model(bx)
            l_fault = fault_loss_fn(fl, bf)
            l_sev = ce_loss(sl, bs)
            l_health = health_loss(hp, bh)
            l_env = env_bce(el, be) if env_out_dim == 2 else ce_loss(el, be)
            loss = 1.4 * l_fault + 1.0 * l_sev + 2.0 * l_health + 1.0 * l_env
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            total_loss += float(loss.item()) * bx.size(0)

        train_loss = total_loss / len(X_train)
        val_res = evaluate_model_on_split(model, X_val, val_npz, device, env_out_dim=env_out_dim)
        val_score = 0.45 * val_res["fault_macro_f1"] + 0.35 * val_res["severity_macro_f1"] + 0.20 * val_res["env_macro_f1"]
        scheduler.step(val_score)

        history.append({
            "epoch": ep,
            "train_loss": round(train_loss, 4),
            "val_fault_f1": val_res["fault_macro_f1"],
            "val_sev_f1": val_res["severity_macro_f1"],
            "val_env_f1": val_res["env_macro_f1"],
            "val_health_mae": val_res["health_mae"],
        })
        if save_checkpoint:
            print(f"[TCN ep {ep}/{epochs}] loss={train_loss:.4f} val_fault_f1={val_res['fault_macro_f1']:.4f} val_sev_f1={val_res['severity_macro_f1']:.4f} val_mae={val_res['health_mae']:.4f}", flush=True)

        if val_score > best_val_score:
            best_val_score = val_score
            best_state = {k: v.cpu().clone() for k, v in model.state_dict().items()}
            no_improve = 0
        else:
            no_improve += 1
            if no_improve >= patience:
                break

    if best_state is not None:
        model.load_state_dict({k: v.to(device) for k, v in best_state.items()})

    # Post-training calibration & per-class threshold tuning strictly on validation split
    val_raw = evaluate_model_on_split(model, X_val, val_npz, device, env_out_dim=env_out_dim)
    temp_sev = _fit_temperature(val_raw["_s_logits"], torch.from_numpy(val_npz["y_severity"]))
    temp_env = 1.0 if env_out_dim == 2 else _fit_temperature(val_raw["_e_logits"], torch.from_numpy(val_npz["y_env"]))
    fault_temps = _fit_per_class_fault_temps(val_raw["_f_logits"], torch.from_numpy(val_npz["y_fault"]))
    val_f_probs = torch.sigmoid(val_raw["_f_logits"] / torch.from_numpy(fault_temps)).numpy()
    fault_thresholds = _tune_per_class_thresholds(val_f_probs, val_npz["y_fault"]) if tune_thresholds else np.full(len(FAULT_COMPONENTS), 0.50, dtype=np.float32)

    val_final = evaluate_model_on_split(
        model, X_val, val_npz, device, temp_sev=temp_sev, temp_env=temp_env,
        fault_temps=fault_temps, fault_thresholds=fault_thresholds, env_out_dim=env_out_dim,
    )
    test_final = evaluate_model_on_split(
        model, X_test, test_npz, device, temp_sev=temp_sev, temp_env=temp_env,
        fault_temps=fault_temps, fault_thresholds=fault_thresholds, env_out_dim=env_out_dim,
    )

    for d in (val_final, test_final):
        d.pop("_f_logits", None)
        d.pop("_s_logits", None)
        d.pop("_e_logits", None)

    param_count = sum(p.numel() for p in model.parameters())
    if save_checkpoint:
        CKPT_DIR.mkdir(parents=True, exist_ok=True)
        torch.save(
            {
                "arch": SwarmHealthTCN.ARCH_ID,
                "version": "3.0",
                "num_features": len(FEATURE_NAMES),
                "feature_names": FEATURE_NAMES,
                "window_len": meta["window_len"],
                "env_out_dim": env_out_dim,
                "fault_loss_type": fault_loss_type,
                "norm_mean": norm_mean.tolist(),
                "norm_std": norm_std.tolist(),
                "temperature_sev": temp_sev,
                "temperature_env": temp_env,
                "fault_temps": fault_temps.tolist(),
                "fault_thresholds": fault_thresholds.tolist(),
                "class_mappings": {
                    "fault_components": FAULT_COMPONENTS,
                    "severity_classes": SEVERITY_CLASSES,
                    "env_classes": ENV_CLASSES,
                    "env_multilabel_names": ENV_MULTILABEL_NAMES,
                },
                "val_metrics": val_final,
                "test_metrics": test_final,
                "model_state_dict": {k: v.cpu() for k, v in model.state_dict().items()},
            },
            ckpt_out,
        )
        (CKPT_DIR / "tcn_training_history.json").write_text(json.dumps(history, indent=2), encoding="utf-8")

    model_size_kb = round(ckpt_out.stat().st_size / 1024.0, 2) if ckpt_out.exists() else 0.0
    summary = {
        "device": str(device),
        "seed": seed,
        "fault_loss_type": fault_loss_type,
        "env_out_dim": env_out_dim,
        "epochs_trained": len(history),
        "param_count": param_count,
        "model_size_kb": model_size_kb,
        "temperature_sev": round(temp_sev, 3),
        "fault_temps": [round(float(x), 3) for x in fault_temps],
        "fault_thresholds": [round(float(x), 3) for x in fault_thresholds],
        "best_val": val_final,
        "test": test_final,
    }
    if save_checkpoint:
        (CKPT_DIR / "tcn_eval_report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    report = train_tcn_model()
    print(json.dumps({
        "epochs_trained": report["epochs_trained"],
        "param_count": report["param_count"],
        "model_size_kb": report["model_size_kb"],
        "test_fault_macro_f1": report["test"]["fault_macro_f1"],
        "test_severity_accuracy": report["test"]["severity_accuracy"],
        "test_env_accuracy": report["test"]["env_accuracy"],
        "test_env_multilabel": report["test"]["env_multilabel_metrics"],
        "test_health_mae": report["test"]["health_mae"],
        "ece_before": report["test"]["ece_before"],
        "ece_after": report["test"]["ece_after"],
        "brier_after": report["test"]["brier_after"],
    }, indent=2))
