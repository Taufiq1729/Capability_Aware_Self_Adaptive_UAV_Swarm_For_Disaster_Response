import json
import random
from pathlib import Path
from typing import Dict, Any, List, Tuple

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
    "multi_simultaneous_faults",
    "intermittent_fault",
    "progressive_wear",
    "recovery_after_clear",
]

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "tcn_dataset"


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
        float(bat.get("remaining_pct", 100.0)),
        float(bat.get("voltage_v", 24.8)),
        float(bat.get("temperature_c", 28.0)),
        float(bat.get("drain_rate_pct", 0.35)),
        float(mot.get("vibration_g", 0.8)),
        float(mot.get("temperature_c", 42.0)),
        float(rgb.get("fps", 30.0)),
        float(rgb.get("clarity_index", 1.0)),
        float(thm.get("netd_mk", 48.0)),
        float(thm.get("drift_offset", 0.0)),
        float(lid.get("point_rate_hz", 98000.0)),
        float(lid.get("range_noise_cm", 1.2)),
        float(gps.get("hdop", 0.9)),
        float(gps.get("position_drift_m", 0.2)),
        float(rad.get("rssi_dbm", -55.0)),
        float(rad.get("packet_loss_rate", 0.02)),
        float(cmp.get("cpu_load_pct", 35.0)),
        float(env.get("smoke_density", 0.0)),
    ]


def _simulate_episode(
    seed: int,
    scenario: str,
    episode_len: int = 90,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Simulates one UAV telemetry episode using TelemetryGenerator and records
    ground-truth labels directly from injected faults and simulator state.
    """
    rng = random.Random(seed)
    random.seed(seed)
    tgen = TelemetryGenerator(f"UAV-SIM-{seed}")
    tgen.battery_level = rng.uniform(55.0, 100.0)

    roles = ["Search and exploration", "Victim detection", "Mapping and reconnaissance", "Communication relay"]
    role = rng.choice(roles)
    flight_speed = 4.0 if role == "Communication relay" else rng.uniform(10.0, 18.0)

    onset = rng.randint(10, max(15, episode_len // 3))
    clear_step = rng.randint(onset + 18, episode_len - 10) if scenario == "recovery_after_clear" else episode_len + 10
    base_smoke = rng.uniform(0.55, 0.92) if scenario == "smoke_without_hardware_fault" else rng.uniform(0.0, 0.28)
    sev_high = rng.uniform(0.72, 0.98)
    sev_mod = rng.uniform(0.35, 0.68)

    feats_seq = []
    fault_seq = []
    sev_seq = []
    health_seq = []
    env_seq = []

    for step in range(episode_len):
        smoke_t = max(0.0, min(1.0, base_smoke + rng.uniform(-0.05, 0.05)))

        if step == onset:
            if scenario == "sudden_rgb_failure":
                tgen.inject_fault("rgb_camera", "hardware_failure", severity=sev_high, gradual=False)
            elif scenario == "gradual_rgb_degradation":
                tgen.inject_fault("rgb_camera", "sensor_drift", severity=sev_high, gradual=True)
            elif scenario == "thermal_failure":
                tgen.inject_fault("thermal_camera", "sensor_drift", severity=rng.uniform(0.45, 0.95), gradual=rng.random() < 0.4)
            elif scenario == "lidar_degradation":
                tgen.inject_fault("lidar", "hardware_failure", severity=rng.uniform(0.45, 0.95), gradual=rng.random() < 0.4)
            elif scenario == "motor_vibration":
                tgen.inject_fault("motor", "vibration_seizure", severity=rng.uniform(0.45, 0.95), gradual=False)
            elif scenario == "motor_overheating":
                tgen.inject_fault("motor", "thermal_overheat", severity=rng.uniform(0.55, 0.95), gradual=True)
            elif scenario == "battery_degradation":
                tgen.inject_fault("battery", rng.choice(["rapid_discharge", "cell_undervoltage"]), severity=rng.uniform(0.50, 0.95), gradual=False)
            elif scenario == "gps_failure":
                tgen.inject_fault("gps", "multipath_drift", severity=rng.uniform(0.45, 0.95), gradual=rng.random() < 0.4)
            elif scenario == "comm_degradation":
                tgen.inject_fault("comm_radio", "packet_corruption", severity=rng.uniform(0.45, 0.95), gradual=rng.random() < 0.4)
            elif scenario == "compute_overload":
                tgen.inject_fault("compute", "cpu_saturation", severity=rng.uniform(0.50, 0.95), gradual=False)
            elif scenario == "multi_simultaneous_faults":
                k = rng.choice([2, 3])
                for comp in rng.sample(FAULT_COMPONENTS, k):
                    tgen.inject_fault(comp, "compound_fault", severity=rng.uniform(0.45, 0.95), gradual=rng.random() < 0.3)
            elif scenario == "progressive_wear":
                comp = rng.choice(FAULT_COMPONENTS)
                tgen.inject_fault(comp, "progressive_wear", severity=sev_high, gradual=True)
            elif scenario == "recovery_after_clear":
                comp = rng.choice(["rgb_camera", "motor", "lidar", "comm_radio"])
                tgen.inject_fault(comp, "transient_fault", severity=sev_mod, gradual=False)

        if scenario == "intermittent_fault" and step >= onset:
            if (step - onset) % 12 == 0:
                tgen.inject_fault("comm_radio", "intermittent_drop", severity=sev_mod, gradual=False)
            elif (step - onset) % 12 == 6:
                tgen.clear_fault("comm_radio")

        if scenario == "recovery_after_clear" and step == clear_step:
            tgen.clear_fault()

        tel = tgen.step(local_smoke_density=smoke_t, flight_speed=flight_speed, current_role=role)
        feats_seq.append(extract_telemetry_features(tel))

        # Ground truth directly from simulator's injected_faults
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
        if rgb_faulted:
            env_cls = 2  # OPTICAL_HARDWARE_FAILURE
        elif smoke_t >= 0.40:
            env_cls = 1  # ENVIRONMENTAL_SMOKE_OCCLUSION
        else:
            env_cls = 0  # NO_FAULT

        fault_seq.append(fault_vec)
        sev_seq.append(sev_cls)
        health_seq.append(health_vec)
        env_seq.append(env_cls)

    return (
        np.array(feats_seq, dtype=np.float32),
        np.array(fault_seq, dtype=np.float32),
        np.array(sev_seq, dtype=np.int64),
        np.array(health_seq, dtype=np.float32),
        np.array(env_seq, dtype=np.int64),
    )


def _episodes_to_windows(
    episodes: List[Tuple[int, str]],
    window_len: int = 30,
    stride: int = 2,
    episode_len: int = 90,
) -> Dict[str, np.ndarray]:
    xs, y_fault, y_sev, y_health, y_env, ep_ids = [], [], [], [], [], []
    for seed, scenario in episodes:
        f_seq, flt_seq, sv_seq, h_seq, e_seq = _simulate_episode(seed, scenario, episode_len=episode_len)
        for end in range(window_len, episode_len + 1, stride):
            start = end - window_len
            xs.append(f_seq[start:end])
            y_fault.append(flt_seq[end - 1])
            y_sev.append(sv_seq[end - 1])
            y_health.append(h_seq[end - 1])
            y_env.append(e_seq[end - 1])
            ep_ids.append(seed)
    return {
        "X": np.array(xs, dtype=np.float32),
        "y_fault": np.array(y_fault, dtype=np.float32),
        "y_severity": np.array(y_sev, dtype=np.int64),
        "y_health": np.array(y_health, dtype=np.float32),
        "y_env": np.array(y_env, dtype=np.int64),
        "episode_seeds": np.array(ep_ids, dtype=np.int64),
    }


def generate_tcn_dataset(
    num_episodes: int = 640,
    window_len: int = 30,
    stride: int = 2,
    episode_len: int = 96,
    base_seed: int = 1000,
    output_dir: Path = DEFAULT_DATA_DIR,
) -> Dict[str, Any]:
    """
    Generates episode-split (70% train / 15% val / 15% test) supervised telemetry windows
    with zero data leakage across splits.
    """
    rng = random.Random(base_seed)
    all_episodes = [
        (base_seed + i, SCENARIO_TYPES[i % len(SCENARIO_TYPES)])
        for i in range(num_episodes)
    ]
    rng.shuffle(all_episodes)

    n_train = int(num_episodes * 0.70)
    n_val = int(num_episodes * 0.15)
    train_eps = all_episodes[:n_train]
    val_eps = all_episodes[n_train : n_train + n_val]
    test_eps = all_episodes[n_train + n_val :]

    train_data = _episodes_to_windows(train_eps, window_len=window_len, stride=stride, episode_len=episode_len)
    val_data = _episodes_to_windows(val_eps, window_len=window_len, stride=stride, episode_len=episode_len)
    test_data = _episodes_to_windows(test_eps, window_len=window_len, stride=stride, episode_len=episode_len)

    # Fit normalization strictly on training split
    norm_mean = train_data["X"].mean(axis=(0, 1))
    norm_std = np.maximum(train_data["X"].std(axis=(0, 1)), 1e-5)

    output_dir.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(output_dir / "train.npz", **train_data)
    np.savez_compressed(output_dir / "val.npz", **val_data)
    np.savez_compressed(output_dir / "test.npz", **test_data)

    metadata = {
        "window_len": window_len,
        "stride": stride,
        "episode_len": episode_len,
        "num_features": len(FEATURE_NAMES),
        "feature_names": FEATURE_NAMES,
        "fault_components": FAULT_COMPONENTS,
        "severity_classes": SEVERITY_CLASSES,
        "env_classes": ENV_CLASSES,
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
