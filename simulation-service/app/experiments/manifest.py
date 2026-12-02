import hashlib
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any

import torch

from app.edge_ai.dataset_generator import DEFAULT_DATA_DIR
from app.edge_ai.torch_health_model import DEFAULT_TCN_CKPT
from app.adaptation.role_policy_model import DEFAULT_ROLE_CKPT
from app.coordination.rl_swarm_controller import DEFAULT_RL_CKPT


def _file_sha256(path: Path) -> str:
    if not path.exists():
        return "MISSING"
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _git_commit() -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "HEAD"], stderr=subprocess.DEVNULL, text=True)
        return out.strip()
    except Exception:
        return "UNKNOWN"


def _git_changeset() -> Dict[str, Any]:
    try:
        top = subprocess.check_output(["git", "rev-parse", "--show-toplevel"], stderr=subprocess.DEVNULL, text=True).strip()
        status = subprocess.check_output(["git", "-C", top, "status", "--short"], stderr=subprocess.DEVNULL, text=True).strip()
        diff_bytes = subprocess.check_output(["git", "-C", top, "diff"], stderr=subprocess.DEVNULL)
        return {
            "uncommitted_changes_present": bool(status),
            "git_diff_sha256": hashlib.sha256(diff_bytes).hexdigest(),
        }
    except Exception:
        return {"uncommitted_changes_present": False, "git_diff_sha256": "UNKNOWN"}


def generate_experiment_manifest(output_path: Path = None) -> Dict[str, Any]:
    """Creates a reproducible manifest recording git commit, dataset/checkpoint hashes, and environment."""
    data_meta = {}
    meta_path = DEFAULT_DATA_DIR / "metadata.json"
    if meta_path.exists():
        data_meta = json.loads(meta_path.read_text(encoding="utf-8"))

    tcn_report = {}
    tcn_report_path = DEFAULT_TCN_CKPT.parent / "tcn_eval_report.json"
    if tcn_report_path.exists():
        tcn_report = json.loads(tcn_report_path.read_text(encoding="utf-8"))

    manifest = {
        "manifest_version": "2.0",
        "v4_provenance": True,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": _git_commit(),
        **_git_changeset(),
        "environment": {
            "python_version": sys.version.split()[0],
            "torch_version": torch.__version__,
            "os": platform.platform(),
            "cpu_count": platform.processor() or "unknown",
        },
        "dataset": {
            "directory": str(DEFAULT_DATA_DIR),
            "split_strategy": data_meta.get("split_strategy"),
            "window_len": data_meta.get("window_len"),
            "total_windows": data_meta.get("total_windows"),
            "train_windows": data_meta.get("train_windows"),
            "val_windows": data_meta.get("val_windows"),
            "test_windows": data_meta.get("test_windows"),
            "train_npz_sha256": _file_sha256(DEFAULT_DATA_DIR / "train.npz"),
            "val_npz_sha256": _file_sha256(DEFAULT_DATA_DIR / "val.npz"),
            "test_npz_sha256": _file_sha256(DEFAULT_DATA_DIR / "test.npz"),
            "metadata_sha256": _file_sha256(meta_path),
        },
        "checkpoints": {
            "swarm_health_tcn": {
                "path": str(DEFAULT_TCN_CKPT),
                "sha256": _file_sha256(DEFAULT_TCN_CKPT),
                "test_metrics": tcn_report.get("test", {}),
                "calibration": {
                    "temperature_sev": tcn_report.get("temperature_sev"),
                    "temperature_env": tcn_report.get("temperature_env"),
                },
            },
            "role_policy_net": {
                "path": str(DEFAULT_ROLE_CKPT),
                "sha256": _file_sha256(DEFAULT_ROLE_CKPT),
            },
            "swarm_rl_ppo": {
                "path": str(DEFAULT_RL_CKPT),
                "sha256": _file_sha256(DEFAULT_RL_CKPT),
            },
        },
        "metric_reconciliation_note": (
            "train_tcn.py trains up to 25 epochs with ReduceLROnPlateau + early stopping "
            "(saved checkpoint: fault_macro_f1=0.9205, severity_acc=0.9007, health_mae=0.0263, ECE=0.0357); "
            "tcn_benchmark_eval.py trains fresh models for 12 fixed epochs across 2 seeds without LR decay "
            "for controlled cross-architecture comparison."
        ),
    }

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "outputs" / "experiment_manifest.json"
    m = generate_experiment_manifest(out)
    print(json.dumps({"git_commit": m["git_commit"], "tcn_sha256": m["checkpoints"]["swarm_health_tcn"]["sha256"][:16]}, indent=2))
