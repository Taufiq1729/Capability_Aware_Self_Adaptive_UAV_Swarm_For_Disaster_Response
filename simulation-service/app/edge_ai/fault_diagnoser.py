import time
from typing import Dict, Any, List, Optional

from app.edge_ai.torch_health_model import PyTorchHealthEvaluator

FAULT_CATEGORY_MAP = {
    "rgb_camera": "OPTICAL_HARDWARE_FAILURE",
    "thermal_camera": "THERMAL_SENSOR_DRIFT",
    "lidar": "LIDAR_OPTICAL_DEGRADATION",
    "motor": "MECHANICAL_PROPULSION_FAULT",
    "battery": "ENERGY_DEPLETION_OR_CELL_FAULT",
    "gps": "GNSS_MULTIPATH_DRIFT",
    "comm_radio": "RADIO_LINK_DEGRADATION",
}


class EdgeFaultDiagnoser:
    """
    Stage 3: Trained Multi-Task TCN Fault Diagnosis.
    Uses the trained SwarmHealthTCN checkpoint (no rule-based fault classification)
    to predict multi-label component faults, severity, component health,
    smoke-vs-hardware disambiguation, and temperature-calibrated diagnostic confidence.
    """

    def __init__(self, drone_id: str):
        self.drone_id = drone_id
        self.torch_evaluator = PyTorchHealthEvaluator()

    def assess_fault(self, telemetry: Dict[str, Any], anomaly_result: Dict[str, Any], mc_samples: Optional[int] = None) -> Dict[str, Any]:
        start_time = time.perf_counter()

        # Event-triggered MC Dropout: MC=1 for normal/fast screening, MC=5 when anomaly/borderline
        if mc_samples is None:
            mc_samples = 5 if anomaly_result.get("is_anomalous", False) else 1
        tcn_res = self.torch_evaluator.evaluate(telemetry, mc_samples=mc_samples)
        if mc_samples == 1 and tcn_res.get("diagnostic_confidence", 1.0) < 0.78:
            tcn_res = self.torch_evaluator.evaluate(telemetry, mc_samples=5)

        fault_probs = tcn_res["fault_probabilities"]
        comp_health = tcn_res["component_health"]
        overall_severity = tcn_res["severity_class"]
        env_class = tcn_res["env_class"]
        diag_conf = float(tcn_res["diagnostic_confidence"])
        model_trained = bool(tcn_res.get("model_trained", False))

        diagnosed_faults: List[Dict[str, Any]] = []
        fc = telemetry.get("feature_contract", {})
        comp_obs = fc.get("component_observability", {})
        component_states: Dict[str, str] = {}

        if model_trained:
            # Build diagnosed faults strictly from trained TCN predictions + observability
            sorted_comps = sorted(fault_probs.items(), key=lambda kv: kv[1], reverse=True)
            for comp, prob in sorted_comps:
                obs_state = comp_obs.get(comp, "OBSERVABLE")
                if obs_state in ("UNOBSERVABLE", "INSUFFICIENT_EVIDENCE"):
                    component_states[comp] = obs_state
                    continue
                if prob >= 0.50:
                    c_state = "CONFIRMED_FAULT" if diag_conf >= 0.55 else "SUSPECTED_FAULT"
                    component_states[comp] = c_state
                    h_val = comp_health.get(comp, 0.5)
                    sev_label = "CRITICAL" if (overall_severity == "CRITICAL" or h_val < 0.30) else "MODERATE"
                    diagnosed_faults.append({
                        "component": comp if comp != "comm_radio" else "communication",
                        "category": FAULT_CATEGORY_MAP.get(comp, "HARDWARE_FAULT"),
                        "severity": sev_label,
                        "diagnostic_state": c_state,
                        "probability": round(float(prob), 4),
                        "confidence": round(diag_conf, 4),
                        "evidence": (
                            f"SwarmHealthTCN p(fault)={prob:.2f}, "
                            f"pred_health={h_val:.2f}, severity={sev_label}, state={c_state}"
                        ),
                    })
                elif prob >= 0.35:
                    component_states[comp] = "SUSPECTED_FAULT"
                else:
                    component_states[comp] = "HEALTHY"

            env_ml = tcn_res.get("env_multilabel", {})
            if env_ml.get("smoke_present", 0.0) >= 0.50 or (not diagnosed_faults and env_class == "ENVIRONMENTAL_SMOKE_OCCLUSION"):
                smoke_prob = env_ml.get("smoke_present", tcn_res["env_probabilities"].get("ENVIRONMENTAL_SMOKE_OCCLUSION", diag_conf))
                diagnosed_faults.append({
                    "component": "environment_smoke",
                    "category": "ENVIRONMENTAL_SMOKE_OCCLUSION",
                    "severity": "LOW",
                    "probability": round(float(smoke_prob), 4),
                    "confidence": round(diag_conf, 4),
                    "evidence": (
                        f"SwarmHealthTCN smoke_present={smoke_prob:.2f}, optical_hw={env_ml.get('optical_hw_fault', 0.0):.2f}; "
                        f"RGB hardware health={comp_health.get('rgb_camera', 1.0):.2f}"
                    ),
                })

        if diagnosed_faults:
            primary_fault = diagnosed_faults[0]
        elif not model_trained:
            primary_fault = {
                "component": "unknown",
                "category": "UNTRAINED_MODEL_FALLBACK",
                "severity": "MODERATE",
                "probability": 0.0,
                "confidence": round(diag_conf, 4),
                "evidence": tcn_res.get("load_error") or "TCN checkpoint unavailable; safety fallback active",
            }
        else:
            primary_fault = {
                "component": "none",
                "category": "NOMINAL_HEALTH",
                "severity": "NONE",
                "probability": 0.0,
                "confidence": round(diag_conf, 4),
                "evidence": f"SwarmHealthTCN nominal (severity={overall_severity}, env={env_class})",
            }

        pipeline_latency_ms = round((time.perf_counter() - start_time) * 1000.0, 3)

        if any(v == "CONFIRMED_FAULT" for v in component_states.values()):
            overall_diag_state = "CONFIRMED_FAULT"
        elif any(v == "SUSPECTED_FAULT" for v in component_states.values()):
            overall_diag_state = "SUSPECTED_FAULT"
        elif (fc and fc.get("available_count", 18) < 6) or (diag_conf < 0.50 and not diagnosed_faults):
            overall_diag_state = "INSUFFICIENT_EVIDENCE"
        else:
            overall_diag_state = "HEALTHY"

        return {
            "drone_id": self.drone_id,
            "primary_fault": primary_fault,
            "all_faults": diagnosed_faults,
            "overall_severity": overall_severity if diagnosed_faults else ("NONE" if model_trained else "MODERATE"),
            "diagnostic_state": overall_diag_state,
            "component_states": component_states,
            "insufficient_evidence": overall_diag_state == "INSUFFICIENT_EVIDENCE",
            "env_disambiguation": env_class,
            "diagnostic_confidence": round(diag_conf, 4),
            "confidence_source": tcn_res.get("confidence_source", "calibrated_temperature_tcn"),
            "model_trained": model_trained,
            "model_type": tcn_res.get("model_type", "SwarmHealthTCN-v1"),
            "model_inference_ms": tcn_res.get("model_inference_ms", pipeline_latency_ms),
            "inference_time_ms": pipeline_latency_ms,
            "torch_assessment": tcn_res,
            "assessed_at": time.time(),
        }
