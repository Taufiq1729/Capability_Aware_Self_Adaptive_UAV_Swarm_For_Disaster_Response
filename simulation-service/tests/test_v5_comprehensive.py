import os
import sys
import unittest

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.experiments.evaluator import ResearchExperimentEvaluator
from app.hardware import (
    FlightState,
    HardwareSafetyGuard,
    HITL_ACCEPTANCE_CHECKLIST,
    PX4HITLAdapter,
    PX4SITLAdapter,
    PX4_UXRCE_DDS_COMPATIBILITY,
    TelemetryIngestionAdapter,
    enu_to_ned,
)


class TestV5SafetyEquivalentAndPX4Integration(unittest.TestCase):
    """V5 regression tests for safety-equivalent baselines, MAVLink scaling, PX4 SITL/HITL, and FSM."""

    def test_safety_equivalent_c_basic_adaptation_safe_has_zero_violations(self):
        ev = ResearchExperimentEvaluator()
        res = ev._run_single_baseline_simulation(
            baseline="C_BASIC_ADAPTATION_SAFE",
            num_drones=5,
            num_victims=8,
            fault_prob=1.0,
            comm_rel=0.90,
            duration=24,
            seed=43,
            disaster_severity="HIGH",
        )
        self.assertEqual(res["safetyViolations"], 0)
        self.assertGreaterEqual(res["taskContinuityRate"], 0.0)
        self.assertLessEqual(res["taskContinuityRate"], 100.0)

    def test_mavlink_unit_conversions_and_sentinels(self):
        ingestor = TelemetryIngestionAdapter("MAV-UNIT", max_staleness_sec=1.5, heartbeat_timeout_sec=2.0)
        raw = {
            "SYSTEM_TIME": {"time_unix_usec": 1_700_000_000_000_000},
            "HEARTBEAT": {"timestamp_sec": 1_700_000_000.0, "sysid": 1, "compid": 1},
            "BATTERY_STATUS": [
                {"battery_remaining": 80, "voltage_mv": 24500, "temperature_cdegc": 3150},
                {"battery_remaining": -1, "voltage_mv": 65535, "temperature_cdegc": 32767},
            ],
            "RAW_IMU": {"zacc_mg": 1200, "esc_temp_c": 44.0, "motor_health": 0.96},
            "GPS_RAW_INT": {"eph_cm": 65535, "fix_type": 1},
            "DISTANCE_SENSOR": {"current_distance_cm": 350},
            "OPTICAL_FLOW": {"quality": 255},
            "RADIO_STATUS": {"rssi": 255},
        }
        tel = ingestor.from_mavlink_bundle(raw, now_sec=1_700_000_000.5)
        # Multi-battery conservative minimum: -1 sentinel -> 0.0 (never nominal 100.0)
        self.assertEqual(tel["battery"]["remaining_pct"], 0.0)
        self.assertEqual(tel["battery"]["voltage_v"], 19.0)
        self.assertAlmostEqual(tel["motor"]["vibration_g"], 1.2, places=3)
        self.assertEqual(tel["localization"]["hdop"], 6.0)
        self.assertEqual(tel["sensor_provenance"]["gnss"], "raw_gnss_sensor")
        self.assertFalse(tel["heartbeat_lost"])

    def test_safety_fsm_rc_override_heartbeat_loss_and_command_ack(self):
        guard = HardwareSafetyGuard(max_cmd_rate_hz=10.0)
        tel_ok = {"battery": {"remaining_pct": 85.0}, "motor": {"health": 0.95}, "telemetry_stale": False, "heartbeat_lost": False, "rc_override": False}
        res_ok = guard.validate_and_clamp({"target_x": 100.0, "target_y": 100.0, "target_z": 7.0}, tel_ok, "Search and exploration", now_sec=1.0)
        self.assertTrue(res_ok["accepted"])
        self.assertEqual(guard.state, FlightState.MISSION_EXECUTION)

        # RC override yields control immediately
        tel_rc = {**tel_ok, "rc_override": True}
        res_rc = guard.validate_and_clamp({"target_x": 100.0, "target_y": 100.0}, tel_rc, "Search and exploration", now_sec=1.5)
        self.assertFalse(res_rc["accepted"])
        self.assertEqual(res_rc["reason"], "MANUAL_RC_OVERRIDE")
        self.assertEqual(guard.state, FlightState.DEGRADED_OPERATION)

        # Heartbeat loss triggers EMERGENCY + RTL
        tel_hb = {**tel_ok, "heartbeat_lost": True}
        res_hb = guard.validate_and_clamp({"target_x": 100.0, "target_y": 100.0}, tel_hb, "Search and exploration", now_sec=2.0)
        self.assertTrue(res_hb["accepted"])
        self.assertEqual(res_hb["reason"], "HEARTBEAT_LOST_EMERGENCY")
        self.assertEqual(guard.state, FlightState.EMERGENCY)

        # Failed COMMAND_ACK is recorded explicitly
        self.assertFalse(guard.record_command_ack(4))  # MAV_RESULT_FAILED

    def test_px4_sitl_smoke_and_hitl_guardrails(self):
        sitl = PX4SITLAdapter(system_id=1, dds_interface="127.0.0.1")
        info = sitl.connect_sitl()
        self.assertEqual(info["dds_interface"], "127.0.0.1")
        self.assertIn("/fmu/in/trajectory_setpoint", PX4_UXRCE_DDS_COMPATIBILITY["topics"].values())
        ned = enu_to_ned(10.0, 20.0, 7.0)
        self.assertEqual(ned, {"x_ned": 20.0, "y_ned": 10.0, "z_ned": -7.0})

        self.assertTrue(sitl.send_navigation_command({"target_x": 10.0, "target_y": 20.0, "target_z": 7.0, "speed_mps": 5.0}))
        self.assertTrue(sitl.handle_command_ack({"command": 192, "result": 0}))
        self.assertTrue(sitl.message_log[-1]["acknowledged"])

        with self.assertRaises(ValueError):
            PX4HITLAdapter("mock://fake")
        hitl = PX4HITLAdapter("/dev/ttyACM0:921600")
        self.assertEqual(len(HITL_ACCEPTANCE_CHECKLIST), 10)
        with self.assertRaises(RuntimeError):
            hitl.trigger_emergency_rtl("TEST")


if __name__ == "__main__":
    unittest.main()
