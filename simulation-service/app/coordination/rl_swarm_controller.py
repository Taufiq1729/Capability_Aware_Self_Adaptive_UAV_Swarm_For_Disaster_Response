import json
import math
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.distributions import Normal

RL_ROLES = [
    "Search and exploration",
    "Victim detection",
    "Mapping and reconnaissance",
    "Communication relay",
    "Return to Home / Land",
]

DEFAULT_RL_CKPT = Path(__file__).resolve().parent / "checkpoints" / "swarm_rl_ppo.pt"
DEFAULT_RL_METRICS = Path(__file__).resolve().parent / "checkpoints" / "swarm_rl_metrics.json"


class SwarmActorCritic(nn.Module):
    """
    Lightweight CTDE Parameter-Shared Actor-Critic network (Squashed-Gaussian PPO).
    Input: 18D local observation + role one-hot.
    Actor outputs unconstrained Gaussian mean; actions are tanh-squashed to (-1, 1)
    with exact Jacobian log-probability correction so PPO ratios are mathematically consistent.
    Critic outputs state value V(s).
    """

    ARCH_ID = "SquashedPPO"
    OBS_DIM = 18
    ACTION_DIM = 2

    def __init__(self, obs_dim: int = 18, hidden_dim: int = 64, action_dim: int = 2):
        super().__init__()
        self.obs_dim = obs_dim
        self.action_dim = action_dim
        self.actor = nn.Sequential(
            nn.Linear(obs_dim, hidden_dim),
            nn.Tanh(),
            nn.Linear(hidden_dim, hidden_dim),
            nn.Tanh(),
            nn.Linear(hidden_dim, action_dim),
        )
        self.critic = nn.Sequential(
            nn.Linear(obs_dim, hidden_dim),
            nn.Tanh(),
            nn.Linear(hidden_dim, hidden_dim),
            nn.Tanh(),
            nn.Linear(hidden_dim, 1),
        )
        self.log_std = nn.Parameter(torch.full((action_dim,), -0.6))

    def forward(self, obs: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        mean = self.actor(obs)
        value = self.critic(obs).squeeze(-1)
        return mean, value

    def get_action_and_value(
        self, obs: torch.Tensor, action: Optional[torch.Tensor] = None
    ) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        mean, value = self.forward(obs)
        std = torch.exp(self.log_std.clamp(-5.0, 2.0)).expand_as(mean)
        base_dist = Normal(mean, std)

        if action is None:
            u = base_dist.rsample()
            squashed = torch.tanh(u)
        else:
            squashed = action.clamp(-0.99999, 0.99999)
            u = torch.atanh(squashed)

        # Change-of-variables Jacobian correction:
        # log pi(a|s) = log N(u|mu, sigma) - sum log(1 - tanh^2(u))
        # Using stable identity: log(1 - tanh^2(u)) = 2 * (log(2) - u - softplus(-2*u))
        jacobian = 2.0 * (math.log(2.0) - u - F.softplus(-2.0 * u))
        log_prob = (base_dist.log_prob(u) - jacobian).sum(dim=-1)
        entropy = base_dist.entropy().sum(dim=-1)
        return squashed, log_prob, entropy, value


def build_drone_rl_observation(
    x: float,
    y: float,
    floor: int,
    role: str,
    frontier_xy: Tuple[float, float],
    peer_positions: List[Tuple[float, float]],
    smoke_density: float,
    hotspot_xy: Tuple[float, float],
    relay_xy: Tuple[float, float],
    width: float = 800.0,
    height: float = 600.0,
) -> List[float]:
    def _uvec(x1: float, y1: float, x2: float, y2: float) -> Tuple[float, float, float]:
        dx, dy = x2 - x1, y2 - y1
        d = math.hypot(dx, dy)
        return (dx / d, dy / d, d) if d > 1e-6 else (0.0, 0.0, 0.0)

    fdx, fdy, _ = _uvec(x, y, frontier_xy[0], frontier_xy[1])
    if peer_positions:
        np_pt = min(peer_positions, key=lambda p: math.hypot(p[0] - x, p[1] - y))
        pdx, pdy, pdist = _uvec(x, y, np_pt[0], np_pt[1])
        pdist_norm = min(1.0, pdist / 300.0)
    else:
        pdx, pdy, pdist_norm = 0.0, 0.0, 1.0

    hdx, hdy, _ = _uvec(x, y, hotspot_xy[0], hotspot_xy[1])
    rdx, rdy, _ = _uvec(x, y, relay_xy[0], relay_xy[1])
    role_oh = [1.0 if role == r else 0.0 for r in RL_ROLES]

    return [
        x / width,
        y / height,
        floor / 5.0,
        fdx,
        fdy,
        pdx,
        pdy,
        pdist_norm,
        max(0.0, min(1.0, float(smoke_density))),
        hdx,
        hdy,
        rdx,
        rdy,
        *role_oh,
    ]


class SwarmRLController:
    """
    Runtime inference wrapper for the trained Squashed-Gaussian PPO policy.
    Explicitly tracks whether RL mode is active or whether waypoint fallback is active.
    """

    def __init__(self, checkpoint_path: Optional[Path] = None):
        self.checkpoint_path = Path(checkpoint_path) if checkpoint_path else DEFAULT_RL_CKPT
        self.model = SwarmActorCritic()
        self.checkpoint_loaded = False
        self.rl_active = False
        self.navigation_mode = "FALLBACK_WAYPOINT"
        self.load_status = "Checkpoint not loaded"
        self.metrics: Dict[str, Any] = {}
        self._load()
        self.model.eval()

    def _load(self) -> None:
        if not self.checkpoint_path.exists():
            self.checkpoint_loaded = False
            self.rl_active = False
            self.navigation_mode = "FALLBACK_WAYPOINT"
            self.load_status = f"Missing checkpoint at {self.checkpoint_path.name}; using FALLBACK_WAYPOINT"
            return

        try:
            ckpt = torch.load(self.checkpoint_path, map_location="cpu", weights_only=True)
            if (
                ckpt.get("arch") != SwarmActorCritic.ARCH_ID
                or ckpt.get("obs_dim") != SwarmActorCritic.OBS_DIM
                or ckpt.get("action_dim") != SwarmActorCritic.ACTION_DIM
            ):
                self.checkpoint_loaded = False
                self.rl_active = False
                self.navigation_mode = "FALLBACK_WAYPOINT"
                self.load_status = "Incompatible checkpoint metadata; using FALLBACK_WAYPOINT"
                return

            self.model.load_state_dict(ckpt["model_state_dict"])
            self.checkpoint_loaded = True
            self.rl_active = True
            self.navigation_mode = "RL"
            self.load_status = f"Loaded compatible {SwarmActorCritic.ARCH_ID} checkpoint"
        except Exception as exc:
            self.checkpoint_loaded = False
            self.rl_active = False
            self.navigation_mode = "FALLBACK_WAYPOINT"
            self.load_status = f"Checkpoint load error ({exc}); using FALLBACK_WAYPOINT"

        if DEFAULT_RL_METRICS.exists():
            try:
                self.metrics = json.loads(DEFAULT_RL_METRICS.read_text(encoding="utf-8"))
            except Exception:
                self.metrics = {}

    def get_status(self) -> Dict[str, Any]:
        return {
            "rl_active": self.rl_active,
            "navigation_mode": self.navigation_mode,
            "load_status": self.load_status,
            "checkpoint_path": str(self.checkpoint_path),
        }

    def predict_steering(self, obs_vec: List[float]) -> Tuple[float, float]:
        """Returns deterministic squashed steering mean (vx, vy) in (-1, 1)^2."""
        x = torch.tensor([obs_vec], dtype=torch.float32)
        with torch.no_grad():
            mean, _ = self.model(x)
            squashed = torch.tanh(mean)
        return float(squashed[0, 0].item()), float(squashed[0, 1].item())
