import json
import os
import sys
import unittest
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.edge_ai.dataset_generator import DEFAULT_DATA_DIR, FEATURE_NAMES, FAULT_COMPONENTS
from app.edge_ai.torch_health_model import SwarmHealthTCN, PyTorchHealthEvaluator
from app.edge_ai.fault_diagnoser import EdgeFaultDiagnoser
from app.edge_ai.capability_estimator import CapabilityEstimator
from app.telemetry.generator import TelemetryGenerator


class TestTCNFaultDiagnosis(unittest.TestCase):
    """Comprehensive tests for dataset isolation, Multi-Task TCN, calibration, and pipeline integration."""

    def test_dataset_splits_and_zero_leakage(self):
        meta = json.loads((DEFAULT_DATA_DIR / "metadata.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(meta["total_windows"], 20000)

        tr = np.load(DEFAULT_DATA_DIR / "train.npz")
        va = np.load(DEFAULT_DATA_DIR / "val.npz")
        te = np.load(DEFAULT_DATA_DIR / "test.npz")

        tr_seeds = set(tr["episode_seeds"].tolist())
        va_seeds = set(va["episode_seeds"].tolist())
        te_seeds = set(te["episode_seeds"].tolist())

        self.assertEqual(len(tr_seeds & va_seeds), 0)
        self.assertEqual(len(tr_seeds & te_seeds), 0)
        self.assertEqual(len(va_seeds & te_seeds), 0)
        self.assertEqual(tr["X"].shape[2], len(FEATURE_NAMES))
        self.assertTrue(np.all((tr["y_health"] >= 0.0) & (tr["y_health"] <= 1.0)))

    def test_tcn_forward_pass_and_output_shapes(self):
        model = SwarmHealthTCN(num_features=len(FEATURE_NAMES), num_components=len(FAULT_COMPONENTS))
        x = torch.randn(4, 30, len(FEATURE_NAMES))
        fl, sl, hp, el = model(x)
        self.assertEqual(fl.shape, (4, 7))
        self.assertEqual(sl.shape, (4, 3))
        self.assertEqual(hp.shape, (4, 7))
        self.assertEqual(el.shape, (4, 2))
        self.assertTrue(torch.all((hp >= 0.0) & (hp <= 1.0)))

    def test_tcn_checkpoint_loading_and_missing_fallback(self):
        ev = PyTorchHealthEvaluator()
        self.assertTrue(ev.checkpoint_loaded)
        self.assertIn("fault_macro_f1", ev.test_metrics)

        missing = PyTorchHealthEvaluator(checkpoint_path=Path("non_existent_tcn_ckpt.pt"))
        self.assertFalse(missing.checkpoint_loaded)
        tgen = TelemetryGenerator("UAV-Missing")
        res = missing.evaluate(tgen.step())
        self.assertFalse(res["model_trained"])
        self.assertEqual(res["confidence_source"], "untrained_fallback")
        self.assertLess(res["diagnostic_confidence"], 0.60)

    def test_tcn_diagnoser_smoke_vs_rgb_hardware_and_capability_integration(self):
        # 1. Smoke without hardware fault
        tgen_smoke = TelemetryGenerator("UAV-Smoke")
        diag_smoke = EdgeFaultDiagnoser("UAV-Smoke")
        cap_smoke = CapabilityEstimator("UAV-Smoke")
        for _ in range(12):
            tel_s = tgen_smoke.step(local_smoke_density=0.80)
            res_s = diag_smoke.assess_fault(tel_s, {"channel_scores": {}})
        self.assertTrue(res_s["model_trained"])
        self.assertEqual(res_s["env_disambiguation"], "ENVIRONMENTAL_SMOKE_OCCLUSION")
        self.assertNotEqual(res_s["primary_fault"]["category"], "OPTICAL_HARDWARE_FAILURE")
        c_s = cap_smoke.estimate(tel_s, res_s)
        self.assertGreater(c_s["capability_vector"]["c_RGB"], 0.35)

        # 2. Physical RGB failure
        tgen_hw = TelemetryGenerator("UAV-HW")
        diag_hw = EdgeFaultDiagnoser("UAV-HW")
        cap_hw = CapabilityEstimator("UAV-HW")
        tgen_hw.inject_fault("rgb_camera", "hardware_failure", severity=0.95)
        for _ in range(12):
            tel_h = tgen_hw.step(local_smoke_density=0.05)
            res_h = diag_hw.assess_fault(tel_h, {"channel_scores": {}})
        self.assertEqual(res_h["primary_fault"]["category"], "OPTICAL_HARDWARE_FAILURE")
        c_h = cap_hw.estimate(tel_h, res_h)
        self.assertEqual(c_h["capability_vector"]["c_RGB"], 0.0)


if __name__ == "__main__":
    unittest.main()
