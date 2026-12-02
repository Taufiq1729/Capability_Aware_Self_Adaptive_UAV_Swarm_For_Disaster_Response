import math
from typing import Dict, Any, List


def _safe_float(val: Any, default_missing: float = 0.0, lo: float = -1e9, hi: float = 1e9) -> tuple:
    """
    Safely parses numeric telemetry. Returns (value, is_valid).
    Missing, None, NaN, or Inf values are NEVER treated as healthy.
    """
    if val is None or isinstance(val, bool):
        return default_missing, False
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default_missing, False
    if math.isnan(f) or math.isinf(f):
        return default_missing, False
    return max(lo, min(hi, f)), True


class CapabilityEstimator:
    """
    Stage 4: Conservative Uncertainty-Aware Remaining Capability Estimation.
    Outputs normalized 8D vector [c_RGB, c_Thermal, c_LiDAR, c_Communication,
    c_Mobility, c_Localization, c_Energy, c_Compute] in [0.0, 1.0].

    Key guarantees:
    - Missing/NaN/Inf telemetry is NEVER treated as healthy (degrades to 0.0).
    - Conservative lower confidence bound: c_safe = min(c_physical, c_learned_conservative)
      so uncertain neural predictions never inflate a physically degraded capability.
    - Diagnostic confidence remains strictly separate from operational capability.
    """

    def __init__(self, drone_id: str):
        self.drone_id = drone_id

    def estimate(self, telemetry: Dict[str, Any], fault_assessment: Dict[str, Any]) -> Dict[str, Any]:
        tel = telemetry if isinstance(telemetry, dict) else {}
        fault = fault_assessment if isinstance(fault_assessment, dict) else {}
        torch_res = fault.get("torch_assessment", {}) if isinstance(fault.get("torch_assessment"), dict) else {}
        tcn_health = torch_res.get("component_health", {}) if isinstance(torch_res.get("component_health"), dict) else {}
        use_tcn = bool(torch_res.get("model_trained", False) and tcn_health)

        raw_conf, conf_valid = _safe_float(fault.get("diagnostic_confidence"), default_missing=0.0, lo=0.0, hi=1.0)
        uncertainty_std, _ = _safe_float(torch_res.get("uncertainty_std"), default_missing=0.25, lo=0.0, hi=1.0)
        missing_fields: List[str] = []

        def _conservative_fuse(phys_val: float, comp_key: str, valid: bool) -> float:
            if not valid:
                return 0.0
            if not use_tcn or comp_key not in tcn_health:
                return phys_val
            learned_val, l_ok = _safe_float(tcn_health.get(comp_key), default_missing=phys_val, lo=0.0, hi=1.0)
            if not l_ok:
                return phys_val
            learned_conservative = max(0.0, learned_val - 0.5 * uncertainty_std)
            return max(0.0, min(1.0, min(phys_val, learned_conservative) if raw_conf < 0.70 else min(phys_val, max(learned_conservative, 0.85 * phys_val))))

        # 1. c_RGB
        rgb = tel.get("rgb_camera") or {}
        hw_rgb, ok1 = _safe_float(rgb.get("hardware_health"), 0.0, 0.0, 1.0)
        fps, ok2 = _safe_float(rgb.get("fps"), 0.0, 0.0, 120.0)
        clarity, ok3 = _safe_float(rgb.get("clarity_index"), 0.0, 0.0, 1.0)
        if not (ok1 and ok2 and ok3):
            missing_fields.append("rgb_camera")
        phys_rgb = max(0.0, min(1.0, hw_rgb * (fps / 30.0) * min(1.0, clarity + 0.2))) if (ok1 and ok2 and ok3) else 0.0
        c_RGB = 0.0 if (fps <= 0.0 or hw_rgb <= 0.0) else _conservative_fuse(phys_rgb, "rgb_camera", ok1 and ok2 and ok3)

        # 2. c_Thermal
        thm = tel.get("thermal_camera") or {}
        hw_thm, ok1 = _safe_float(thm.get("hardware_health"), 0.0, 0.0, 1.0)
        netd, ok2 = _safe_float(thm.get("netd_mk"), 250.0, 0.0, 500.0)
        if not (ok1 and ok2):
            missing_fields.append("thermal_camera")
        phys_thm = max(0.0, min(1.0, hw_thm - max(0.0, (netd - 40.0) / 160.0))) if (ok1 and ok2) else 0.0
        c_Thermal = _conservative_fuse(phys_thm, "thermal_camera", ok1 and ok2)

        # 3. c_LiDAR
        lid = tel.get("lidar") or {}
        hw_lid, ok1 = _safe_float(lid.get("hardware_health"), 0.0, 0.0, 1.0)
        r_noise, ok2 = _safe_float(lid.get("range_noise_cm"), 50.0, 0.0, 100.0)
        if not (ok1 and ok2):
            missing_fields.append("lidar")
        phys_lid = max(0.0, min(1.0, hw_lid - max(0.0, (r_noise - 2.0) / 25.0))) if (ok1 and ok2) else 0.0
        c_LiDAR = _conservative_fuse(phys_lid, "lidar", ok1 and ok2)

        # 4. c_Communication
        comm = tel.get("communication") or {}
        hw_comm, ok1 = _safe_float(comm.get("radio_health"), 0.0, 0.0, 1.0)
        per, ok2 = _safe_float(comm.get("packet_loss_rate"), 1.0, 0.0, 1.0)
        if not (ok1 and ok2):
            missing_fields.append("communication")
        phys_comm = max(0.0, min(1.0, hw_comm * (1.0 - per))) if (ok1 and ok2) else 0.0
        c_Comm = _conservative_fuse(phys_comm, "comm_radio", ok1 and ok2)

        # 5. c_Mobility
        mot = tel.get("motor") or {}
        hw_mot, ok1 = _safe_float(mot.get("health"), 0.0, 0.0, 1.0)
        vib, ok2 = _safe_float(mot.get("vibration_g"), 10.0, 0.0, 20.0)
        mtemp, ok3 = _safe_float(mot.get("temperature_c"), 100.0, 0.0, 150.0)
        if not (ok1 and ok2 and ok3):
            missing_fields.append("motor")
        phys_mob = max(0.0, min(1.0, hw_mot - (max(0.0, (vib - 1.2) / 6.0) * 0.6 + max(0.0, (mtemp - 50.0) / 40.0) * 0.4))) if (ok1 and ok2 and ok3) else 0.0
        c_Mobility = _conservative_fuse(phys_mob, "motor", ok1 and ok2 and ok3)

        # 6. c_Localization
        loc = tel.get("localization") or {}
        loc_acc, ok1 = _safe_float(loc.get("accuracy"), 0.0, 0.0, 1.0)
        hdop, ok2 = _safe_float(loc.get("hdop"), 10.0, 0.0, 20.0)
        if not (ok1 and ok2):
            missing_fields.append("localization")
        phys_loc = max(0.0, min(1.0, loc_acc - max(0.0, (hdop - 1.0) / 4.0))) if (ok1 and ok2) else 0.0
        c_Loc = _conservative_fuse(phys_loc, "gps", ok1 and ok2)

        # 7. c_Energy
        bat = tel.get("battery") or {}
        pct_bat, ok_bat = _safe_float(bat.get("remaining_pct"), 0.0, 0.0, 100.0)
        if not ok_bat:
            missing_fields.append("battery")
        c_Energy = max(0.0, min(1.0, pct_bat / 100.0)) if ok_bat else 0.0

        # 8. c_Compute
        cmp = tel.get("compute") or {}
        cpu_load, ok1 = _safe_float(cmp.get("cpu_load_pct"), 100.0, 0.0, 100.0)
        latency, ok2 = _safe_float(cmp.get("latency_ms"), 100.0, 0.0, 1000.0)
        if not (ok1 and ok2):
            missing_fields.append("compute")
        if ok1 and ok2:
            compute_margin = min(1.0, max(0.0, (100.0 - cpu_load) / 70.0))
            c_Compute = max(0.0, min(1.0, compute_margin * (1.0 if latency < 40 else 40.0 / latency)))
        else:
            c_Compute = 0.0

        capability_vector = {
            "c_RGB": round(c_RGB, 3),
            "c_Thermal": round(c_Thermal, 3),
            "c_LiDAR": round(c_LiDAR, 3),
            "c_Communication": round(c_Comm, 3),
            "c_Mobility": round(c_Mobility, 3),
            "c_Localization": round(c_Loc, 3),
            "c_Energy": round(c_Energy, 3),
            "c_Compute": round(c_Compute, 3),
        }

        diag_conf = raw_conf if conf_valid else 0.0
        cap_conf_val = round(max(0.0, min(0.99, diag_conf - 0.5 * uncertainty_std - 0.1 * len(missing_fields))), 3)
        capability_confidence = {k: cap_conf_val for k in capability_vector.keys()}

        critical_caps = min(c_Mobility, c_Energy)
        sensing_caps = min(c_RGB, c_Thermal, c_LiDAR, c_Loc)
        if critical_caps < 0.25 or pct_bat < 18.0:
            op_status = "CRITICAL"
        elif sensing_caps < 0.55 or critical_caps < 0.60 or c_Comm < 0.55 or len(missing_fields) > 0:
            op_status = "DEGRADED"
        else:
            op_status = "HEALTHY"

        return {
            "drone_id": self.drone_id,
            "capability_vector": capability_vector,
            "capability_confidence": capability_confidence,
            "operational_status": op_status,
            "diagnostic_confidence": round(diag_conf, 3),
            "missing_telemetry_fields": missing_fields,
        }
