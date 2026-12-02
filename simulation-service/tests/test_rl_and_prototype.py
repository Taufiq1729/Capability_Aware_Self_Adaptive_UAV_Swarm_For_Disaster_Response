import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.coordination.rl_swarm_controller import SwarmActorCritic, SwarmRLController
from app.environment.pettingzoo_env import DisasterSwarmParallelEnv
from app.agents.swarm_manager import SwarmManager


class TestRLAndPrototypeStabilization(unittest.TestCase):
    """Tests for SquashedPPO math, PettingZoo consistency, checkpoint modes, and 5-drone E2E scenario."""

    def test_ppo_squashed_action_logprob_ratio_and_gradients(self):
        torch.manual_seed(7)
        model = SwarmActorCritic(obs_dim=18, hidden_dim=64, action_dim=2)
        obs = torch.randn(16, 18)

        with torch.no_grad():
            actions, old_logp, _, values = model.get_action_and_value(obs)

        # Actions must stay strictly inside (-1, 1) and log_probs finite
        self.assertTrue(torch.all(actions > -1.0) and torch.all(actions < 1.0))
        self.assertTrue(torch.isfinite(old_logp).all())
        self.assertTrue(torch.isfinite(values).all())

        # Unchanged policy evaluated on stored actions must yield ratio == 1.0
        _, new_logp, entropy, new_val = model.get_action_and_value(obs, actions)
        ratio = torch.exp(new_logp - old_logp)
        for r in ratio.tolist():
            self.assertAlmostEqual(r, 1.0, places=4)

        # Backward pass must produce finite gradients and non-NaN loss
        loss = -new_logp.mean() + 0.5 * new_val.pow(2).mean() - 0.01 * entropy.mean()
        self.assertTrue(torch.isfinite(loss).item())
        model.zero_grad()
        loss.backward()
        for param in model.parameters():
            if param.grad is not None:
                self.assertTrue(torch.isfinite(param.grad).all())

    def test_pettingzoo_simultaneous_update_and_local_observation_isolation(self):
        env = DisasterSwarmParallelEnv(num_drones=3, num_floors=1)
        env.reset(seed=42, options={"roles": ["Search and exploration", "Search and exploration", "Communication relay"]})

        # Isolate UAV-2 far outside comm_range (240px) from UAV-0 and UAV-1
        env.drone_state["UAV-0"]["x"], env.drone_state["UAV-0"]["y"] = 100.0, 100.0
        env.drone_state["UAV-1"]["x"], env.drone_state["UAV-1"]["y"] = 150.0, 100.0
        env.drone_state["UAV-2"]["x"], env.drone_state["UAV-2"]["y"] = 680.0, 500.0
        env._sync_mesh()

        obs_isolated = env._build_obs("UAV-2")
        # Disconnected agent must NOT see UAV-0 or UAV-1 (pdx=0, pdy=0, pdist_norm=1.0, rdx=0, rdy=0)
        self.assertAlmostEqual(float(obs_isolated[5]), 0.0, places=5)
        self.assertAlmostEqual(float(obs_isolated[6]), 0.0, places=5)
        self.assertAlmostEqual(float(obs_isolated[7]), 1.0, places=5)
        self.assertAlmostEqual(float(obs_isolated[11]), 0.0, places=5)
        self.assertAlmostEqual(float(obs_isolated[12]), 0.0, places=5)

        # Step simultaneously
        actions = {a: np.array([0.5, 0.2, 0.0, 1.0], dtype=np.float32) for a in env.agents}
        next_obs, rewards, _, _, _ = env.step(actions)
        self.assertEqual(len(next_obs), 3)
        self.assertEqual(len(rewards), 3)

    def test_rl_checkpoint_modes_explicit_fallback(self):
        # Missing checkpoint must explicitly enter FALLBACK_WAYPOINT
        missing = SwarmRLController(checkpoint_path=Path("non_existent_rl_ckpt.pt"))
        self.assertFalse(missing.rl_active)
        self.assertEqual(missing.navigation_mode, "FALLBACK_WAYPOINT")

        # Incompatible checkpoint must explicitly enter FALLBACK_WAYPOINT
        with tempfile.NamedTemporaryFile(suffix=".pt", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            torch.save({"arch": "LegacyOld", "obs_dim": 14, "action_dim": 2}, tmp_path)
            incompat = SwarmRLController(checkpoint_path=tmp_path)
            self.assertFalse(incompat.rl_active)
            self.assertEqual(incompat.navigation_mode, "FALLBACK_WAYPOINT")
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_five_drone_rgb_camera_fault_end_to_end_scenario(self):
        """
        Task 6 Core Acceptance Scenario:
        5 drones -> inject RGB camera fault on Drone 2 (UAV-Beta) ->
        verify telemetry, anomaly detection, diagnosis, capability reduction,
        preserved Thermal/Comm, role switch, P2P handover, and continued mission.
        """
        sm = SwarmManager(num_drones=5, seed=42, complexity="MEDIUM")
        self.assertEqual(len(sm.drones), 5)
        sm.step(dt=1.0)

        # Inject RGB camera degradation on Drone 2 (UAV-Beta)
        sm.inject_fault("UAV-Beta", "rgb_camera", "hardware_failure", severity=1.0)

        for _ in range(4):
            snap = sm.step(dt=1.0)

        beta = sm.drones["UAV-Beta"]
        # 1-3: Telemetry degraded -> Anomaly flagged -> RGB fault diagnosed
        self.assertLess(beta.latest_telemetry["rgb_camera"]["fps"], 15.0)
        self.assertTrue(beta.latest_anomaly["is_anomalous"])
        self.assertEqual(beta.latest_diagnosis["primary_fault"]["category"], "OPTICAL_HARDWARE_FAILURE")

        # 4-5: c_RGB reduced while Thermal and Communication remain healthy
        self.assertLess(beta.latest_capabilities["c_RGB"], 0.35)
        self.assertGreater(beta.latest_capabilities["c_Thermal"], 0.70)
        self.assertGreater(beta.latest_capabilities["c_Communication"], 0.70)

        # 6-7: Role selector evaluates feasible roles and switches UAV-Beta
        self.assertNotIn("Search and exploration", beta.feasible_roles)
        self.assertNotEqual(beta.current_role, "Search and exploration")

        # 8-10: Neighboring peer accepts unfinished task TSK-102 and updates ownership
        tsk_102 = next(t for t in sm.tasks if t["taskId"] == "TSK-102")
        self.assertEqual(tsk_102["acquiredFrom"], "UAV-Beta")
        self.assertIsNotNone(tsk_102["assignedDrone"])
        self.assertNotEqual(tsk_102["assignedDrone"], "UAV-Beta")
        self.assertTrue(len(tsk_102.get("handoverHistory", [])) >= 1)

        # 11: Swarm continues mission
        self.assertGreater(snap["coverage_percent"], 0.0)


if __name__ == "__main__":
    unittest.main()
