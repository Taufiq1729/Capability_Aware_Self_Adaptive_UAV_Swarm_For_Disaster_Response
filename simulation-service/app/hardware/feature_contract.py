"""
Strict 18-Feature PX4 Telemetry Contract & Availability/Validity Masks (V6.3).
Never silently substitutes nominal defaults for missing/unavailable features,
and never interprets missingness alone as proof of a hardware fault.
"""
import json
import math
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

CONTRACT_PATH = Path(__file__).resolve().parent / "px4_feature_contract_v63.json"


class FeatureCondition(str, Enum):
    AVAILABLE_HEALTHY = "AVAILABLE_HEALTHY"
    AVAILABLE_FAULTY = "AVAILABLE_FAULTY"
    TEMPORARILY_UNAVAILABLE = "TEMPORARILY_UNAVAILABLE"
    PERMANENTLY_UNSUPPORTED = "PERMANENTLY_UNSUPPORTED"
    INVALID_OUT_OF_RANGE = "INVALID_OUT_OF_RANGE"


class DiagnosticState(str, Enum):
    HEALTHY = "HEALTHY"
    CONFIRMED_FAULT = "CONFIRMED_FAULT"
    SUSPECTED_FAULT = "SUSPECTED_FAULT"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    UNOBSERVABLE = "UNOBSERVABLE"


COMPONENT_FEATURE_INDICES: Dict[str, List[int]] = {
    "battery": [0, 1, 2, 3],
    "motor": [4, 5],
    "rgb_camera": [6, 7],
    "thermal_camera": [8, 9],
    "lidar": [10, 11],
    "gps": [12, 13],
    "comm_radio": [14, 15],
}


def load_feature_contract() -> Dict[str, Any]:
    return json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))


def _is_plausible(val: Any, spec: Dict[str, Any]) -> bool:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(f):
        return False
    lo, hi = spec["plausible_range"]
    return lo <= f <= hi


def evaluate_raw_features_against_contract(
    raw_values: List[Optional[float]],
    supported_flags: List[bool],
    faulty_flags: Optional[List[bool]] = None,
    timestamps: Optional[List[Optional[float]]] = None,
    now_sec: Optional[float] = None,
    contract: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Validates 18 raw feature values against px4_feature_contract_v63.json.
    Returns explicit availability_mask, validity_mask, per-feature conditions,
    and per-component observability.
    """
    c = contract or load_feature_contract()
    specs = c["features"]
    if len(raw_values) != 18 or len(supported_flags) != 18:
        raise ValueError("Feature contract requires exactly 18 features and 18 support flags.")

    faulty = faulty_flags or [False] * 18
    ts_list = timestamps or [now_sec] * 18
    avail_mask: List[int] = []
    valid_mask: List[int] = []
    conditions: List[str] = []
    sanitized: List[Optional[float]] = []

    for i, spec in enumerate(specs):
        val = raw_values[i]
        is_supported = bool(supported_flags[i])
        if not is_supported:
            avail_mask.append(0)
            valid_mask.append(0)
            conditions.append(FeatureCondition.PERMANENTLY_UNSUPPORTED.value)
            sanitized.append(None)
            continue

        if val is None:
            avail_mask.append(0)
            valid_mask.append(0)
            conditions.append(FeatureCondition.TEMPORARILY_UNAVAILABLE.value)
            sanitized.append(None)
            continue

        if not _is_plausible(val, spec):
            avail_mask.append(0)
            valid_mask.append(0)
            conditions.append(FeatureCondition.INVALID_OUT_OF_RANGE.value)
            sanitized.append(None)
            continue

        stale = False
        if now_sec is not None and ts_list[i] is not None:
            if (now_sec - float(ts_list[i])) > float(spec["max_staleness_sec"]):
                stale = True

        if stale:
            avail_mask.append(0)
            valid_mask.append(1)
            conditions.append(FeatureCondition.TEMPORARILY_UNAVAILABLE.value)
            sanitized.append(None)
            continue

        avail_mask.append(1)
        valid_mask.append(1)
        sanitized.append(float(val))
        conditions.append(
            FeatureCondition.AVAILABLE_FAULTY.value if faulty[i] else FeatureCondition.AVAILABLE_HEALTHY.value
        )

    comp_obs: Dict[str, str] = {}
    for comp, idxs in COMPONENT_FEATURE_INDICES.items():
        if any(avail_mask[idx] == 1 for idx in idxs):
            comp_obs[comp] = "OBSERVABLE"
        elif any(conditions[idx] == FeatureCondition.TEMPORARILY_UNAVAILABLE.value for idx in idxs):
            comp_obs[comp] = DiagnosticState.INSUFFICIENT_EVIDENCE.value
        else:
            comp_obs[comp] = DiagnosticState.UNOBSERVABLE.value

    return {
        "values": sanitized,
        "availability_mask": avail_mask,
        "validity_mask": valid_mask,
        "conditions": conditions,
        "component_observability": comp_obs,
        "available_count": int(sum(avail_mask)),
        "unavailable_count": int(18 - sum(avail_mask)),
        "invalid_features": [
            specs[i]["name"] for i, cond in enumerate(conditions) if cond == FeatureCondition.INVALID_OUT_OF_RANGE.value
        ],
        "unsupported_features": [
            specs[i]["name"] for i, cond in enumerate(conditions) if cond == FeatureCondition.PERMANENTLY_UNSUPPORTED.value
        ],
        "temporarily_unavailable_features": [
            specs[i]["name"] for i, cond in enumerate(conditions) if cond == FeatureCondition.TEMPORARILY_UNAVAILABLE.value
        ],
    }
