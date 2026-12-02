import json
import random
from pathlib import Path
from typing import Dict, List, Tuple

import torch
import torch.nn as nn

from app.adaptation.role_policy_model import (
    ROLES,
    RolePolicyNet,
    encode_role_decision_features,
    DEFAULT_ROLE_CKPT,
    DEFAULT_ROLE_METRICS,
)


def _oracle_target_role(
    cap: Dict[str, float],
    battery_pct: float,
    diag_conf: float,
    is_smoke: bool,
    unexplored_ratio: float,
    victims_ratio: float,
    mesh_partitioned: bool,
    current_role: str,
) -> int:
    """
    Safety-constrained optimal role labeler across scan outcome + mission context.
    Used to generate clean, non-overlapping scenario datasets for training RolePolicyNet.
    """
    if (
        diag_conf < 0.60
        or battery_pct < 18.0
        or cap["c_Energy"] < 0.18
        or cap["c_Mobility"] < 0.22
        or cap["c_Communication"] < 0.55
    ):
        return ROLES.index("Return to Home / Land")

    feasible = {
        "Search and exploration": (
            cap["c_RGB"] >= 0.50 and cap["c_Mobility"] >= 0.45 and cap["c_Localization"] >= 0.40 and battery_pct >= 22.0
        ),
        "Victim detection": (
            cap["c_Thermal"] >= 0.55 and cap["c_Mobility"] >= 0.35 and cap["c_Localization"] >= 0.40 and battery_pct >= 20.0
        ),
        "Mapping and reconnaissance": (
            cap["c_LiDAR"] >= 0.50 and cap["c_Localization"] >= 0.50 and cap["c_Mobility"] >= 0.40 and battery_pct >= 22.0
        ),
        "Communication relay": (
            cap["c_Communication"] >= 0.55 and cap["c_Mobility"] >= 0.20 and battery_pct >= 18.0
        ),
    }

    if not any(feasible.values()):
        return ROLES.index("Return to Home / Land")

    scores: Dict[str, float] = {}
    if feasible["Search and exploration"]:
        smoke_penalty = 0.25 if is_smoke else 0.0
        scores["Search and exploration"] = (
            0.55 * cap["c_RGB"] + 0.25 * unexplored_ratio + 0.20 * cap["c_Mobility"] - smoke_penalty
        )
    if feasible["Victim detection"]:
        smoke_bonus = 0.18 if is_smoke else 0.0
        scores["Victim detection"] = (
            0.55 * cap["c_Thermal"] + 0.30 * victims_ratio + 0.15 * cap["c_Energy"] + smoke_bonus
        )
    if feasible["Mapping and reconnaissance"]:
        scores["Mapping and reconnaissance"] = (
            0.55 * cap["c_LiDAR"] + 0.25 * unexplored_ratio + 0.20 * cap["c_Localization"]
        )
    if feasible["Communication relay"]:
        partition_bonus = 0.45 if mesh_partitioned else 0.0
        low_sensor_bonus = 0.25 if (cap["c_RGB"] < 0.5 and cap["c_Thermal"] < 0.55 and cap["c_LiDAR"] < 0.5) else 0.0
        scores["Communication relay"] = (
            0.40 * cap["c_Communication"] + partition_bonus + low_sensor_bonus + 0.10 * cap["c_Energy"]
        )

    if current_role in scores:
        scores[current_role] += 0.10  # Role stability / hysteresis

    best_role = max(scores.items(), key=lambda kv: kv[1])[0]
    return ROLES.index(best_role)


def generate_scenario_dataset(seeds: List[int], samples_per_seed: int = 30) -> Tuple[torch.Tensor, torch.Tensor]:
    xs: List[List[float]] = []
    ys: List[int] = []

    for seed in seeds:
        rng = random.Random(seed)
        for _ in range(samples_per_seed):
            scenario = rng.choice([
                "healthy", "rgb_fail", "thermal_fail", "lidar_fail",
                "smoke", "multi_sensor_fail", "partitioned_mesh", "critical_abort", "low_conf"
            ])
            cap = {
                "c_RGB": rng.uniform(0.82, 1.0),
                "c_Thermal": rng.uniform(0.82, 1.0),
                "c_LiDAR": rng.uniform(0.82, 1.0),
                "c_Communication": rng.uniform(0.80, 1.0),
                "c_Mobility": rng.uniform(0.80, 1.0),
                "c_Localization": rng.uniform(0.80, 1.0),
                "c_Energy": rng.uniform(0.40, 1.0),
                "c_Compute": rng.uniform(0.75, 1.0),
            }
            battery_pct = cap["c_Energy"] * 100.0
            diag_conf = rng.uniform(0.84, 0.99)
            severity = "NONE"
            fault_cat = "NOMINAL"
            is_smoke = False
            unexplored = rng.uniform(0.10, 0.95)
            victims_r = rng.uniform(0.05, 1.0)
            partitioned = rng.random() < 0.20
            cur_role = rng.choice(ROLES[:4])

            if scenario == "rgb_fail":
                cap["c_RGB"] = rng.uniform(0.0, 0.30)
                severity = "MODERATE"
                fault_cat = "OPTICAL_HARDWARE_FAILURE"
            elif scenario == "thermal_fail":
                cap["c_Thermal"] = rng.uniform(0.0, 0.35)
                severity = "MODERATE"
                fault_cat = "THERMAL_SENSOR_DRIFT"
            elif scenario == "lidar_fail":
                cap["c_LiDAR"] = rng.uniform(0.0, 0.35)
                severity = "MODERATE"
                fault_cat = "LIDAR_RANGE_FAILURE"
            elif scenario == "smoke":
                cap["c_RGB"] = rng.uniform(0.30, 0.62)
                is_smoke = True
                severity = "MODERATE"
                fault_cat = "ENVIRONMENTAL_SMOKE_OCCLUSION"
            elif scenario == "multi_sensor_fail":
                cap["c_RGB"] = rng.uniform(0.0, 0.25)
                cap["c_Thermal"] = rng.uniform(0.0, 0.30)
                cap["c_LiDAR"] = rng.uniform(0.0, 0.30)
                severity = "MODERATE"
                fault_cat = "MULTI_PAYLOAD_DEGRADATION"
            elif scenario == "partitioned_mesh":
                partitioned = True
                cap["c_Communication"] = rng.uniform(0.85, 1.0)
            elif scenario == "critical_abort":
                abort_type = rng.choice(["battery", "motor", "comm"])
                if abort_type == "battery":
                    battery_pct = rng.uniform(5.0, 16.5)
                    cap["c_Energy"] = battery_pct / 100.0
                elif abort_type == "motor":
                    cap["c_Mobility"] = rng.uniform(0.05, 0.20)
                else:
                    cap["c_Communication"] = rng.uniform(0.05, 0.45)
                severity = "CRITICAL"
            elif scenario == "low_conf":
                diag_conf = rng.uniform(0.30, 0.57)
                severity = "MODERATE"

            scan_outcome = {"overall_severity": severity, "primary_fault": {"category": fault_cat}}
            mission_ctx = {
                "unexplored_ratio": unexplored,
                "undetected_victims_ratio": victims_r,
                "mesh_partitioned": partitioned,
            }
            feats = encode_role_decision_features(
                cap=cap,
                battery_pct=battery_pct,
                diagnostic_confidence=diag_conf,
                scan_outcome=scan_outcome,
                mission_context=mission_ctx,
                current_role=cur_role,
            )
            label = _oracle_target_role(
                cap=cap,
                battery_pct=battery_pct,
                diag_conf=diag_conf,
                is_smoke=is_smoke,
                unexplored_ratio=unexplored,
                victims_ratio=victims_r,
                mesh_partitioned=partitioned,
                current_role=cur_role,
            )
            xs.append(feats)
            ys.append(label)

    return torch.tensor(xs, dtype=torch.float32), torch.tensor(ys, dtype=torch.long)


def train_role_policy(epochs: int = 45, lr: float = 2e-3) -> Dict[str, float]:
    torch.manual_seed(42)
    x_train, y_train = generate_scenario_dataset(list(range(100, 220)), samples_per_seed=30)
    x_val, y_val = generate_scenario_dataset(list(range(300, 330)), samples_per_seed=30)
    x_test, y_test = generate_scenario_dataset(list(range(400, 440)), samples_per_seed=30)

    model = RolePolicyNet()
    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    criterion = nn.CrossEntropyLoss()

    best_val_acc = 0.0
    best_state = None

    for _ in range(epochs):
        model.train()
        perm = torch.randperm(x_train.size(0))
        for i in range(0, x_train.size(0), 64):
            idx = perm[i : i + 64]
            optimizer.zero_grad()
            logits = model(x_train[idx])
            loss = criterion(logits, y_train[idx])
            loss.backward()
            optimizer.step()

        model.eval()
        with torch.no_grad():
            val_preds = torch.argmax(model(x_val), dim=-1)
            val_acc = float((val_preds == y_val).float().mean().item())
            if val_acc >= best_val_acc:
                best_val_acc = val_acc
                best_state = {k: v.clone() for k, v in model.state_dict().items()}

    if best_state is not None:
        model.load_state_dict(best_state)

    model.eval()
    with torch.no_grad():
        test_preds = torch.argmax(model(x_test), dim=-1)
        test_acc = float((test_preds == y_test).float().mean().item())

        f1s = []
        for cls_idx in range(len(ROLES)):
            tp = int(((test_preds == cls_idx) & (y_test == cls_idx)).sum().item())
            fp = int(((test_preds == cls_idx) & (y_test != cls_idx)).sum().item())
            fn = int(((test_preds != cls_idx) & (y_test == cls_idx)).sum().item())
            prec = tp / max(1, tp + fp)
            rec = tp / max(1, tp + fn)
            f1s.append((2 * prec * rec) / max(1e-9, prec + rec))
        macro_f1 = sum(f1s) / len(f1s)

    DEFAULT_ROLE_CKPT.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"model_state_dict": model.state_dict()}, DEFAULT_ROLE_CKPT)

    metrics = {
        "train_samples": int(x_train.size(0)),
        "val_samples": int(x_val.size(0)),
        "test_samples": int(x_test.size(0)),
        "val_accuracy": round(best_val_acc, 4),
        "test_accuracy": round(test_acc, 4),
        "test_macro_f1": round(macro_f1, 4),
    }
    DEFAULT_ROLE_METRICS.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return metrics


if __name__ == "__main__":
    res = train_role_policy()
    print(json.dumps(res, indent=2))
