import json
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F

ROLES = [
    "Search and exploration",
    "Victim detection",
    "Mapping and reconnaissance",
    "Communication relay",
    "Return to Home / Land",
]

DEFAULT_ROLE_CKPT = Path(__file__).resolve().parent / "checkpoints" / "role_policy.pt"
DEFAULT_ROLE_METRICS = Path(__file__).resolve().parent / "checkpoints" / "role_policy_metrics.json"


class RolePolicyNet(nn.Module):
    """
    Core AI for Safety-Constrained Role-Switching Decisions.
    Takes a 19-dimensional vector combining:
      - Deeper Health Scan & Capability Estimation (8D capabilities, diagnostic confidence,
        fault severity, smoke-occlusion flag)
      - Mission & Swarm Status (unexplored area ratio, undetected victims ratio,
        mesh partition flag, battery reserve)
      - Current Role Context (4 active operational role flags)
    Outputs logits over the 5 mission roles.
    """

    def __init__(self, input_dim: int = 19, hidden_dim: int = 64, num_roles: int = 5):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(input_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.GELU(),
            nn.Dropout(0.1),
            nn.Linear(hidden_dim, hidden_dim // 2),
            nn.LayerNorm(hidden_dim // 2),
            nn.GELU(),
            nn.Linear(hidden_dim // 2, num_roles),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x)


def encode_role_decision_features(
    cap: Dict[str, float],
    battery_pct: float,
    diagnostic_confidence: float = 0.95,
    scan_outcome: Optional[Dict[str, Any]] = None,
    mission_context: Optional[Dict[str, Any]] = None,
    current_role: str = "Search and exploration",
) -> List[float]:
    """Builds the deterministic 19D feature vector for RolePolicyNet."""
    scan = scan_outcome or {}
    mission = mission_context or {}

    severity_str = str(scan.get("overall_severity", "NONE")).upper()
    severity_norm = 1.0 if severity_str == "CRITICAL" else (0.5 if severity_str == "MODERATE" else 0.0)
    primary_cat = str(scan.get("primary_fault", {}).get("category", "NOMINAL")).upper()
    is_smoke = 1.0 if "SMOKE" in primary_cat else 0.0

    unexplored_ratio = max(0.0, min(1.0, float(mission.get("unexplored_ratio", 0.6))))
    undetected_victims_ratio = max(0.0, min(1.0, float(mission.get("undetected_victims_ratio", 0.5))))
    mesh_partitioned = 1.0 if mission.get("mesh_partitioned", False) else 0.0
    battery_norm = max(0.0, min(1.0, float(battery_pct) / 100.0))

    return [
        float(cap.get("c_RGB", 1.0)),
        float(cap.get("c_Thermal", 1.0)),
        float(cap.get("c_LiDAR", 1.0)),
        float(cap.get("c_Communication", 1.0)),
        float(cap.get("c_Mobility", 1.0)),
        float(cap.get("c_Localization", 1.0)),
        float(cap.get("c_Energy", 1.0)),
        float(cap.get("c_Compute", 1.0)),
        max(0.0, min(1.0, float(diagnostic_confidence))),
        severity_norm,
        is_smoke,
        unexplored_ratio,
        undetected_victims_ratio,
        mesh_partitioned,
        battery_norm,
        1.0 if current_role == "Search and exploration" else 0.0,
        1.0 if current_role == "Victim detection" else 0.0,
        1.0 if current_role == "Mapping and reconnaissance" else 0.0,
        1.0 if current_role == "Communication relay" else 0.0,
    ]


class RolePolicyEvaluator:
    """Loads the trained RolePolicyNet checkpoint and predicts role probabilities."""

    def __init__(self, checkpoint_path: Optional[Path] = None):
        self.checkpoint_path = Path(checkpoint_path) if checkpoint_path else DEFAULT_ROLE_CKPT
        self.model = RolePolicyNet()
        self.checkpoint_loaded = False
        self.metrics: Dict[str, Any] = {}
        self._load_checkpoint()
        self.model.eval()

    def _load_checkpoint(self) -> None:
        if self.checkpoint_path.exists():
            try:
                ckpt = torch.load(self.checkpoint_path, map_location="cpu", weights_only=True)
                self.model.load_state_dict(ckpt["model_state_dict"])
                self.checkpoint_loaded = True
            except Exception:
                self.checkpoint_loaded = False
        if DEFAULT_ROLE_METRICS.exists():
            try:
                self.metrics = json.loads(DEFAULT_ROLE_METRICS.read_text(encoding="utf-8"))
            except Exception:
                self.metrics = {}

    def predict_role_probabilities(
        self,
        cap: Dict[str, float],
        battery_pct: float,
        diagnostic_confidence: float = 0.95,
        scan_outcome: Optional[Dict[str, Any]] = None,
        mission_context: Optional[Dict[str, Any]] = None,
        current_role: str = "Search and exploration",
    ) -> Dict[str, Any]:
        feats = encode_role_decision_features(
            cap=cap,
            battery_pct=battery_pct,
            diagnostic_confidence=diagnostic_confidence,
            scan_outcome=scan_outcome,
            mission_context=mission_context,
            current_role=current_role,
        )
        x = torch.tensor([feats], dtype=torch.float32)
        with torch.no_grad():
            logits = self.model(x)
            probs = F.softmax(logits, dim=-1)[0].tolist()

        role_probs = {ROLES[i]: round(float(probs[i]), 4) for i in range(len(ROLES))}
        return {
            "ai_model": "PyTorch-RolePolicyNet",
            "model_trained": self.checkpoint_loaded,
            "probabilities": role_probs,
            "features": feats,
        }
