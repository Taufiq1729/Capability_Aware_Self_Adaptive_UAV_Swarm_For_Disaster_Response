import json
import time
from collections import deque
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from app.edge_ai.dataset_generator import (
    FEATURE_NAMES,
    FAULT_COMPONENTS,
    SEVERITY_CLASSES,
    ENV_CLASSES,
    extract_telemetry_features,
)

DEFAULT_TCN_CKPT = Path(__file__).resolve().parent / "checkpoints" / "swarm_health_tcn.pt"


class CausalConv1d(nn.Module):
    """1D convolution with strict left-only causal padding."""

    def __init__(self, in_ch: int, out_ch: int, kernel_size: int, dilation: int = 1):
        super().__init__()
        self.pad = (kernel_size - 1) * dilation
        self.conv = nn.Conv1d(in_ch, out_ch, kernel_size, dilation=dilation, padding=0)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        if self.pad > 0:
            x = F.pad(x, (self.pad, 0))
        return self.conv(x)


class TemporalBlock(nn.Module):
    """Residual dilated causal TCN block with BatchNorm1d, GELU, and Dropout."""

    def __init__(self, in_ch: int, out_ch: int, kernel_size: int = 3, dilation: int = 1, dropout: float = 0.15):
        super().__init__()
        self.net = nn.Sequential(
            CausalConv1d(in_ch, out_ch, kernel_size, dilation=dilation),
            nn.BatchNorm1d(out_ch),
            nn.GELU(),
            nn.Dropout(dropout),
            CausalConv1d(out_ch, out_ch, kernel_size, dilation=dilation),
            nn.BatchNorm1d(out_ch),
            nn.GELU(),
            nn.Dropout(dropout),
        )
        self.downsample = nn.Conv1d(in_ch, out_ch, kernel_size=1) if in_ch != out_ch else nn.Identity()
        self.act = nn.GELU()

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.act(self.net(x) + self.downsample(x))


class TemporalAttentionPool(nn.Module):
    """Learns attention weights across timesteps (B, C, T) -> (B, C)."""

    def __init__(self, channels: int):
        super().__init__()
        self.attn = nn.Sequential(
            nn.Linear(channels, channels // 2),
            nn.Tanh(),
            nn.Linear(channels // 2, 1),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # x: (B, C, T) -> (B, T, C)
        xt = x.transpose(1, 2)
        weights = F.softmax(self.attn(xt), dim=1)  # (B, T, 1)
        return (xt * weights).sum(dim=1)


class SwarmHealthTCN(nn.Module):
    """
    Multi-Task Temporal Convolutional Network (TCN) for UAV Fault Diagnosis.
    Input shape: (B, T, F) where F = 18 physical telemetry channels.
    Outputs:
      - fault_logits: (B, 7) multi-label fault logits
      - severity_logits: (B, 3) [NOMINAL, MODERATE, CRITICAL]
      - health_pred: (B, 7) continuous component health in [0, 1]
      - env_logits: (B, 3) [NO_FAULT, ENVIRONMENTAL_SMOKE_OCCLUSION, OPTICAL_HARDWARE_FAILURE]
    """

    ARCH_ID = "SwarmHealthTCN-v1"

    def __init__(
        self,
        num_features: int = 18,
        hidden_dim: int = 64,
        num_components: int = 7,
        kernel_size: int = 3,
        dilations: Tuple[int, ...] = (1, 2, 4),
        dropout: float = 0.15,
        use_attention: bool = True,
    ):
        super().__init__()
        self.num_features = num_features
        self.hidden_dim = hidden_dim
        self.use_attention = use_attention

        self.input_proj = nn.Sequential(
            nn.Conv1d(num_features, hidden_dim, kernel_size=1),
            nn.BatchNorm1d(hidden_dim),
            nn.GELU(),
        )
        self.tcn_blocks = nn.Sequential(
            *[
                TemporalBlock(hidden_dim, hidden_dim, kernel_size=kernel_size, dilation=d, dropout=dropout)
                for d in dilations
            ]
        )
        self.pool = TemporalAttentionPool(hidden_dim) if use_attention else None

        self.shared_fc = nn.Sequential(
            nn.Linear(hidden_dim, hidden_dim),
            nn.LayerNorm(hidden_dim),
            nn.GELU(),
            nn.Dropout(dropout),
        )

        self.fault_head = nn.Sequential(nn.Linear(hidden_dim, 32), nn.GELU(), nn.Linear(32, num_components))
        self.severity_head = nn.Sequential(nn.Linear(hidden_dim, 32), nn.GELU(), nn.Linear(32, 3))
        self.health_head = nn.Sequential(nn.Linear(hidden_dim, 32), nn.GELU(), nn.Linear(32, num_components), nn.Sigmoid())
        self.env_head = nn.Sequential(nn.Linear(hidden_dim, 32), nn.GELU(), nn.Linear(32, 3))

        self._init_weights()

    def _init_weights(self) -> None:
        for m in self.modules():
            if isinstance(m, (nn.Conv1d, nn.Linear)):
                nn.init.kaiming_normal_(m.weight, nonlinearity="relu")
                if m.bias is not None:
                    nn.init.constant_(m.bias, 0.0)

    def forward(self, x: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        # x: (B, T, F) -> (B, F, T)
        h = self.input_proj(x.transpose(1, 2))
        h = self.tcn_blocks(h)
        pooled = self.pool(h) if self.pool is not None else h.mean(dim=-1)
        rep = self.shared_fc(pooled)
        return (
            self.fault_head(rep),
            self.severity_head(rep),
            self.health_head(rep),
            self.env_head(rep),
        )


SwarmHealthNet = SwarmHealthTCN


class Baseline1DCNN(nn.Module):
    """Standard non-dilated 1D-CNN baseline for Section 10 comparison."""

    def __init__(self, num_features: int = 18, hidden_dim: int = 64, num_components: int = 7):
        super().__init__()
        self.encoder = nn.Sequential(
            nn.Conv1d(num_features, hidden_dim, kernel_size=3, padding=1),
            nn.BatchNorm1d(hidden_dim),
            nn.GELU(),
            nn.Conv1d(hidden_dim, hidden_dim, kernel_size=3, padding=1),
            nn.BatchNorm1d(hidden_dim),
            nn.GELU(),
            nn.AdaptiveAvgPool1d(1),
        )
        self.fault_head = nn.Linear(hidden_dim, num_components)
        self.severity_head = nn.Linear(hidden_dim, 3)
        self.health_head = nn.Sequential(nn.Linear(hidden_dim, num_components), nn.Sigmoid())
        self.env_head = nn.Linear(hidden_dim, 3)

    def forward(self, x: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        rep = self.encoder(x.transpose(1, 2)).squeeze(-1)
        return self.fault_head(rep), self.severity_head(rep), self.health_head(rep), self.env_head(rep)


class BaselineCNNBiGRU(nn.Module):
    """CNN-BiGRU temporal baseline for Section 10 comparison."""

    def __init__(self, num_features: int = 18, hidden_dim: int = 48, num_components: int = 7):
        super().__init__()
        self.conv = nn.Sequential(
            nn.Conv1d(num_features, hidden_dim, kernel_size=3, padding=1),
            nn.GELU(),
        )
        self.gru = nn.GRU(hidden_dim, hidden_dim // 2, batch_first=True, bidirectional=True)
        self.fault_head = nn.Linear(hidden_dim, num_components)
        self.severity_head = nn.Linear(hidden_dim, 3)
        self.health_head = nn.Sequential(nn.Linear(hidden_dim, num_components), nn.Sigmoid())
        self.env_head = nn.Linear(hidden_dim, 3)

    def forward(self, x: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        c = self.conv(x.transpose(1, 2)).transpose(1, 2)
        out, _ = self.gru(c)
        rep = out[:, -1, :]
        return self.fault_head(rep), self.severity_head(rep), self.health_head(rep), self.env_head(rep)


class PyTorchHealthEvaluator:
    """
    Loads the trained SwarmHealthTCN checkpoint + normalization stats,
    maintains a rolling temporal window of 18D telemetry vectors, and
    returns multi-label faults, severity, component health, environmental
    disambiguation, and temperature-calibrated diagnostic confidence.
    """

    COMPONENT_NAMES = FAULT_COMPONENTS
    SEVERITY_CLASSES = SEVERITY_CLASSES
    ENV_CLASSES = ENV_CLASSES

    def __init__(self, checkpoint_path: Optional[Path] = None, window_len: int = 30):
        self.checkpoint_path = Path(checkpoint_path) if checkpoint_path else DEFAULT_TCN_CKPT
        self.window_len = window_len
        self.num_features = len(FEATURE_NAMES)
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

        self.model = SwarmHealthTCN(num_features=self.num_features, num_components=len(self.COMPONENT_NAMES)).to(self.device)
        self.checkpoint_loaded = False
        self.load_error: Optional[str] = None
        self.norm_mean = np.zeros(self.num_features, dtype=np.float32)
        self.norm_std = np.ones(self.num_features, dtype=np.float32)
        self.temperature_sev = 1.0
        self.temperature_env = 1.0
        self.test_metrics: Dict[str, Any] = {}
        self.window_buffer: deque = deque(maxlen=self.window_len)

        self._load_checkpoint()
        self.model.eval()

    def _load_checkpoint(self) -> None:
        if not self.checkpoint_path.exists():
            self.checkpoint_loaded = False
            self.load_error = f"Missing TCN checkpoint at {self.checkpoint_path}"
            return

        try:
            ckpt = torch.load(self.checkpoint_path, map_location=self.device, weights_only=False)
            if ckpt.get("arch") != SwarmHealthTCN.ARCH_ID or ckpt.get("num_features") != self.num_features:
                self.checkpoint_loaded = False
                self.load_error = "Incompatible TCN checkpoint architecture or feature dimension"
                return

            self.window_len = int(ckpt.get("window_len", self.window_len))
            self.window_buffer = deque(maxlen=self.window_len)
            self.model.load_state_dict(ckpt["model_state_dict"])
            self.norm_mean = np.array(ckpt["norm_mean"], dtype=np.float32)
            self.norm_std = np.maximum(np.array(ckpt["norm_std"], dtype=np.float32), 1e-5)
            self.temperature_sev = float(ckpt.get("temperature_sev", 1.0))
            self.temperature_env = float(ckpt.get("temperature_env", 1.0))
            self.test_metrics = ckpt.get("test_metrics", {})
            self.checkpoint_loaded = True
            self.load_error = None
        except Exception as exc:
            self.checkpoint_loaded = False
            self.load_error = f"Checkpoint load error: {exc}"

    def extract_sequence_tensor(self, telemetry: Dict[str, Any]) -> torch.Tensor:
        raw_vec = np.array(extract_telemetry_features(telemetry), dtype=np.float32)
        norm_vec = (raw_vec - self.norm_mean) / self.norm_std
        self.window_buffer.append(norm_vec)

        seq = list(self.window_buffer)
        if len(seq) < self.window_len:
            pad = [seq[0]] * (self.window_len - len(seq))
            seq = pad + seq

        arr = np.array(seq, dtype=np.float32)  # (T, F)
        return torch.from_numpy(arr).unsqueeze(0).to(self.device)

    def evaluate(self, telemetry: Dict[str, Any], mc_samples: int = 1) -> Dict[str, Any]:
        t0 = time.perf_counter()
        x = self.extract_sequence_tensor(telemetry)

        if not self.checkpoint_loaded:
            inf_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            return {
                "model_type": SwarmHealthTCN.ARCH_ID,
                "model_trained": False,
                "load_error": self.load_error,
                "confidence_source": "untrained_fallback",
                "fault_probabilities": {c: 0.0 for c in self.COMPONENT_NAMES},
                "predicted_faults": [],
                "component_health": {c: 0.5 for c in self.COMPONENT_NAMES},
                "severity_class": "MODERATE",
                "severity_probabilities": {s: round(1.0 / 3.0, 3) for s in self.SEVERITY_CLASSES},
                "env_class": "NO_FAULT",
                "env_probabilities": {e: round(1.0 / 3.0, 3) for e in self.ENV_CLASSES},
                "diagnostic_confidence": 0.45,
                "uncertainty_std": 0.5,
                "model_inference_ms": inf_ms,
                "torch_version": torch.__version__,
            }

        self.model.eval()
        with torch.no_grad():
            fault_logits, sev_logits, health_pred, env_logits = self.model(x)
            fault_probs = torch.sigmoid(fault_logits)[0].cpu().numpy()
            sev_probs = F.softmax(sev_logits / max(0.1, self.temperature_sev), dim=-1)[0].cpu().numpy()
            env_probs = F.softmax(env_logits / max(0.1, self.temperature_env), dim=-1)[0].cpu().numpy()
            health_np = health_pred[0].cpu().numpy()

        uncertainty_std = 0.0
        if mc_samples > 1:
            # Enable dropout only for stochastic MC uncertainty estimation
            for m in self.model.modules():
                if isinstance(m, nn.Dropout):
                    m.train()
            mc_sev = []
            with torch.no_grad():
                for _ in range(mc_samples):
                    _, s_l, _, _ = self.model(x)
                    mc_sev.append(F.softmax(s_l / max(0.1, self.temperature_sev), dim=-1)[0].cpu().numpy())
            self.model.eval()
            uncertainty_std = float(np.mean(np.std(np.array(mc_sev), axis=0)))

        sev_idx = int(np.argmax(sev_probs))
        env_idx = int(np.argmax(env_probs))
        max_sev_prob = float(sev_probs[sev_idx])
        diag_conf = max(0.05, min(0.99, max_sev_prob - 0.5 * uncertainty_std))

        predicted_faults = [
            self.COMPONENT_NAMES[i]
            for i in range(len(self.COMPONENT_NAMES))
            if float(fault_probs[i]) >= 0.5
        ]
        inf_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        return {
            "model_type": SwarmHealthTCN.ARCH_ID,
            "model_trained": True,
            "confidence_source": "calibrated_temperature_tcn",
            "fault_probabilities": {
                self.COMPONENT_NAMES[i]: round(float(fault_probs[i]), 4)
                for i in range(len(self.COMPONENT_NAMES))
            },
            "predicted_faults": predicted_faults,
            "component_health": {
                self.COMPONENT_NAMES[i]: round(float(health_np[i]), 3)
                for i in range(len(self.COMPONENT_NAMES))
            },
            "severity_class": self.SEVERITY_CLASSES[sev_idx],
            "severity_probabilities": {
                self.SEVERITY_CLASSES[i]: round(float(sev_probs[i]), 4)
                for i in range(3)
            },
            "env_class": self.ENV_CLASSES[env_idx],
            "env_probabilities": {
                self.ENV_CLASSES[i]: round(float(env_probs[i]), 4)
                for i in range(3)
            },
            "diagnostic_confidence": round(diag_conf, 4),
            "uncertainty_std": round(uncertainty_std, 4),
            "temperature_sev": round(self.temperature_sev, 3),
            "model_inference_ms": inf_ms,
            "torch_version": torch.__version__,
        }
