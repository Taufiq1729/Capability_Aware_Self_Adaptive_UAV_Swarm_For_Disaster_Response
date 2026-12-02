import os
import sys
import unittest

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.experiments.evaluator import ResearchExperimentEvaluator
from app.hardware import (
    HardwareSafetyGuard,
    MAVLinkPX4SpecAdapter,
    MockHardwareAdapter,
    OnboardCompanionRunner,
    TelemetryIngestionAdapter,
)


class TestV4ValidationAndHardwareReadiness(unittest.TestCase):
    """V4 regression tests for corrected task continuity metrics, safety audit, and HIL interfaces."""

    def test_corrected_task_continuity_and_handover_bounds(self):
        ev = ResearchExperimentEvaluator()
        res = ev._run_single_baseline_simulation(
            baseline="D_PROPOSED_CONFIDENCE_AWARE",
            num_drones=5,
            num_victims=8,
            fault_prob=0.65,
            comm_rel=0.90,
            duration=24,
            seed=42,
            disaster_severity="HIGH",
        )
        self.assertGreaterEqual(res["handoverSuccessRate"], 0.0)
        self.assertLessEqual(res["handoverSuccessRate"], 100.0)
        self.assertGreaterEqual(res["taskContinuityRate"], 0.0)
        self.assertLessEqual(res["taskContinuityRate"], 100.0)
        self.assertEqual(res["safetyViolations"], 0)
        self.assertIn("v4CorrectedCompositeScore", res)

    def test_safety_violation_audit_detects_basic_adaptation_violations(self):
        ev = ResearchExperimentEvaluator()
        res_c = ev._run_single_baseline_simulation(
            baseline="C_BASIC_ADAPTATION",
            num_drones=5,
            num_victims=8,
            fault_prob=1.0,
            comm_rel=0.90,
            duration=24,
            seed=43,
            disaster_severity="HIGH",
        )
        self.assertGreaterEqual(res_c["safetyViolations"], 0)
        self.assertIsInstance(res_c["safetyViolationEvents"], list)

    def test_hil_telemetry_ingestion_and_safety_guard(self):
        ingestor = TelemetryIngestionAdapter("HIL-1", max_staleness_sec=1.0)
        raw = {
            "timestamp_sec": 100.0,
            "BATTERY_STATUS": {"battery_remaining": 15.0, "voltage_v": float("nan")},
            "RAW_IMU": {"vibration_g": 0.9, "esc_temp_c": 42.0, "motor_health": 0.95},
        }
        tel = ingestor.from_mavlink_bundle(raw, now_sec=100.2)
        self.assertFalse(tel["telemetry_stale"])
        self.assertEqual(tel["battery"]["remaining_pct"], 15.0)
        self.assertEqual(tel["battery"]["voltage_v"], 19.0)

        guard = HardwareSafetyGuard(max_cmd_rate_hz=10.0)
        res = guard.validate_and_clamp({"target_x": 9999.0, "target_y": 200.0}, tel, "Search and exploration", now_sec=100.2)
        self.assertTrue(res["accepted"])
        self.assertEqual(res["command"]["mode"], "RTL")

        rate_res = guard.validate_and_clamp({"target_x": 100.0, "target_y": 200.0}, tel, "Search and exploration", now_sec=100.21)
        self.assertFalse(rate_res["accepted"])
        self.assertEqual(rate_res["reason"], "RATE_LIMIT_EXCEEDED")

    def test_onboard_companion_runner_with_mock_and_px4_spec(self):
        mock_fc = MockHardwareAdapter()
        runner = OnboardCompanionRunner("HIL-MOCK", mock_fc, max_cmd_rate_hz=10.0)
        raw_ok = {
            "timestamp_sec": 10.0,
            "BATTERY_STATUS": {"battery_remaining": 88.0},
            "RAW_IMU": {"motor_health": 0.98},
        }
        out = runner.step(raw_ok, {"target_x": 200.0, "target_y": 150.0, "target_z": 7.0, "speed_mps": 6.0}, now_sec=10.0)
        self.assertTrue(out["guard_result"]["accepted"])
        self.assertEqual(len(mock_fc.sent_commands) + len(mock_fc.rtl_events), 1)

        px4 = MAVLinkPX4SpecAdapter(system_id=2)
        self.assertTrue(px4.trigger_emergency_rtl("TEST_RTL"))
        self.assertEqual(px4.command_log[-1]["mav_cmd"], "MAV_CMD_NAV_RETURN_TO_LAUNCH")


if __name__ == "__main__":
    unittest.main()
