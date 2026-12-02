import math
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.edge_ai.capability_estimator import CapabilityEstimator
from app.edge_ai.fault_diagnoser import EdgeFaultDiagnoser
from app.telemetry.generator import TelemetryGenerator
from app.coordination.auction_engine import DistributedAuctionCoordinator, REJECTION_REASONS
from app.adaptation.role_selector import SafetyConstrainedRoleSelector
from app.experiments.manifest import generate_experiment_manifest


class TestV2StabilizationAndResilience(unittest.TestCase):
    """Phase 13 tests: conservative capability bounds, auction taxonomy, isolated autonomy, smoke+HW, manifest."""

    def test_capability_estimator_missing_nan_and_conservative_bound(self):
        est = CapabilityEstimator("UAV-CapTest")

        # 1. Missing telemetry and NaN must never be treated as healthy
        bad_tel = {
            "rgb_camera": {"hardware_health": float("nan"), "fps": 30.0, "clarity_index": 1.0},
            "battery": {"remaining_pct": None},
        }
        res_bad = est.estimate(bad_tel, {"diagnostic_confidence": None})
        self.assertEqual(res_bad["capability_vector"]["c_RGB"], 0.0)
        self.assertEqual(res_bad["capability_vector"]["c_Energy"], 0.0)
        self.assertEqual(res_bad["diagnostic_confidence"], 0.0)
        self.assertIn("rgb_camera", res_bad["missing_telemetry_fields"])
        self.assertIn("battery", res_bad["missing_telemetry_fields"])

        # 2. Uncertain neural prediction must NOT inflate physically degraded capability
        tgen = TelemetryGenerator("UAV-Cons")
        tgen.inject_fault("rgb_camera", "sensor_drift", severity=0.70)
        tel = tgen.step()
        optimistic_fault = {
            "diagnostic_confidence": 0.65,
            "torch_assessment": {
                "model_trained": True,
                "uncertainty_std": 0.15,
                "component_health": {"rgb_camera": 0.99},
            },
        }
        res_cons = est.estimate(tel, optimistic_fault)
        self.assertLessEqual(res_cons["capability_vector"]["c_RGB"], 0.35)

    def test_auction_rejection_taxonomy_atomic_ownership_and_timeout(self):
        coord = DistributedAuctionCoordinator(auction_timeout_sec=2.0, min_bid_confidence=0.50)
        task = {"taskId": "TSK-V2", "taskType": "SEARCH", "location": {"x": 200.0, "y": 200.0}}
        auc = coord.start_auction(task, "UAV-1", "RGB failure", sim_time=1.0, initiator_confidence=0.92)
        self.assertTrue(auc["auction_id"].startswith("AUC-TSK-V2-"))

        cap_ok = {"c_RGB": 0.90, "c_Thermal": 0.90, "c_Mobility": 0.90, "c_Communication": 0.90}

        # Missing confidence (None) must NOT default to 0.95 -> rejected
        self.assertIsNone(coord.submit_bid("TSK-V2", "UAV-NoConf", cap_ok, (210, 210), (200, 200), 85.0, "HEALTHY", None, sim_time=1.5))
        # Low battery -> rejected
        self.assertIsNone(coord.submit_bid("TSK-V2", "UAV-LowBat", cap_ok, (210, 210), (200, 200), 15.0, "HEALTHY", 0.90, sim_time=1.5))
        # Timeout -> rejected
        self.assertIsNone(coord.submit_bid("TSK-V2", "UAV-Late", cap_ok, (210, 210), (200, 200), 85.0, "HEALTHY", 0.90, sim_time=5.0))
        # Valid peer wins
        score = coord.submit_bid("TSK-V2", "UAV-Good", cap_ok, (210, 210), (200, 200), 85.0, "HEALTHY", 0.92, sim_time=1.5)
        self.assertIsNotNone(score)

        res = coord.resolve_auction("TSK-V2", sim_time=1.8)
        self.assertEqual(res["status"], "RESOLVED")
        self.assertEqual(coord.task_owners["TSK-V2"], "UAV-Good")

        hist = coord.get_rejection_histogram()
        for r in REJECTION_REASONS:
            self.assertIn(r, hist)
        self.assertGreaterEqual(hist["LOW_DIAGNOSTIC_CONFIDENCE"], 1)
        self.assertGreaterEqual(hist["LOW_BATTERY"], 1)
        self.assertGreaterEqual(hist["AUCTION_TIMEOUT"], 1)

    def test_isolated_autonomy_vs_emergency_recovery(self):
        # 1. Isolated autonomy enabled: comm loss alone keeps healthy sensing roles active
        sel_iso = SafetyConstrainedRoleSelector("UAV-Iso", allow_isolated_autonomy=True)
        cap_comm_lost = {
            "c_RGB": 0.90, "c_Thermal": 0.90, "c_LiDAR": 0.90,
            "c_Communication": 0.15, "c_Mobility": 0.92, "c_Localization": 0.90,
            "c_Energy": 0.85, "c_Compute": 0.90,
        }
        role, feasible, _ = sel_iso.select_best_role("Search and exploration", cap_comm_lost, 85.0, diagnostic_confidence=0.92)
        self.assertEqual(sel_iso.autonomy_mode, "ISOLATED_AUTONOMY")
        self.assertNotEqual(role, "Return to Home / Land")
        self.assertIn("Search and exploration", feasible)

        # 2. Physical motor/battery failure still forces EMERGENCY_RECOVERY
        cap_crit = dict(cap_comm_lost, c_Mobility=0.15)
        role_crit, _, _ = sel_iso.select_best_role("Search and exploration", cap_crit, 85.0, diagnostic_confidence=0.92)
        self.assertEqual(sel_iso.autonomy_mode, "EMERGENCY_RECOVERY")
        self.assertEqual(role_crit, "Return to Home / Land")

    def test_simultaneous_smoke_and_hardware_failure(self):
        tgen = TelemetryGenerator("UAV-SmokeHW")
        diag = EdgeFaultDiagnoser("UAV-SmokeHW")
        tgen.inject_fault("rgb_camera", "hardware_failure", severity=0.95)
        for _ in range(12):
            tel = tgen.step(local_smoke_density=0.75)
            res = diag.assess_fault(tel, {"channel_scores": {}})
        self.assertEqual(res["primary_fault"]["category"], "OPTICAL_HARDWARE_FAILURE")

    def test_experiment_manifest_generation(self):
        m = generate_experiment_manifest()
        self.assertEqual(m["manifest_version"], "2.0")
        self.assertNotEqual(m["checkpoints"]["swarm_health_tcn"]["sha256"], "MISSING")
        self.assertNotEqual(m["dataset"]["train_npz_sha256"], "MISSING")


if __name__ == "__main__":
    unittest.main()
