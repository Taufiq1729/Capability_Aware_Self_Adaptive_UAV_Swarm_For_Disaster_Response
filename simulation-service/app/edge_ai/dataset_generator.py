import json
import math
import random
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

import numpy as np

from app.telemetry.generator import TelemetryGenerator

FEATURE_NAMES = [
    "battery_remaining_pct",
    "battery_voltage_v",
    "battery_temp_c",
    "battery_drain_rate",
    "motor_vibration_g",
    "motor_temp_c",
    "rgb_fps",
    "rgb_clarity_index",
    "thermal_netd_mk",
    "thermal_drift_offset",
    "lidar_point_rate_hz",
    "lidar_range_noise_cm",
    "gps_hdop",
    "gps_position_drift_m",
    "comm_rssi_dbm",
    "comm_packet_loss_rate",
    "compute_cpu_load_pct",
    "smoke_density",
]

FAULT_COMPONENTS = [
    "rgb_camera",
    "thermal_camera",
    "lidar",
    "motor",
    "battery",
    "gps",
    "comm_radio",
]

SEVERITY_CLASSES = ["NOMINAL", "MODERATE", "CRITICAL"]
ENV_CLASSES = ["NO_FAULT", "ENVIRONMENTAL_SMOKE_OCCLUSION", "OPTICAL_HARDWARE_FAILURE"]
ENV_MULTILABEL_NAMES = ["smoke_present", "optical_hw_fault"]

SCENARIO_TYPES = [
    "healthy",
    "sudden_rgb_failure",
    "gradual_rgb_degradation",
    "thermal_failure",
    "lidar_degradation",
    "motor_vibration",
    "motor_overheating",
    "battery_degradation",
    "gps_failure",
    "comm_degradation",
    "compute_overload",
    "smoke_without_hardware_fault",
    "smoke_plus_rgb_hardware",
    "smoke_plus_multi_fault",
    "multi_simultaneous_faults",
    "staggered_multi_faults",
    "intermittent_fault",
    "progressive_wear",
    "recovery_after_clear",
    "missing_telemetry_noise",
]

OOD_REGIMES = [
    "A_unseen_intensities",
    "B_motor_plus_battery",
    "C_rgb_plus_smoke",
    "D_lidar_plus_gps",
    "E_comm_plus_compute",
    "F_three_plus_concurrent",
    "G_unknown_combinations",
    "H_missing_telemetry",
    "I_intermittent_comm",
    "J_unseen_environment",
]

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "tcn_dataset"


def _safe_num(val: Any, default: float) -> float:
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def extract_telemetry_features(telemetry: Dict[str, Any]) -> List[float]:
    """Extracts the ordered 18D physical telemetry feature vector from TelemetryGenerator output."""
    bat = telemetry.get("battery", {})
    mot = telemetry.get("motor", {})
    rgb = telemetry.get("rgb_camera", {})
    thm = telemetry.get("thermal_camera", {})
    lid = telemetry.get("lidar", {})
    gps = telemetry.get("localization", {})
    rad = telemetry.get("communication", {})
    cmp = telemetry.get("compute", {})
    env = telemetry.get("environment", {})

    return [
        _safe_num(bat.get("remaining_pct", 100.0), 0.0),
        _safe_num(bat.get("voltage_v", 24.8), 21.0),
        _safe_num(bat.get("temperature_c", 28.0), 45.0),
        _safe_num(bat.get("drain_rate_pct", 0.35), 1.5),
        _safe_num(mot.get("vibration_g", 0.8), 2.5),
        _safe_num(mot.get("temperature_c", 42.0), 65.0),
        _safe_num(rgb.get("fps", 30.0), 0.0),
        _safe_num(rgb.get("clarity_index", 1.0), 0.0),
        _safe_num(thm.get("netd_mk", 48.0), 120.0),
        _safe_num(thm.get("drift_offset", 0.0), 2.0),
        _safe_num(lid.get("point_rate_hz", 98000.0), 0.0),
        _safe_num(lid.get("range_noise_cm", 1.2), 15.0),
        _safe_num(gps.get("hdop", 0.9), 5.0),
        _safe_num(gps.get("position_drift_m", 0.2), 4.0),
        _safe_num(rad.get("rssi_dbm", -55.0), -95.0),
        _safe_num(rad.get("packet_loss_rate", 0.02), 0.5),
        _safe_num(cmp.get("cpu_load_pct", 35.0), 85.0),
        _safe_num(env.get("smoke_density", 0.0), 0.0),
    ]


def _apply_domain_randomization(
    vec: List[float],
    rng: random.Random,
    noise_scale: float = 1.0,
    drop_channels: Optional[List[int]] = None,
) -> List[float]:
    """Applies realistic sensor noise and optional channel dropout/missingness."""
    stds = [
        0.15, 0.08, 0.35, 0.04, 0.06, 0.45,
        0.5, 0.02, 2.0, 0.08, 900.0, 0.25,
        0.08, 0.06, 1.2, 0.01, 1.5, 0.02,
    ]
    out = []
    for i, val in enumerate(vec):
        if drop_channels and i in drop_channels and rng.random() < 0.70:
            # Simulate missing/frozen or zeroed sensor reading
            out.append(0.0 if i in (6, 7, 10) else val)
        else:
            out.append(val + rng.gauss(0.0, stds[i] * noise_scale))
    return out


def _simulate_episode(
    seed: int,
    scenario: str,
    episode_len: int = 100,
    domain_randomize: bool = True,
    ood_regime: Optional[str] = None,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Simulates one UAV telemetry episode using TelemetryGenerator and records
    ground-truth labels directly from injected faults and simulator state.
    Returns: (X, y_fault, y_severity, y_health, y_env, y_env_multilabel)
    """
    rng = random.Random(seed)
    random.seed(seed)
    tgen = TelemetryGenerator(f"UAV-SIM-{seed}")
    tgen.battery_level = rng.uniform(25.0, 42.0) if ood_regime == "J_unseen_environment" else rng.uniform(50.0, 100.0)
    if domain_randomize:
        tgen.motor_vibration += rng.uniform(-0.15, 0.25)
        tgen.motor_temp += rng.uniform(-3.0, 5.0)
        tgen.compute_load += rng.uniform(-8.0, 12.0)

    roles = ["Search and exploration", "Victim detection", "Mapping and reconnaissance", "Communication relay"]
    role = rng.choice(roles)
    if ood_regime == "J_unseen_environment":
        flight_speed = rng.uniform(18.5, 24.0)
    else:
        flight_speed = 4.0 if role == "Communication relay" else rng.uniform(8.0, 19.0)

    onset = rng.randint(12, max(18, episode_len // 3))
    onset2 = rng.randint(onset + 6, min(episode_len - 15, onset + 24))
    onset3 = rng.randint(onset2 + 5, min(episode_len - 8, onset2 + 18))
    clear_step = rng.randint(onset + 18, episode_len - 10) if scenario == "recovery_after_clear" else episode_len + 10

    if ood_regime in ("C_rgb_plus_smoke", "J_unseen_environment"):
        base_smoke = rng.uniform(0.68, 0.96)
    elif scenario in ("smoke_without_hardware_fault", "smoke_plus_rgb_hardware", "smoke_plus_multi_fault"):
        base_smoke = rng.uniform(0.50, 0.94)
    elif ood_regime == "G_unknown_combinations":
        base_smoke = rng.uniform(0.45, 0.85)
    else:
        base_smoke = rng.uniform(0.0, 0.30)

    sev_high = rng.uniform(0.72, 0.98)
    sev_mod = rng.uniform(0.35, 0.68)
    noise_scale = rng.uniform(0.8, 1.8) if ood_regime else (rng.uniform(0.5, 1.3) if domain_randomize else 0.0)
    drop_channels = rng.sample(range(17), k=2) if (ood_regime == "H_missing_telemetry" or scenario == "missing_telemetry_noise") else None

    # Pre-sample OOD or training multi-fault combinations
    multi_comps = rng.sample(FAULT_COMPONENTS, rng.choice([2, 3]))
    stagger_comps = rng.sample(FAULT_COMPONENTS, rng.choice([3, 4]) if ood_regime == "F_three_plus_concurrent" else rng.choice([2, 3, 4]))

    feats_seq, fault_seq, sev_seq, health_seq, env_seq, env_ml_seq = [], [], [], [], [], []

    for step in range(episode_len):
        smoke_t = max(0.0, min(1.0, base_smoke + rng.uniform(-0.06, 0.06)))

        if ood_regime:
            # Held-out OOD fault regimes (A-J)
            if ood_regime == "A_unseen_intensities" and step == onset:
                comp = rng.choice(FAULT_COMPONENTS)
                sev = rng.choice([rng.uniform(0.18, 0.31), rng.uniform(0.95, 0.99)])
                tgen.inject_fault(comp, "ood_intensity", severity=sev, gradual=rng.random() < 0.3)
            elif ood_regime == "B_motor_plus_battery":
                if step == onset:
                    tgen.inject_fault("motor", "vibration_seizure", severity=rng.uniform(0.50, 0.92), gradual=False)
                if step == onset2:
                    tgen.inject_fault("battery", "rapid_discharge", severity=rng.uniform(0.55, 0.92), gradual=False)
            elif ood_regime == "C_rgb_plus_smoke" and step == onset:
                tgen.inject_fault("rgb_camera", "hardware_failure", severity=rng.uniform(0.60, 0.96), gradual=False)
            elif ood_regime == "D_lidar_plus_gps":
                if step == onset:
                    tgen.inject_fault("lidar", "hardware_failure", severity=rng.uniform(0.50, 0.92), gradual=False)
                if step == onset2:
                    tgen.inject_fault("gps", "multipath_drift", severity=rng.uniform(0.50, 0.92), gradual=False)
            elif ood_regime == "E_comm_plus_compute":
                if step == onset:
                    tgen.inject_fault("comm_radio", "packet_corruption", severity=rng.uniform(0.55, 0.92), gradual=False)
                if step == onset + 4:
                    tgen.inject_fault("compute", "cpu_saturation", severity=rng.uniform(0.60, 0.95), gradual=False)
            elif ood_regime == "F_three_plus_concurrent":
                if step == onset:
                    tgen.inject_fault(stagger_comps[0], "ood_compound", severity=rng.uniform(0.50, 0.92), gradual=False)
                if step == onset2:
                    tgen.inject_fault(stagger_comps[1], "ood_compound", severity=rng.uniform(0.50, 0.92), gradual=False)
                if step == onset3:
                    tgen.inject_fault(stagger_comps[2], "ood_compound", severity=rng.uniform(0.50, 0.92), gradual=False)
            elif ood_regime == "G_unknown_combinations":
                if step == onset:
                    tgen.inject_fault("thermal_camera", "sensor_drift", severity=rng.uniform(0.55, 0.92), gradual=False)
                if step == onset2:
                    tgen.inject_fault("comm_radio", "packet_corruption", severity=rng.uniform(0.55, 0.92), gradual=False)
                if step == onset3:
                    tgen.inject_fault("battery", "cell_undervoltage", severity=rng.uniform(0.55, 0.92), gradual=False)
            elif ood_regime == "H_missing_telemetry" and step == onset:
                comp = rng.choice(FAULT_COMPONENTS)
                tgen.inject_fault(comp, "missing_telemetry_fault", severity=rng.uniform(0.55, 0.92), gradual=False)
            elif ood_regime == "I_intermittent_comm" and step >= onset:
                if (step - onset) % 10 == 0:
                    tgen.inject_fault("comm_radio", "intermittent_drop", severity=rng.uniform(0.50, 0.85), gradual=False)
                    tgen.inject_fault("gps", "multipath_drift", severity=rng.uniform(0.45, 0.80), gradual=False)
                elif (step - onset) % 10 == 5:
                    tgen.clear_fault("comm_radio")
                    tgen.clear_fault("gps")
            elif ood_regime == "J_unseen_environment" and step == onset:
                comp = rng.choice(["rgb_camera", "thermal_camera", "lidar", "motor"])
                tgen.inject_fault(comp, "extreme_env_fault", severity=rng.uniform(0.55, 0.95), gradual=True)
        else:
            # Training / ID splits
            if step == onset:
                if scenario == "sudden_rgb_failure":
                    tgen.inject_fault("rgb_camera", "hardware_failure", severity=sev_high, gradual=False)
                elif scenario == "gradual_rgb_degradation":
                    tgen.inject_fault("rgb_camera", "sensor_drift", severity=sev_high, gradual=True)
                elif scenario == "thermal_failure":
                    tgen.inject_fault("thermal_camera", "sensor_drift", severity=rng.uniform(0.35, 0.95), gradual=rng.random() < 0.4)
                elif scenario == "lidar_degradation":
                    tgen.inject_fault("lidar", "hardware_failure", severity=rng.uniform(0.35, 0.95), gradual=rng.random() < 0.4)
                elif scenario == "motor_vibration":
                    tgen.inject_fault("motor", "vibration_seizure", severity=rng.uniform(0.35, 0.95), gradual=False)
                elif scenario == "motor_overheating":
                    tgen.inject_fault("motor", "thermal_overheat", severity=rng.uniform(0.45, 0.95), gradual=True)
                elif scenario == "battery_degradation":
                    tgen.inject_fault("battery", rng.choice(["rapid_discharge", "cell_undervoltage"]), severity=rng.uniform(0.40, 0.95), gradual=False)
                elif scenario == "gps_failure":
                    tgen.inject_fault("gps", "multipath_drift", severity=rng.uniform(0.35, 0.95), gradual=rng.random() < 0.4)
                elif scenario == "comm_degradation":
                    tgen.inject_fault("comm_radio", "packet_corruption", severity=rng.uniform(0.35, 0.95), gradual=rng.random() < 0.4)
                elif scenario == "compute_overload":
                    tgen.inject_fault("compute", "cpu_saturation", severity=rng.uniform(0.45, 0.95), gradual=False)
                elif scenario == "smoke_plus_rgb_hardware":
                    tgen.inject_fault("rgb_camera", "hardware_failure", severity=rng.uniform(0.45, 0.95), gradual=rng.random() < 0.3)
                elif scenario == "smoke_plus_multi_fault":
                    for comp in multi_comps:
                        tgen.inject_fault(comp, "compound_fault", severity=rng.uniform(0.40, 0.95), gradual=rng.random() < 0.3)
                elif scenario == "multi_simultaneous_faults":
                    for comp in multi_comps:
                        tgen.inject_fault(comp, "compound_fault", severity=rng.uniform(0.40, 0.95), gradual=rng.random() < 0.3)
                elif scenario == "staggered_multi_faults":
                    tgen.inject_fault(stagger_comps[0], "staggered_fault", severity=rng.uniform(0.40, 0.95), gradual=False)
                elif scenario == "progressive_wear":
                    comp = rng.choice(FAULT_COMPONENTS)
                    tgen.inject_fault(comp, "progressive_wear", severity=sev_high, gradual=True)
                elif scenario == "recovery_after_clear":
                    comp = rng.choice(["rgb_camera", "motor", "lidar", "comm_radio", "gps"])
                    tgen.inject_fault(comp, "transient_fault", severity=sev_mod, gradual=False)
                elif scenario == "missing_telemetry_noise":
                    comp = rng.choice(FAULT_COMPONENTS)
                    tgen.inject_fault(comp, "noisy_fault", severity=rng.uniform(0.40, 0.95), gradual=False)

            if scenario == "staggered_multi_faults":
                if step == onset2 and len(stagger_comps) >= 2:
                    tgen.inject_fault(stagger_comps[1], "staggered_fault", severity=rng.uniform(0.40, 0.95), gradual=False)
                if step == onset3 and len(stagger_comps) >= 3:
                    tgen.inject_fault(stagger_comps[2], "staggered_fault", severity=rng.uniform(0.40, 0.95), gradual=False)

            if scenario == "intermittent_fault" and step >= onset:
                comp_int = rng.choice(["comm_radio", "gps", "lidar"]) if (step - onset) % 12 == 0 else "comm_radio"
                if (step - onset) % 12 == 0:
                    tgen.inject_fault(comp_int, "intermittent_drop", severity=sev_mod, gradual=False)
                elif (step - onset) % 12 == 6:
                    tgen.clear_fault()

            if scenario == "recovery_after_clear" and step == clear_step:
                tgen.clear_fault()

        tel = tgen.step(local_smoke_density=smoke_t, flight_speed=flight_speed, current_role=role)
        raw_vec = extract_telemetry_features(tel)
        if domain_randomize or ood_regime:
            raw_vec = _apply_domain_randomization(raw_vec, rng, noise_scale=noise_scale, drop_channels=drop_channels)
        feats_seq.append(raw_vec)

        active_sevs = [
            f["current_severity"]
            for c, f in tgen.injected_faults.items()
            if c in FAULT_COMPONENTS and f["current_severity"] >= 0.15
        ]
        fault_vec = [
            1.0 if (c in tgen.injected_faults and tgen.injected_faults[c]["current_severity"] >= 0.15) else 0.0
            for c in FAULT_COMPONENTS
        ]
        max_sev = max(active_sevs) if active_sevs else 0.0
        sev_cls = 0 if max_sev < 0.15 else (2 if max_sev >= 0.70 else 1)

        health_vec = [
            float(tel["rgb_camera"]["hardware_health"]),
            float(tel["thermal_camera"]["hardware_health"]),
            float(tel["lidar"]["hardware_health"]),
            float(tel["motor"]["health"]),
            float(max(0.0, min(1.0, tel["battery"]["remaining_pct"] / 100.0))),
            float(tel["localization"]["accuracy"]),
            float(tel["communication"]["radio_health"]),
        ]

        rgb_faulted = fault_vec[0] > 0.5
        smoke_present = 1.0 if smoke_t >= 0.40 else 0.0
        hw_present = 1.0 if rgb_faulted else 0.0
        if rgb_faulted:
            env_cls = 2
        elif smoke_t >= 0.40:
            env_cls = 1
        else:
            env_cls = 0

        fault_seq.append(fault_vec)
        sev_seq.append(sev_cls)
        health_seq.append(health_vec)
        env_seq.append(env_cls)
        env_ml_seq.append([smoke_present, hw_present])

    return (
        np.array(feats_seq, dtype=np.float32),
        np.array(fault_seq, dtype=np.float32),
        np.array(sev_seq, dtype=np.int64),
        np.array(health_seq, dtype=np.float32),
        np.array(env_seq, dtype=np.int64),
        np.array(env_ml_seq, dtype=np.float32),
    )


def _episodes_to_windows(
    episodes: List[Tuple[int, str, Optional[str]]],
    window_len: int = 30,
    stride: int = 1,
    episode_len: int = 100,
    domain_randomize: bool = True,
) -> Dict[str, np.ndarray]:
    xs, y_fault, y_sev, y_health, y_env, y_env_ml, ep_ids, regimes = [], [], [], [], [], [], [], []
    for seed, scenario, ood_reg in episodes:
        f_seq, flt_seq, sv_seq, h_seq, e_seq, eml_seq = _simulate_episode(
            seed, scenario, episode_len=episode_len, domain_randomize=domain_randomize, ood_regime=ood_reg
        )
        for end in range(window_len, episode_len + 1, stride):
            start = end - window_len
            xs.append(f_seq[start:end])
            y_fault.append(flt_seq[end - 1])
            y_sev.append(sv_seq[end - 1])
            y_health.append(h_seq[end - 1])
            y_env.append(e_seq[end - 1])
            y_env_ml.append(eml_seq[end - 1])
            ep_ids.append(seed)
            regimes.append(ood_reg or scenario)
    return {
        "X": np.array(xs, dtype=np.float32),
        "y_fault": np.array(y_fault, dtype=np.float32),
        "y_severity": np.array(y_sev, dtype=np.int64),
        "y_health": np.array(y_health, dtype=np.float32),
        "y_env": np.array(y_env, dtype=np.int64),
        "y_env_multilabel": np.array(y_env_ml, dtype=np.float32),
        "episode_seeds": np.array(ep_ids, dtype=np.int64),
        "scenario_tags": np.array(regimes),
    }


def generate_ood_benchmark(
    output_dir: Path = DEFAULT_DATA_DIR,
    window_len: int = 30,
    episode_len: int = 90,
) -> Dict[str, Any]:
    """
    Generates separate OOD Development (ood_dev.npz) and Locked OOD Test (ood_test.npz)
    datasets spanning all 10 held-out OOD regimes (A-J) with >= 1,200 test windows.
    """
    dev_eps = [
        (80000 + i, "ood", OOD_REGIMES[i % len(OOD_REGIMES)])
        for i in range(40)
    ]
    test_eps = [
        (90000 + i, "ood", OOD_REGIMES[i % len(OOD_REGIMES)])
        for i in range(60)
    ]
    ood_dev = _episodes_to_windows(dev_eps, window_len=window_len, stride=3, episode_len=episode_len, domain_randomize=True)
    ood_test = _episodes_to_windows(test_eps, window_len=window_len, stride=2, episode_len=episode_len, domain_randomize=True)

    output_dir.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(output_dir / "ood_dev.npz", **ood_dev)
    np.savez_compressed(output_dir / "ood_test.npz", **ood_test)
    return {
        "ood_dev_windows": int(ood_dev["X"].shape[0]),
        "ood_test_windows": int(ood_test["X"].shape[0]),
        "ood_test_fault_positive_counts": {
            FAULT_COMPONENTS[i]: int(ood_test["y_fault"][:, i].sum())
            for i in range(len(FAULT_COMPONENTS))
        },
        "ood_regimes": OOD_REGIMES,
    }


def generate_tcn_dataset(
    num_episodes: int = 1500,
    window_len: int = 30,
    stride: int = 1,
    episode_len: int = 100,
    base_seed: int = 1000,
    output_dir: Path = DEFAULT_DATA_DIR,
) -> Dict[str, Any]:
    """
    Generates episode-split (70% train / 15% val / 15% test) supervised telemetry windows
    with domain randomization, >= 100k windows, zero data leakage, plus OOD benchmarks.
    """
    rng = random.Random(base_seed)
    all_episodes = [
        (base_seed + i, SCENARIO_TYPES[i % len(SCENARIO_TYPES)], None)
        for i in range(num_episodes)
    ]
    rng.shuffle(all_episodes)

    n_train = int(num_episodes * 0.70)
    n_val = int(num_episodes * 0.15)
    train_eps = all_episodes[:n_train]
    val_eps = all_episodes[n_train : n_train + n_val]
    test_eps = all_episodes[n_train + n_val :]

    train_data = _episodes_to_windows(train_eps, window_len=window_len, stride=stride, episode_len=episode_len, domain_randomize=True)
    val_data = _episodes_to_windows(val_eps, window_len=window_len, stride=stride, episode_len=episode_len, domain_randomize=True)
    test_data = _episodes_to_windows(test_eps, window_len=window_len, stride=stride, episode_len=episode_len, domain_randomize=True)

    # Fit normalization strictly on training split
    norm_mean = train_data["X"].mean(axis=(0, 1))
    norm_std = np.maximum(train_data["X"].std(axis=(0, 1)), 1e-5)

    output_dir.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(output_dir / "train.npz", **train_data)
    np.savez_compressed(output_dir / "val.npz", **val_data)
    np.savez_compressed(output_dir / "test.npz", **test_data)

    ood_meta = generate_ood_benchmark(output_dir=output_dir, window_len=window_len, episode_len=90)

    metadata = {
        "dataset_version": "3.0-domain-randomized",
        "window_len": window_len,
        "stride": stride,
        "episode_len": episode_len,
        "num_features": len(FEATURE_NAMES),
        "feature_names": FEATURE_NAMES,
        "fault_components": FAULT_COMPONENTS,
        "severity_classes": SEVERITY_CLASSES,
        "env_classes": ENV_CLASSES,
        "env_multilabel_names": ENV_MULTILABEL_NAMES,
        "split_strategy": "disjoint_episode_seeds_70_15_15",
        "train_episodes": len(train_eps),
        "val_episodes": len(val_eps),
        "test_episodes": len(test_eps),
        "train_windows": int(train_data["X"].shape[0]),
        "val_windows": int(val_data["X"].shape[0]),
        "test_windows": int(test_data["X"].shape[0]),
        "total_windows": int(train_data["X"].shape[0] + val_data["X"].shape[0] + test_data["X"].shape[0]),
        "norm_mean": norm_mean.tolist(),
        "norm_std": norm_std.tolist(),
        "ood_benchmark": ood_meta,
        "label_distribution": {
            "train_severity_counts": [int((train_data["y_severity"] == i).sum()) for i in range(3)],
            "val_severity_counts": [int((val_data["y_severity"] == i).sum()) for i in range(3)],
            "test_severity_counts": [int((test_data["y_severity"] == i).sum()) for i in range(3)],
            "train_env_counts": [int((train_data["y_env"] == i).sum()) for i in range(3)],
            "train_fault_positive_counts": [int(train_data["y_fault"][:, i].sum()) for i in range(len(FAULT_COMPONENTS))],
        },
    }
    (output_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return metadata


if __name__ == "__main__":
    meta = generate_tcn_dataset()
    print(json.dumps({k: v for k, v in meta.items() if k not in ("norm_mean", "norm_std")}, indent=2))
