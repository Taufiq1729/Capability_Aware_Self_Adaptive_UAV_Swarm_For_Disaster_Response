import os
import sys
import unittest

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.hardware import (
    FEATURE_PROVENANCE_MATRIX,
    FlightState,
    HardwareSafetyGuard,
    PX4MultiVehicleCoordinator,
    PX4ROS2VehicleBridge,
)


def _px4_msg(sysid: int = 1, ts: float = 100.0):
    return {
        "timestamp_sec": ts,
        "vehicle_status": {"system_id": sysid, "arming_state": 2, "nav_state_label": "NAVIGATION_STATE_AUTO_LOITER", "rc_override": False},
        "vehicle_odometry": {"position": [10.0, 5.0, -5.0], "velocity": [0.0, 0.0, 0.0]},
        "battery_status": {"remaining": 0.90, "voltage_v": 24.5, "temperature": 29.0},
        "sensor_combined": {"accelerometer_m_s2": [0.0, 0.0, -9.81]},
        "vehicle_gps_position": {"hdop": 0.9, "fix_type": 3},
        "environment": {"smoke_density": 0.0},
    }


class TestV61LocalizationProvenanceAndIsolation(unittest.TestCase):
    """V6.1 regression tests for localization-loss relay, provenance, and multi-UAV isolation."""

    def test_feature_provenance_matrix_covers_all_18_channels(self):
        self.assertEqual(len(FEATURE_PROVENANCE_MATRIX), 18)
        self.assertEqual([f["idx"] for f in FEATURE_PROVENANCE_MATRIX], list(range(18)))
        classes = {f["classification"] for f in FEATURE_PROVENANCE_MATRIX}
        self.assertIn("A_DIRECT_PX4", classes)
        self.assertIn("E_UNAVAILABLE", classes)

    def test_localization_loss_enforces_stationary_relay_no_relocation(self):
        guard = HardwareSafetyGuard(max_cmd_rate_hz=10.0)
        tel = {"battery": {"remaining_pct": 85.0}, "motor": {"health": 0.95}, "telemetry_stale": False, "heartbeat_lost": False, "rc_override": False}
        res = guard.validate_and_clamp(
            {"target_x": 120.0, "target_y": 240.0, "c_Localization": 0.0, "relay_mode": "STATIONARY_RELAY"},
            tel,
            "Communication relay",
            now_sec=10.0,
        )
        self.assertTrue(res["accepted"])
        self.assertEqual(res["reason"], "STATIONARY_RELAY_LOCALIZATION_LOSS")
        self.assertEqual(res["command"]["mode"], "HOLD_STATIONARY")
        self.assertEqual(res["command"]["speed_mps"], 0.0)

    def test_rtl_accepted_ack_without_state_transition_distinguished(self):
        b = PX4ROS2VehicleBridge("UAV-1", system_id=1, sitl_test_profile=True)
        accepted = b.sitl_adapter.handle_command_ack({"command": 20, "result": 0})
        self.assertTrue(accepted)
        # PX4 nav_state has NOT transitioned to RTL until vehicle_status reports it
        self.assertEqual(b.px4_nav_state, "UNKNOWN")
        self.assertNotEqual(b.px4_nav_state, "NAVIGATION_STATE_AUTO_RTL")

    def test_disarmed_and_cross_uav_isolation(self):
        coord = PX4MultiVehicleCoordinator(num_vehicles=3, sitl_test_profile=True)
        coord.bridges["UAV-1"].inject_sitl_fault("motor", 0.90)
        msgs = {f"UAV-{i}": _px4_msg(sysid=i, ts=200.0) for i in (1, 2, 3)}
        # Stale telemetry on UAV-2 only
        msgs["UAV-2"]["timestamp_sec"] = 180.0
        targets = {f"UAV-{i}": {"target_x": 20.0, "target_y": 20.0, "target_z": 7.0} for i in (1, 2, 3)}
        res = coord.step_fleet(msgs, targets, now_sec=200.1)
        self.assertEqual(res["vehicles"]["UAV-1"]["role"], "Return to Home / Land")
        self.assertEqual(res["vehicles"]["UAV-2"]["connection_status"], "EMERGENCY")
        self.assertEqual(res["vehicles"]["UAV-3"]["connection_status"], "CONNECTED")


if __name__ == "__main__":
    unittest.main()
