import os
import sys
import unittest

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.hardware import (
    PX4MultiVehicleCoordinator,
    PX4ROS2VehicleBridge,
    ned_to_enu,
    enu_to_ned,
)


def _sample_px4_msgs(sysid: int = 1, ts: float = 100.0, rem: float = 0.88, smoke: float = 0.05):
    return {
        "timestamp_sec": ts,
        "vehicle_status": {"system_id": sysid, "arming_state": 2, "nav_state_label": "OFFBOARD", "rc_override": False},
        "vehicle_odometry": {"position": [12.0 * sysid, 8.0 * sysid, -7.0], "velocity": [1.5, 0.2, 0.0]},
        "battery_status": {"remaining": rem, "voltage_v": 24.4, "temperature": 29.0},
        "sensor_combined": {"accelerometer_m_s2": [0.0, 0.0, -9.81]},
        "vehicle_gps_position": {"hdop": 0.9, "fix_type": 3},
        "environment": {"smoke_density": smoke},
    }


class TestV6PX4BridgeAndMultiVehicleIsolation(unittest.TestCase):
    """Unit and adapter-level tests for PX4 ROS 2 bridge (separate from live SITL execution)."""

    def test_coordinate_transforms_ned_enu_roundtrip(self):
        enu = ned_to_enu(15.0, 25.0, -7.5)
        self.assertEqual(enu, {"x_enu": 25.0, "y_enu": 15.0, "z_enu": 7.5})
        ned = enu_to_ned(enu["x_enu"], enu["y_enu"], enu["z_enu"])
        self.assertEqual(ned, {"x_ned": 15.0, "y_ned": 25.0, "z_ned": -7.5})

    def test_bridge_initialization_topics_and_wrong_sysid_rejected(self):
        b = PX4ROS2VehicleBridge("UAV-2", system_id=2, namespace="uav_2")
        self.assertEqual(b.connection_status, "OFFLINE")
        self.assertFalse(b.allow_arming)
        self.assertEqual(b.topic("/fmu/out/vehicle_status"), "/uav_2/fmu/out/vehicle_status")
        with self.assertRaises(ValueError):
            b.ingest_px4_bundle(_sample_px4_msgs(sysid=1, ts=100.0), now_sec=100.1)

    def test_stale_telemetry_and_fault_injection_triggers_rtl(self):
        b = PX4ROS2VehicleBridge("UAV-1", system_id=1, namespace="uav_1", sitl_test_profile=True)
        out_stale = b.step_closed_loop(_sample_px4_msgs(sysid=1, ts=90.0), {"target_x": 50.0, "target_y": 50.0}, now_sec=100.0)
        self.assertEqual(out_stale["connection_status"], "EMERGENCY")
        self.assertEqual(out_stale["guard_result"]["command"]["mode"], "RTL")

        b2 = PX4ROS2VehicleBridge("UAV-1", system_id=1, namespace="uav_1", sitl_test_profile=True)
        b2.inject_sitl_fault("motor", severity=0.90)
        for i in range(10):
            out = b2.step_closed_loop(_sample_px4_msgs(sysid=1, ts=100.0 + i * 0.2), {"target_x": 50.0, "target_y": 50.0}, now_sec=100.1 + i * 0.2)
        self.assertEqual(out["role"], "Return to Home / Land")
        self.assertEqual(out["guard_result"]["command"]["mode"], "RTL")

    def test_multi_vehicle_fault_isolation_and_mesh_update(self):
        coord = PX4MultiVehicleCoordinator(num_vehicles=3, sitl_test_profile=True)
        coord.bridges["UAV-1"].inject_sitl_fault("motor", severity=0.92)
        msgs = {f"UAV-{i}": _sample_px4_msgs(sysid=i, ts=200.0) for i in (1, 2, 3)}
        targets = {f"UAV-{i}": {"target_x": 20.0 * i, "target_y": 30.0, "target_z": 7.0} for i in (1, 2, 3)}
        res = coord.step_fleet(msgs, targets, now_sec=200.1)
        self.assertEqual(res["vehicles"]["UAV-1"]["role"], "Return to Home / Land")
        self.assertNotEqual(res["vehicles"]["UAV-2"]["role"], "Return to Home / Land")
        self.assertNotEqual(res["vehicles"]["UAV-3"]["role"], "Return to Home / Land")
        self.assertGreaterEqual(res["vehicles"]["UAV-2"]["capabilities"]["c_Mobility"], 0.90)
        self.assertGreater(len(res["simulated_mesh_edges"]), 0)


if __name__ == "__main__":
    unittest.main()
