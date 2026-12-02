import math
import os
import sys
import unittest

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.edge_ai.dataset_generator import extract_telemetry_features
from app.edge_ai.torch_health_model import PyTorchHealthEvaluator
from app.edge_ai.fault_diagnoser import EdgeFaultDiagnoser
from app.edge_ai.capability_estimator import CapabilityEstimator
from app.adaptation.role_selector import SafetyConstrainedRoleSelector
from app.coordination.auction_engine import DistributedAuctionCoordinator
from app.telemetry.generator import TelemetryGenerator
from app.experiments.v3_research_suite import _paired_bootstrap_ci, _holm_bonferroni


class TestV3GeneralizationAdaptationAndLatency(unittest.TestCase):
    """V3 regression tests for compound faults, env coexistence, safety, auction policies, and latency."""

    def test_missing_telemetry_and_nan_safety(self):
        tel = {
            "battery": {"remaining_pct": float("nan"), "voltage_v": None},
            "motor": {"vibration_g": float("inf"), "temperature_c": 45.0},
            "rgb_camera": {"fps": None, "clarity_index": 0.9},
            "thermal_camera": {"netd_mk": 50.0, "drift_offset": 0.0},
            "lidar": {"point_rate_hz": 95000.0, "range_noise_cm": 1.2},
            "localization": {"hdop": 0.9, "position_drift_m": 0.2},
            "communication": {"rssi_dbm": -55.0, "packet_loss_rate": 0.02},
            "compute": {"cpu_load_pct": 35.0},
            "environment": {"smoke_density": 0.1},
        }
        vec = extract_telemetry_features(tel)
        self.assertEqual(len(vec), 18)
        self.assertTrue(all(math.isfinite(x) for x in vec))

        cap = CapabilityEstimator("V3-NAN").estimate(tel, {"diagnostic_confidence": 0.9})
        self.assertGreater(len(cap["missing_telemetry_fields"]), 0)
        self.assertLessEqual(cap["capability_vector"]["c_Energy"], 0.20)
        self.assertLessEqual(cap["capability_vector"]["c_Mobility"], 0.20)

    def test_compound_fault_and_env_coexistence(self):
        tgen = TelemetryGenerator("V3-TEST-COMP")
        diag = EdgeFaultDiagnoser("V3-TEST-COMP")
        tgen.inject_fault("rgb_camera", "hardware_failure", severity=0.92)
        tgen.inject_fault("motor", "vibration_seizure", severity=0.88)
        for _ in range(30):
            tel = tgen.step(local_smoke_density=0.82, flight_speed=14.0)
            res = diag.torch_evaluator.evaluate(tel, mc_samples=1)
        self.assertIn("env_multilabel", res)
        self.assertIn("predictive_entropy", res)
        self.assertGreaterEqual(res["fault_probabilities"]["rgb_camera"], 0.5)
        self.assertGreaterEqual(res["fault_probabilities"]["motor"], 0.5)

    def test_safety_constraints_and_isolated_autonomy(self):
        sel = SafetyConstrainedRoleSelector("V3-SAFE", allow_isolated_autonomy=True)
        healthy_cap = {
            "c_RGB": 0.95, "c_Thermal": 0.95, "c_LiDAR": 0.95, "c_Communication": 0.20,
            "c_Mobility": 0.95, "c_Localization": 0.95, "c_Energy": 0.85, "c_Compute": 0.95,
        }
        role, _, _ = sel.select_best_role("Search and exploration", healthy_cap, 85.0, diagnostic_confidence=0.92)
        self.assertEqual(sel.autonomy_mode, "ISOLATED_AUTONOMY")
        self.assertNotEqual(role, "Return to Home / Land")

        role_low_conf, _, _ = sel.select_best_role("Search and exploration", healthy_cap, 85.0, diagnostic_confidence=0.45)
        self.assertEqual(sel.autonomy_mode, "EMERGENCY_RECOVERY")
        self.assertEqual(role_low_conf, "Return to Home / Land")

    def test_auction_three_policies_and_atomic_ownership(self):
        for pol in ("confidence_aware", "capability_dominant", "risk_energy_aware"):
            auc = DistributedAuctionCoordinator(policy=pol)
            task = {"taskId": "T-V3", "taskType": "SEARCH", "location": {"x": 100.0, "y": 100.0}}
            auc.start_auction(task, "UAV-1", "fault", 5.0, initiator_confidence=0.90, reachable_peers=["UAV-2", "UAV-3"])
            cap = {"c_RGB": 0.9, "c_Thermal": 0.9, "c_Mobility": 0.9, "c_Localization": 0.9, "c_Energy": 0.9}
            b2 = auc.submit_bid("T-V3", "UAV-2", cap, (110.0, 110.0), (100.0, 100.0), 85.0, "HEALTHY", 0.92, sim_time=5.5)
            b3 = auc.submit_bid("T-V3", "UAV-3", cap, (200.0, 200.0), (100.0, 100.0), 40.0, "HEALTHY", 0.80, sim_time=5.5)
            self.assertIsNotNone(b2)
            self.assertIsNotNone(b3)
            res = auc.resolve_auction("T-V3", 6.0)
            self.assertEqual(res["status"], "RESOLVED")
            self.assertEqual(auc.task_owners["T-V3"], "UAV-2")

    def test_bounded_bootstrap_and_holm_correction(self):
        ci = _paired_bootstrap_ci([99.0, 100.0, 98.5, 100.0], bounded_0_100=True)
        self.assertGreaterEqual(ci["ci_95_low"], 0.0)
        self.assertLessEqual(ci["ci_95_high"], 100.0)
        adj = _holm_bonferroni([0.001, 0.02, 0.04])
        self.assertEqual(adj, [0.003, 0.04, 0.04])

    def test_single_sample_cpu_latency_under_100ms(self):
        ev = PyTorchHealthEvaluator(cpu_threads=1)
        tgen = TelemetryGenerator("LAT-TEST")
        tel = tgen.step(local_smoke_density=0.2, flight_speed=10.0)
        for _ in range(5):
            ev.evaluate(tel, mc_samples=1)
        res = ev.evaluate(tel, mc_samples=1)
        self.assertLess(res["model_inference_ms"], 100.0)


if __name__ == "__main__":
    unittest.main()
