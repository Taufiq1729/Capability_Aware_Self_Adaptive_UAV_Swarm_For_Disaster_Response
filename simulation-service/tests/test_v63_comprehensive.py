import json
import math
import time
import unittest
from pathlib import Path

from app.hardware.feature_contract import (
    DiagnosticState,
    FeatureCondition,
    evaluate_raw_features_against_contract,
    load_feature_contract,
)
from app.hardware.ros2_px4_bridge import PX4MultiVehicleCoordinator, PX4ROS2VehicleBridge


def _bundle(sysid: int = 1, ts: float = None, arm: int = 2, nav: int = 4) -> dict:
    return {
        "timestamp_sec": time.time() if ts is None else ts,
        "vehicle_status": {"system_id": sysid, "arming_state": arm, "nav_state": nav, "nav_state_label": f"NAV_{nav}", "rc_override": False},
        "vehicle_odometry": {"position": [0.0, 0.0, -5.0], "velocity": [0.0, 0.0, 0.0]},
        "battery_status": {"remaining": 0.90, "voltage_v": 23.2, "temperature": 28.0},
        "sensor_combined": {"accelerometer_m_s2": [0.0, 0.0, -9.80665]},
        "vehicle_gps_position": {"hdop": 0.8, "fix_type": 3},
    }


class TestV63Comprehensive(unittest.TestCase):
    def test_01_feature_contract_schema_18d(self):
        c = load_feature_contract()
        self.assertEqual(c["schema_dim"], 18)
        self.assertEqual(len(c["features"]), 18)
        self.assertTrue(c["sync_policy"]["never_substitute_nominal"])

    def test_02_missing_and_unsupported_not_nominal(self):
        raw = [85.0, 22.5, 29.0, 0.3, 0.7] + [None] * 7 + [0.9, 0.2, None, None, 30.0, None]
        sup = [True] * 5 + [False] * 7 + [True, True, False, False, True, False]
        res = evaluate_raw_features_against_contract(raw, sup)
        self.assertEqual(res["conditions"][5], FeatureCondition.PERMANENTLY_UNSUPPORTED.value)
        self.assertEqual(res["availability_mask"][5], 0)
        self.assertIsNone(res["values"][5])
        self.assertEqual(res["component_observability"]["rgb_camera"], DiagnosticState.UNOBSERVABLE.value)

    def test_03_invalid_measurement_rejected(self):
        raw = [85.0, -99.0, float("nan"), 0.3, 0.7] + [None] * 7 + [0.9, 0.2, None, None, 30.0, None]
        sup = [True] * 5 + [False] * 7 + [True, True, False, False, True, False]
        res = evaluate_raw_features_against_contract(raw, sup)
        self.assertEqual(res["conditions"][1], FeatureCondition.INVALID_OUT_OF_RANGE.value)
        self.assertEqual(res["conditions"][2], FeatureCondition.INVALID_OUT_OF_RANGE.value)
        self.assertIn("battery_voltage_v", res["invalid_features"])
        self.assertEqual(res["validity_mask"][1], 0)

    def test_04_missingness_does_not_trigger_confirmed_faults(self):
        bridge = PX4ROS2VehicleBridge("UAV-1", system_id=1, sitl_test_profile=True)
        tel = bridge.ingest_px4_bundle(_bundle(1), strict_missing=True)
        diag = bridge.fault_diagnoser.assess_fault(tel, bridge.anomaly_detector.process(tel), mc_samples=1)
        # Unobservable payload components must never be reported as CONFIRMED_FAULT solely from missingness
        for comp in ("rgb_camera", "thermal_camera", "lidar", "comm_radio"):
            self.assertEqual(diag["component_states"].get(comp), DiagnosticState.UNOBSERVABLE.value)
            self.assertNotIn(comp, [f["component"] for f in diag["all_faults"]])

    def test_05_per_uav_missing_telemetry_isolation(self):
        coord = PX4MultiVehicleCoordinator(num_vehicles=3, sitl_test_profile=True)
        now = time.time()
        bundles = {"UAV-1": _bundle(1, now), "UAV-2": _bundle(2, now), "UAV-3": _bundle(3, now)}
        bundles["UAV-2"]["battery_status"] = {}
        bundles["UAV-2"]["vehicle_gps_position"] = {}
        targets = {f"UAV-{i}": {"target_x": 0.0, "target_y": 0.0, "target_z": 7.0} for i in (1, 2, 3)}
        res = coord.step_fleet(bundles, targets, now_sec=now)
        self.assertEqual(res["vehicles"]["UAV-1"]["connection_status"], "CONNECTED")
        self.assertEqual(res["vehicles"]["UAV-3"]["connection_status"], "CONNECTED")
        self.assertGreater(res["vehicles"]["UAV-1"]["capabilities"]["c_Localization"], 0.5)

    def test_06_episode_split_zero_leakage_if_dataset_present(self):
        m_path = Path(__file__).resolve().parents[1] / "data" / "v63_px4_dataset" / "v63_dataset_manifest.json"
        if m_path.exists():
            m = json.loads(m_path.read_text(encoding="utf-8"))
            tr = set(m["episode_splits"]["train"])
            va = set(m["episode_splits"]["val"])
            te = set(m["episode_splits"]["test"])
            self.assertTrue(tr.isdisjoint(va))
            self.assertTrue(tr.isdisjoint(te))
            self.assertTrue(va.isdisjoint(te))


if __name__ == "__main__":
    unittest.main()
