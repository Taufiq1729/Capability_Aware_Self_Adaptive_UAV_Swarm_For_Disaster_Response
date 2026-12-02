import json
import time
from pathlib import Path
from typing import Dict, Any, List, Tuple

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
    generate_tcn_dataset,
)
from app.edge_ai.torch_health_model import SwarmHealthTCN, DEFAULT_TCN_CKPT

CKPT_DIR = DEFAULT_TCN_CKPT.parent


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
    return round(float(ece), 4), round(brier, 4), bins_data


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


def evaluate_model_on_split(
    model: nn.Module,
    X_norm: np.ndarray,
    data: Dict[str, np.ndarray],
    device: torch.device,
    temp_sev: float = 1.0,
    temp_env: float = 1.0,
) -> Dict[str, Any]:
    model.eval()
    loader = DataLoader(TensorDataset(torch.from_numpy(X_norm)), batch_size=256, shuffle=False)
    f_logits_all, s_logits_all, h_pred_all, e_logits_all = [], [], [], []
    latencies_ms = []

    with torch.no_grad():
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

    f_probs = torch.sigmoid(f_logits).numpy()
    f_preds = (f_probs >= 0.5).astype(np.int64)
    y_fault = data["y_fault"].astype(np.int64)

    s_probs_raw = F.softmax(s_logits, dim=-1).numpy()
    s_probs_cal = F.softmax(s_logits / max(0.1, temp_sev), dim=-1).numpy()
    s_preds = np.argmax(s_probs_cal, axis=1)
    y_sev = data["y_severity"]

    e_probs_cal = F.softmax(e_logits / max(0.1, temp_env), dim=-1).numpy()
    e_preds = np.argmax(e_probs_cal, axis=1)
    y_env = data["y_env"]
    y_health = data["y_health"]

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
        "severity_confusion_matrix": confusion_matrix(y_sev, s_preds).tolist(),
        "env_accuracy": round(float(accuracy_score(y_env, e_preds)), 4),
        "env_macro_f1": round(float(f1_score(y_env, e_preds, average="macro", zero_division=0)), 4),
        "env_confusion_matrix": confusion_matrix(y_env, e_preds).tolist(),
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
        "_s_logits": s_logits,
        "_e_logits": e_logits,
    }


def train_tcn_model(
    data_dir: Path = DEFAULT_DATA_DIR,
    epochs: int = 25,
    batch_size: int = 128,
    lr: float = 1.5e-3,
    patience: int = 5,
    seed: int = 42,
    use_attention: bool = True,
    save_checkpoint: bool = True,
) -> Dict[str, Any]:
    torch.manual_seed(seed)
    np.random.seed(seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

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

    # Positive class weights for multi-label BCE
    pos_counts = np.maximum(train_npz["y_fault"].sum(axis=0), 1.0)
    neg_counts = np.maximum(len(train_npz["y_fault"]) - pos_counts, 1.0)
    pos_weight = torch.tensor(np.clip(neg_counts / pos_counts, 1.0, 10.0), dtype=torch.float32, device=device)

    train_loader = DataLoader(
        TensorDataset(
            torch.from_numpy(X_train),
            torch.from_numpy(train_npz["y_fault"]),
            torch.from_numpy(train_npz["y_severity"]),
            torch.from_numpy(train_npz["y_health"]),
            torch.from_numpy(train_npz["y_env"]),
        ),
        batch_size=batch_size,
        shuffle=True,
    )

    model = SwarmHealthTCN(
        num_features=len(FEATURE_NAMES),
        hidden_dim=64,
        num_components=len(FAULT_COMPONENTS),
        use_attention=use_attention,
    ).to(device)

    bce_loss = nn.BCEWithLogitsLoss(pos_weight=pos_weight)
    ce_loss = nn.CrossEntropyLoss()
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
            optimizer.zero_grad()
            fl, sl, hp, el = model(bx)
            l_fault = bce_loss(fl, bf)
            l_sev = ce_loss(sl, bs)
            l_health = health_loss(hp, bh)
            l_env = ce_loss(el, be)
            loss = 1.2 * l_fault + 1.0 * l_sev + 1.5 * l_health + 1.0 * l_env
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            total_loss += float(loss.item()) * bx.size(0)

        train_loss = total_loss / len(X_train)
        val_res = evaluate_model_on_split(model, X_val, val_npz, device)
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

    # Post-training temperature calibration on validation split only
    val_raw = evaluate_model_on_split(model, X_val, val_npz, device)
    temp_sev = _fit_temperature(val_raw["_s_logits"], torch.from_numpy(val_npz["y_severity"]))
    temp_env = _fit_temperature(val_raw["_e_logits"], torch.from_numpy(val_npz["y_env"]))

    val_final = evaluate_model_on_split(model, X_val, val_npz, device, temp_sev=temp_sev, temp_env=temp_env)
    test_final = evaluate_model_on_split(model, X_test, test_npz, device, temp_sev=temp_sev, temp_env=temp_env)

    # Strip raw logit tensors before JSON serialization
    for d in (val_final, test_final):
        d.pop("_s_logits", None)
        d.pop("_e_logits", None)

    param_count = sum(p.numel() for p in model.parameters())
    if save_checkpoint:
        CKPT_DIR.mkdir(parents=True, exist_ok=True)
        torch.save(
            {
                "arch": SwarmHealthTCN.ARCH_ID,
                "num_features": len(FEATURE_NAMES),
                "feature_names": FEATURE_NAMES,
                "window_len": meta["window_len"],
                "norm_mean": norm_mean.tolist(),
                "norm_std": norm_std.tolist(),
                "temperature_sev": temp_sev,
                "temperature_env": temp_env,
                "class_mappings": {
                    "fault_components": FAULT_COMPONENTS,
                    "severity_classes": SEVERITY_CLASSES,
                    "env_classes": ENV_CLASSES,
                },
                "val_metrics": val_final,
                "test_metrics": test_final,
                "model_state_dict": {k: v.cpu() for k, v in model.state_dict().items()},
            },
            DEFAULT_TCN_CKPT,
        )
        (CKPT_DIR / "tcn_training_history.json").write_text(json.dumps(history, indent=2), encoding="utf-8")

    model_size_kb = round(DEFAULT_TCN_CKPT.stat().st_size / 1024.0, 2) if DEFAULT_TCN_CKPT.exists() else 0.0
    summary = {
        "device": str(device),
        "epochs_trained": len(history),
        "param_count": param_count,
        "model_size_kb": model_size_kb,
        "temperature_sev": round(temp_sev, 3),
        "temperature_env": round(temp_env, 3),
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
        "test_health_mae": report["test"]["health_mae"],
        "ece_before": report["test"]["ece_before"],
        "ece_after": report["test"]["ece_after"],
        "brier_after": report["test"]["brier_after"],
    }, indent=2))
