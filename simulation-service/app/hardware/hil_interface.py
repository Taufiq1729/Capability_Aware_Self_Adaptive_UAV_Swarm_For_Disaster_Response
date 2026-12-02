import math
import time
from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional, Tuple

from app.edge_ai.anomaly_detector import EdgeAnomalyDetector
from app.edge_ai.fault_diagnoser import EdgeFaultDiagnoser
from app.edge_ai.capability_estimator import CapabilityEstimator
from app.adaptation.role_selector import SafetyConstrainedRoleSelector


class TelemetryIngestionAdapter:
    """
    Translates companion-computer / PX4 / MAVLink / ROS 2 topic payloads into
    SAFE-SWARM's canonical multimodal telemetry dictionary with explicit staleness
    and NaN/Inf validation.
    """

    def __init__(self, drone_id: str, max_staleness_sec: float = 1.5):
        self.drone_id = drone_id
        self.max_staleness_sec = max_staleness_sec
        self.last_ingest_ts: Optional[float] = None

    @staticmethod
    def _num(val: Any, default: float) -> float:
        try:
            f = float(val)
            return f if math.isfinite(f) else default
        except (TypeError, ValueError):
            return default

    def from_mavlink_bundle(self, raw: Dict[str, Any], now_sec: Optional[float] = None) -> Dict[str, Any]:
        ts = now_sec if now_sec is not None else time.time()
        msg_ts = self._num(raw.get("timestamp_sec", ts), ts)
        stale = (ts - msg_ts) > self.max_staleness_sec
        self.last_ingest_ts = ts

        bat = raw.get("BATTERY_STATUS", {})
        imu = raw.get("RAW_IMU", {})
        gps = raw.get("GPS_RAW_INT", {})
        rad = raw.get("RADIO_STATUS", {})
        lid = raw.get("DISTANCE_SENSOR", {})
        cam = raw.get("OPTICAL_FLOW", {})
        thm = raw.get("THERMAL_SENSOR", {})
        cmp = raw.get("COMPANION_HEALTH", {})
        env = raw.get("ENVIRONMENT", {})

        return {
            "drone_id": self.drone_id,
            "timestamp_sec": msg_ts,
            "telemetry_stale": stale,
            "battery": {
                "remaining_pct": max(0.0, min(100.0, self._num(bat.get("battery_remaining", 100.0), 0.0))),
                "voltage_v": self._num(bat.get("voltage_v", 24.8), 19.0),
                "temperature_c": self._num(bat.get("temperature_c", 28.0), 45.0),
                "drain_rate_pct": self._num(bat.get("drain_rate_pct", 0.35), 1.5),
            },
            "motor": {
                "vibration_g": self._num(imu.get("vibration_g", 0.8), 3.0),
                "temperature_c": self._num(imu.get("esc_temp_c", 42.0), 75.0),
                "health": max(0.0, min(1.0, self._num(imu.get("motor_health", 1.0), 0.2))),
            },
            "rgb_camera": {
                "fps": max(0.0, self._num(cam.get("fps", 30.0), 0.0)),
                "clarity_index": max(0.0, min(1.0, self._num(cam.get("clarity_index", 1.0), 0.0))),
                "hardware_health": max(0.0, min(1.0, self._num(cam.get("hardware_health", 1.0), 0.2))),
            },
            "thermal_camera": {
                "netd_mk": self._num(thm.get("netd_mk", 48.0), 150.0),
                "drift_offset": self._num(thm.get("drift_offset", 0.0), 3.0),
                "hardware_health": max(0.0, min(1.0, self._num(thm.get("hardware_health", 1.0), 0.2))),
            },
            "lidar": {
                "point_rate_hz": max(0.0, self._num(lid.get("point_rate_hz", 98000.0), 0.0)),
                "range_noise_cm": self._num(lid.get("range_noise_cm", 1.2), 20.0),
                "hardware_health": max(0.0, min(1.0, self._num(lid.get("hardware_health", 1.0), 0.2))),
            },
            "localization": {
                "hdop": self._num(gps.get("eph", 0.9), 6.0),
                "position_drift_m": self._num(gps.get("position_drift_m", 0.2), 5.0),
                "accuracy": max(0.0, min(1.0, self._num(gps.get("accuracy", 1.0), 0.2))),
            },
            "communication": {
                "rssi_dbm": self._num(rad.get("rssi_dbm", -55.0), -95.0),
                "packet_loss_rate": max(0.0, min(1.0, self._num(rad.get("packet_loss_rate", 0.02), 0.8))),
                "radio_health": max(0.0, min(1.0, self._num(rad.get("radio_health", 1.0), 0.2))),
            },
            "compute": {
                "cpu_load_pct": max(0.0, min(100.0, self._num(cmp.get("cpu_load_pct", 35.0), 95.0))),
            },
            "environment": {
                "smoke_density": max(0.0, min(1.0, self._num(env.get("smoke_density", 0.0), 0.0))),
            },
        }


class HardwareSafetyGuard:
    """
    Enforces rate-limiting, geofencing, velocity/altitude clamps, and mandatory
    emergency RTL overrides before any command reaches a flight controller.
    """

    def __init__(
        self,
        max_cmd_rate_hz: float = 10.0,
        max_speed_mps: float = 15.0,
        min_alt_m: float = 1.5,
        max_alt_m: float = 45.0,
        geofence_xy: Tuple[float, float, float, float] = (0.0, 800.0, 0.0, 600.0),
    ):
        self.min_cmd_interval_sec = 1.0 / max(1.0, max_cmd_rate_hz)
        self.max_speed_mps = max_speed_mps
        self.min_alt_m = min_alt_m
        self.max_alt_m = max_alt_m
        self.geofence_xy = geofence_xy
        self._last_cmd_ts: Optional[float] = None

    def validate_and_clamp(
        self,
        cmd: Dict[str, Any],
        telemetry: Dict[str, Any],
        role: str,
        now_sec: Optional[float] = None,
    ) -> Dict[str, Any]:
        ts = now_sec if now_sec is not None else time.time()
        if self._last_cmd_ts is not None and (ts - self._last_cmd_ts) < self.min_cmd_interval_sec:
            return {"accepted": False, "reason": "RATE_LIMIT_EXCEEDED", "command": None}

        bat = float(telemetry.get("battery", {}).get("remaining_pct", 100.0))
        mot_h = float(telemetry.get("motor", {}).get("health", 1.0))
        stale = bool(telemetry.get("telemetry_stale", False))

        if role == "Return to Home / Land" or bat < 18.0 or mot_h < 0.22 or stale:
            self._last_cmd_ts = ts
            return {
                "accepted": True,
                "reason": "EMERGENCY_RTL_OVERRIDE" if (bat < 18.0 or mot_h < 0.22 or stale) else "ROLE_RTL",
                "command": {"mode": "RTL", "vx": 0.0, "vy": 0.0, "vz": -0.8, "speed_mps": 0.0},
            }

        x_min, x_max, y_min, y_max = self.geofence_xy
        tx = max(x_min, min(x_max, float(cmd.get("target_x", 0.0))))
        ty = max(y_min, min(y_max, float(cmd.get("target_y", 0.0))))
        tz = max(self.min_alt_m, min(self.max_alt_m, float(cmd.get("target_z", 7.0))))
        spd = max(0.0, min(self.max_speed_mps, float(cmd.get("speed_mps", 5.0))))

        self._last_cmd_ts = ts
        return {
            "accepted": True,
            "reason": "VALIDATED",
            "command": {"mode": "OFFBOARD_SETPOINT", "target_x": tx, "target_y": ty, "target_z": tz, "speed_mps": spd},
        }


class FlightControllerInterface(ABC):
    """Abstract flight-controller bridge for PX4/MAVLink/ROS 2 or mock hardware."""

    @abstractmethod
    def send_navigation_command(self, validated_cmd: Dict[str, Any]) -> bool:
        pass

    @abstractmethod
    def trigger_emergency_rtl(self, reason: str) -> bool:
        pass


class MAVLinkPX4SpecAdapter(FlightControllerInterface):
    """
    Non-flight-tested PX4/ROS 2 interface specification stub.
    Maps validated commands to PX4 OffboardControlMode / TrajectorySetpoint / MAV_CMD_NAV_RETURN_TO_LAUNCH.
    """

    ROS2_TOPICS = {
        "offboard_mode": "/fmu/in/offboard_control_mode",
        "trajectory_setpoint": "/fmu/in/trajectory_setpoint",
        "vehicle_command": "/fmu/in/vehicle_command",
    }

    def __init__(self, system_id: int = 1):
        self.system_id = system_id
        self.command_log: List[Dict[str, Any]] = []

    def send_navigation_command(self, validated_cmd: Dict[str, Any]) -> bool:
        self.command_log.append({"mavlink_sysid": self.system_id, "topic": self.ROS2_TOPICS["trajectory_setpoint"], "payload": validated_cmd})
        return True

    def trigger_emergency_rtl(self, reason: str) -> bool:
        self.command_log.append({"mavlink_sysid": self.system_id, "topic": self.ROS2_TOPICS["vehicle_command"], "mav_cmd": "MAV_CMD_NAV_RETURN_TO_LAUNCH", "reason": reason})
        return True


class MockHardwareAdapter(FlightControllerInterface):
    """Deterministic in-memory mock flight controller for HIL integration tests."""

    def __init__(self):
        self.sent_commands: List[Dict[str, Any]] = []
        self.rtl_events: List[str] = []

    def send_navigation_command(self, validated_cmd: Dict[str, Any]) -> bool:
        self.sent_commands.append(validated_cmd)
        return True

    def trigger_emergency_rtl(self, reason: str) -> bool:
        self.rtl_events.append(reason)
        return True


class OnboardCompanionRunner:
    """
    End-to-end companion-computer loop wiring:
      TelemetryIngestion -> AnomalyDetector -> FaultDiagnoser -> CapabilityEstimator
      -> SafetyConstrainedRoleSelector -> HardwareSafetyGuard -> FlightControllerInterface
    """

    def __init__(self, drone_id: str, fc: FlightControllerInterface, max_cmd_rate_hz: float = 10.0):
        self.drone_id = drone_id
        self.fc = fc
        self.ingestor = TelemetryIngestionAdapter(drone_id)
        self.anomaly_det = EdgeAnomalyDetector(drone_id)
        self.diagnoser = EdgeFaultDiagnoser(drone_id)
        self.cap_est = CapabilityEstimator(drone_id)
        self.role_sel = SafetyConstrainedRoleSelector(drone_id)
        self.guard = HardwareSafetyGuard(max_cmd_rate_hz=max_cmd_rate_hz)
        self.current_role = "Search and exploration"

    def step(self, raw_mavlink: Dict[str, Any], nav_target: Dict[str, Any], now_sec: Optional[float] = None) -> Dict[str, Any]:
        tel = self.ingestor.from_mavlink_bundle(raw_mavlink, now_sec=now_sec)
        anom = self.anomaly_det.process(tel)
        diag = self.diagnoser.assess_fault(tel, anom)
        cap_res = self.cap_est.estimate(tel, diag)
        cap = cap_res["capability_vector"]
        new_role, feasible, reason = self.role_sel.select_best_role(
            self.current_role,
            cap,
            tel["battery"]["remaining_pct"],
            diagnostic_confidence=diag.get("diagnostic_confidence", 0.5),
            scan_outcome=diag,
        )
        self.current_role = new_role

        checked = self.guard.validate_and_clamp(nav_target, tel, new_role, now_sec=now_sec)
        if checked["accepted"]:
            if checked["command"]["mode"] == "RTL":
                self.fc.trigger_emergency_rtl(checked["reason"])
            else:
                self.fc.send_navigation_command(checked["command"])

        return {
            "role": new_role,
            "autonomy_mode": self.role_sel.autonomy_mode,
            "diagnostic_confidence": diag.get("diagnostic_confidence"),
            "guard_result": checked,
        }
