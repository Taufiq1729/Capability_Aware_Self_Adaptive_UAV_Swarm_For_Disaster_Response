import time
import unittest

from app.edge_ai.dataset_generator import FEATURE_NAMES
from app.hardware.ros2_px4_bridge import (
    FEATURE_PROVENANCE_MATRIX,
    PX4MultiVehicleCoordinator,
    PX4ROS2VehicleBridge,
)


def _sample_px4_bundle(sysid: int = 1, ts: float = None, arming_state: int = 1, nav_state: int = 4, z_ned: float = 0.0) -> dict:
    return {
        "timestamp_sec": time.time() if ts is None else ts,
        "vehicle_status": {
            "system_id": sysid,
            "arming_state": arming_state,
            "nav_state": nav_state,
            "nav_state_label": f"NAV_{nav_state}",
            "rc_override": False,
        },
        "vehicle_odometry": {"position": [0.0, 0.0, z_ned], "velocity": [0.0, 0.0, 0.0]},
        "battery_status": {"remaining": 0.92, "voltage_v": 23.4, "temperature": 28.0},
        "sensor_combined": {"accelerometer_m_s2": [0.0, 0.0, -9.80665]},
        "vehicle_gps_position": {"hdop": 0.8, "fix_type": 3},
    }


class TestV62Comprehensive(unittest.TestCase):
    def test_01_armed_takeoff_rtl_land_disarm_states(self):
        bridge = PX4ROS2VehicleBridge("UAV-1", system_id=1, sitl_test_profile=True)
        # Disarmed initial
        t0 = bridge.ingest_px4_bundle(_sample_px4_bundle(1, arming_state=1, nav_state=4, z_ned=0.0))
        self.assertFalse(bridge.armed)
        self.assertEqual(t0["drone_id"], "UAV-1")
        # Armed takeoff
        bridge.ingest_px4_bundle(_sample_px4_bundle(1, arming_state=2, nav_state=17, z_ned=-5.5))
        self.assertTrue(bridge.armed)
        self.assertAlmostEqual(bridge.position_enu["z_enu"], 5.5, places=2)
        # RTL while armed
        bridge.ingest_px4_bundle(_sample_px4_bundle(1, arming_state=2, nav_state=5, z_ned=-4.0))
        self.assertTrue(bridge.armed)
        self.assertEqual(bridge.px4_nav_state, "NAV_5")
        # Landed and disarmed
        bridge.ingest_px4_bundle(_sample_px4_bundle(1, arming_state=1, nav_state=4, z_ned=0.0))
        self.assertFalse(bridge.armed)

    def test_02_disarmed_rtl_never_marks_airborne_armed(self):
        bridge = PX4ROS2VehicleBridge("UAV-1", system_id=1, sitl_test_profile=True)
        bridge.ingest_px4_bundle(_sample_px4_bundle(1, arming_state=1, nav_state=5, z_ned=0.0))
        self.assertFalse(bridge.armed)
        self.assertEqual(bridge.position_enu["z_enu"], 0.0)

    def test_03_ground_truth_alignment_and_tcn_direction(self):
        bridge = PX4ROS2VehicleBridge("UAV-1", system_id=1, sitl_test_profile=True)
        b = _sample_px4_bundle(1, arming_state=2, nav_state=4, z_ned=-5.0)
        for _ in range(16):
            tel_nom = bridge.ingest_px4_bundle(b)
            diag_nom = bridge.fault_diagnoser.assess_fault(tel_nom, bridge.anomaly_detector.process(tel_nom), mc_samples=1)
        self.assertIn(diag_nom["overall_severity"], ("NONE", "NOMINAL", "MODERATE", "CRITICAL"))

        bridge.inject_sitl_fault("motor", 0.90)
        for _ in range(16):
            tel_flt = bridge.ingest_px4_bundle(b)
            diag_flt = bridge.fault_diagnoser.assess_fault(tel_flt, bridge.anomaly_detector.process(tel_flt), mc_samples=1)
        p_mot_nom = diag_nom["torch_assessment"]["fault_probabilities"]["motor"]
        p_mot_flt = diag_flt["torch_assessment"]["fault_probabilities"]["motor"]
        self.assertGreater(p_mot_flt, p_mot_nom)

    def test_04_single_uav_heartbeat_isolation_and_recovery(self):
        coord = PX4MultiVehicleCoordinator(num_vehicles=3, sitl_test_profile=True)
        now = time.time()
        bundles = {
            "UAV-1": _sample_px4_bundle(1, ts=now),
            "UAV-2": _sample_px4_bundle(2, ts=now - 3.5),
            "UAV-3": _sample_px4_bundle(3, ts=now),
        }
        targets = {f"UAV-{i}": {"target_x": 0.0, "target_y": 0.0, "target_z": 7.0} for i in (1, 2, 3)}
        res = coord.step_fleet(bundles, targets, now_sec=now)
        self.assertEqual(res["vehicles"]["UAV-1"]["connection_status"], "CONNECTED")
        self.assertEqual(res["vehicles"]["UAV-3"]["connection_status"], "CONNECTED")
        self.assertNotEqual(res["vehicles"]["UAV-2"]["connection_status"], "CONNECTED")

        # Reconnect UAV-2
        bundles["UAV-2"] = _sample_px4_bundle(2, ts=now + 1.0)
        res_rec = coord.step_fleet(bundles, targets, now_sec=now + 1.0)
        self.assertEqual(res_rec["vehicles"]["UAV-2"]["connection_status"], "CONNECTED")

    def test_05_wrong_target_sysid_rejected(self):
        bridge = PX4ROS2VehicleBridge("UAV-1", system_id=1, sitl_test_profile=True)
        with self.assertRaises(ValueError):
            bridge.ingest_px4_bundle(_sample_px4_bundle(sysid=2))

    def test_06_stationary_relay_prohibits_movement_and_provenance_strict_missing(self):
        self.assertEqual(len(FEATURE_PROVENANCE_MATRIX), len(FEATURE_NAMES))
        bridge = PX4ROS2VehicleBridge("UAV-2", system_id=2, sitl_test_profile=True)
        b = _sample_px4_bundle(2, arming_state=2, nav_state=4, z_ned=-6.0)
        tel_strict = bridge.ingest_px4_bundle(b, strict_missing=True)
        self.assertGreater(tel_strict["provenance_audit"]["unavailable_count"], 0)
        self.assertEqual(tel_strict["rgb_camera"]["fps"], 0.0)
        self.assertEqual(tel_strict["lidar"]["point_rate_hz"], 0.0)

        # Stationary relay under c_Localization < 0.40
        checked = bridge.safety_guard.validate_and_clamp(
            {"target_x": 20.0, "target_y": 10.0, "target_z": 7.0, "c_Localization": 0.20, "relay_mode": "STATIONARY_RELAY"},
            tel_strict,
            "Communication relay",
        )
        self.assertEqual(checked["command"]["mode"], "HOLD_STATIONARY")
        self.assertEqual(checked["command"]["speed_mps"], 0.0)


if __name__ == "__main__":
    unittest.main()
