import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.experiments.evaluator import ResearchExperimentEvaluator
from app.agents.swarm_manager import SwarmManager
from app.adaptation.role_selector import SafetyConstrainedRoleSelector
from app.coordination.rl_swarm_controller import SwarmRLController, build_drone_rl_observation


class TestEvaluatorLiveMetricsAndRL(unittest.TestCase):
    """Unit tests for evaluator.py, live-run metrics logging, RolePolicyNet, and MAPPO RL."""

    def test_evaluator_independent_baselines_stats_and_reproducibility(self):
        ev = ResearchExperimentEvaluator()
        r1 = ev.run_comparative_experiment(
            num_drones=4,
            num_victims=6,
            fault_prob=0.5,
            comm_reliability=0.9,
            sim_duration_sec=12,
            seed=42,
            num_seeds=2,
            disaster_severity="MEDIUM",
        )
        r2 = ev.run_comparative_experiment(
            num_drones=4,
            num_victims=6,
            fault_prob=0.5,
            comm_reliability=0.9,
            sim_duration_sec=12,
            seed=42,
            num_seeds=2,
            disaster_severity="MEDIUM",
        )

        for key in ["A_FIXED_ROLES", "B_ANOMALY_ONLY", "C_BASIC_ADAPTATION", "D_PROPOSED_CONFIDENCE_AWARE"]:
            self.assertIn(key, r1)
            self.assertIn("stats", r1[key])
            self.assertIn("missionCompletionRate", r1[key]["stats"])
            self.assertIn("ci_95_low", r1[key]["stats"]["missionCompletionRate"])
            self.assertIn("ci_95_high", r1[key]["stats"]["missionCompletionRate"])
            # Deterministic reproducibility for same seed
            self.assertEqual(r1[key]["victimDetectionRate"], r2[key]["victimDetectionRate"])
            self.assertEqual(r1[key]["areaCoveragePct"], r2[key]["areaCoveragePct"])

        self.assertIn("statistical_tests", r1)
        self.assertIn("D_vs_A_FIXED_ROLES", r1["statistical_tests"])
        self.assertIn("p_value", r1["statistical_tests"]["D_vs_A_FIXED_ROLES"]["missionCompletionRate"])

    def test_baseline_b_triggers_safe_abort_on_anomaly(self):
        ev = ResearchExperimentEvaluator()
        single = ev._run_single_baseline_simulation(
            baseline="B_ANOMALY_ONLY",
            num_drones=4,
            num_victims=6,
            fault_prob=1.0,
            comm_rel=0.9,
            duration=12,
            seed=42,
        )
        # B detects anomalies and aborts without task recovery auctions
        self.assertEqual(single["taskReassignmentRate"], 0.0)
        self.assertGreaterEqual(single["detectionRecall"], 0.0)

    def test_swarm_manager_live_run_metrics_tracking(self):
        sm = SwarmManager(num_drones=4, seed=42, complexity="MEDIUM")
        for _ in range(5):
            snap = sm.step(dt=1.0)
        self.assertIn("live_metrics", snap)
        lm = sm.get_live_run_metrics()
        self.assertEqual(lm["numDrones"], 4)
        self.assertEqual(lm["step"], 5)
        self.assertGreater(lm["commOverheadMsgs"], 0)
        self.assertGreater(lm["energyConsumptionJoules"], 0.0)
        self.assertGreaterEqual(lm["areaCoveragePct"], 0.0)

    def test_role_policy_net_and_mappo_rl_checkpoints(self):
        selector = SafetyConstrainedRoleSelector("UAV-AI")
        self.assertTrue(selector.policy_ai.checkpoint_loaded)

        ctrl = SwarmRLController()
        self.assertTrue(ctrl.checkpoint_loaded)

        obs_search = build_drone_rl_observation(
            200.0, 200.0, 1, "Search and exploration", (600.0, 200.0), [(240.0, 200.0)], 0.1, (200.0, 500.0), (400.0, 400.0)
        )
        obs_victim = build_drone_rl_observation(
            200.0, 200.0, 1, "Victim detection", (600.0, 200.0), [(240.0, 200.0)], 0.6, (200.0, 500.0), (400.0, 400.0)
        )
        v_search = ctrl.predict_steering(obs_search)
        v_victim = ctrl.predict_steering(obs_victim)
        self.assertNotEqual(v_search, v_victim)


if __name__ == "__main__":
    unittest.main()
