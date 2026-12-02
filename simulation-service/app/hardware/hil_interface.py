import math
import time
from abc import ABC, abstractmethod
from enum import Enum
from typing import Dict, Any, List, Optional, Tuple

from app.edge_ai.anomaly_detector import EdgeAnomalyDetector
from app.edge_ai.fault_diagnoser import EdgeFaultDiagnoser
from app.edge_ai.capability_estimator import CapabilityEstimator
from app.adaptation.role_selector import SafetyConstrainedRoleSelector


class FlightState(str, Enum):
    DISARMED = "DISARMED"
    PREFLIGHT = "PREFLIGHT"
    ARMED = "ARMED"
    TAKEOFF = "TAKEOFF"
    MISSION_EXECUTION = "MISSION_EXECUTION"
    DEGRADED_OPERATION = "DEGRADED_OPERATION"
    RTL = "RTL"
    LANDED = "LANDED"
    EMERGENCY = "EMERGENCY"


MAV_RESULT_ACCEPTED = 0


class TelemetryIngestionAdapter:
    """
    Translates MAVLink / PX4 / ROS 2 topic payloads into SAFE-SWARM's canonical
    multimodal telemetry dictionary with strict unit conversions, invalid-sentinel
    rejection, multi-battery conservative aggregation, and staleness checks.
    Note: GPS_RAW_INT is tagged as raw_gnss_sensor and NOT conflated with EKF2 fused pose.
    """

    UINT16_MAX = 65535
    INT16_MAX = 32767

    def __init__(self, drone_id: str, max_staleness_sec: float = 1.5, heartbeat_timeout_sec: float = 2.0):
        self.drone_id = drone_id
        self.max_staleness_sec = max_staleness_sec
        self.heartbeat_timeout_sec = heartbeat_timeout_sec
        self.last_ingest_ts: Optional[float] = None
        self.last_heartbeat_ts: Optional[float] = None
        self.last_sysid: Optional[int] = None
        self.last_compid: Optional[int] = None

    @staticmethod
    def _num(val: Any, default: float) -> float:
        try:
            f = float(val)
            return f if math.isfinite(f) else default
        except (TypeError, ValueError):
            return default

    def from_mavlink_bundle(self, raw: Dict[str, Any], now_sec: Optional[float] = None) -> Dict[str, Any]:
        ts = now_sec if now_sec is not None else time.time()
        sys_time = raw.get("SYSTEM_TIME", {})
        if "time_unix_usec" in sys_time and self._num(sys_time["time_unix_usec"], 0.0) > 0:
            msg_ts = self._num(sys_time["time_unix_usec"], ts * 1e6) / 1e6
        else:
            msg_ts = self._num(raw.get("timestamp_sec", ts), ts)
        stale = (ts - msg_ts) > self.max_staleness_sec
        self.last_ingest_ts = ts

        hb = raw.get("HEARTBEAT", {})
        if hb:
            self.last_heartbeat_ts = self._num(hb.get("timestamp_sec", msg_ts), msg_ts)
            self.last_sysid = int(hb.get("sysid", 1))
            self.last_compid = int(hb.get("compid", 1))
        heartbeat_lost = (
            self.last_heartbeat_ts is not None and (ts - self.last_heartbeat_ts) > self.heartbeat_timeout_sec
        )

        # BATTERY_STATUS: handle single or multi-battery array, mV->V, -1/UINT16_MAX sentinels
        bat_raw = raw.get("BATTERY_STATUS", {})
        bat_list = bat_raw if isinstance(bat_raw, list) else [bat_raw]
        rem_vals, volt_vals, temp_vals, drain_vals = [], [], [], []
        for b in bat_list:
            rem = self._num(b.get("battery_remaining", -1), -1.0)
            # -1 sentinel means unavailable -> conservative 0.0 (never nominal 100.0)
            rem_vals.append(max(0.0, min(100.0, rem)) if rem >= 0.0 else 0.0)
            if "voltage_mv" in b:
                mv = self._num(b["voltage_mv"], float(self.UINT16_MAX))
                volt_vals.append(mv / 1000.0 if 0 < mv < self.UINT16_MAX else 19.0)
            else:
                volt_vals.append(self._num(b.get("voltage_v", 24.8), 19.0))
            if "temperature_cdegc" in b:
                tc = self._num(b["temperature_cdegc"], float(self.INT16_MAX))
                temp_vals.append(tc / 100.0 if tc < self.INT16_MAX else 45.0)
            else:
                temp_vals.append(self._num(b.get("temperature_c", 28.0), 45.0))
            drain_vals.append(self._num(b.get("drain_rate_pct", 0.35), 1.5))

        bat_rem = min(rem_vals) if rem_vals else 0.0
        bat_v = min(volt_vals) if volt_vals else 19.0
        bat_temp = max(temp_vals) if temp_vals else 45.0
        bat_drain = max(drain_vals) if drain_vals else 1.5

        # RAW_IMU: mG -> G if raw xacc/yacc/zacc provided, else vibration_g
        imu = raw.get("RAW_IMU", {})
        if "zacc_mg" in imu:
            vib_g = abs(self._num(imu["zacc_mg"], 3000.0) / 1000.0)
        else:
            vib_g = self._num(imu.get("vibration_g", 0.8), 3.0)

        # GPS_RAW_INT: eph cm -> HDOP/m; 65535 sentinel -> degraded
        gps = raw.get("GPS_RAW_INT", {})
        if "eph_cm" in gps:
            eph_cm = self._num(gps["eph_cm"], float(self.UINT16_MAX))
            hdop = (eph_cm / 100.0) if (0 < eph_cm < self.UINT16_MAX) else 6.0
        else:
            hdop = self._num(gps.get("eph", 0.9), 6.0)
        fix_type = int(gps.get("fix_type", 3))
        gps_acc = self._num(gps.get("accuracy", 1.0 if fix_type >= 3 else 0.2), 0.2)

        # DISTANCE_SENSOR: cm -> m
        lid = raw.get("DISTANCE_SENSOR", {})
        if "current_distance_cm" in lid:
            dist_cm = self._num(lid["current_distance_cm"], 0.0)
            lid_rate = 98000.0 if dist_cm > 0 else 0.0
        else:
            lid_rate = max(0.0, self._num(lid.get("point_rate_hz", 98000.0), 0.0))

        cam = raw.get("OPTICAL_FLOW", {})
        if "quality" in cam:
            q = self._num(cam["quality"], 0.0)
            clarity = max(0.0, min(1.0, q / 255.0))
        else:
            clarity = max(0.0, min(1.0, self._num(cam.get("clarity_index", 1.0), 0.0)))

        thm = raw.get("THERMAL_SENSOR", {})
        rad = raw.get("RADIO_STATUS", {})
        rssi_raw = self._num(rad.get("rssi_dbm", rad.get("rssi", -55.0)), -95.0)
        if rssi_raw == 255.0:
            rssi_raw = -95.0
        cmp = raw.get("COMPANION_HEALTH", {})
        env = raw.get("ENVIRONMENT", {})

        return {
            "drone_id": self.drone_id,
            "timestamp_sec": msg_ts,
            "telemetry_stale": stale,
            "heartbeat_lost": heartbeat_lost,
            "rc_override": bool(raw.get("rc_override", False)),
            "sensor_provenance": {"gnss": "raw_gnss_sensor", "sysid": self.last_sysid, "compid": self.last_compid},
            "battery": {
                "remaining_pct": bat_rem,
                "voltage_v": bat_v,
                "temperature_c": bat_temp,
                "drain_rate_pct": bat_drain,
            },
            "motor": {
                "vibration_g": vib_g,
                "temperature_c": self._num(imu.get("esc_temp_c", 42.0), 75.0),
                "health": max(0.0, min(1.0, self._num(imu.get("motor_health", 1.0), 0.2))),
            },
            "rgb_camera": {
                "fps": max(0.0, self._num(cam.get("fps", 30.0), 0.0)),
                "clarity_index": clarity,
                "hardware_health": max(0.0, min(1.0, self._num(cam.get("hardware_health", 1.0), 0.2))),
            },
            "thermal_camera": {
                "netd_mk": self._num(thm.get("netd_mk", 48.0), 150.0),
                "drift_offset": self._num(thm.get("drift_offset", 0.0), 3.0),
                "hardware_health": max(0.0, min(1.0, self._num(thm.get("hardware_health", 1.0), 0.2))),
            },
            "lidar": {
                "point_rate_hz": lid_rate,
                "range_noise_cm": self._num(lid.get("range_noise_cm", 1.2), 20.0),
                "hardware_health": max(0.0, min(1.0, self._num(lid.get("hardware_health", 1.0), 0.2))),
            },
            "localization": {
                "hdop": hdop,
                "position_drift_m": self._num(gps.get("position_drift_m", 0.2), 5.0),
                "accuracy": max(0.0, min(1.0, gps_acc)),
            },
            "communication": {
                "rssi_dbm": rssi_raw,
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
    Enforces explicit 9-state flight FSM, rate-limiting, geofencing, velocity/altitude
    clamps, RC/manual override priority, heartbeat-loss recovery, and mandatory RTL overrides.
    """

    def __init__(
        self,
        max_cmd_rate_hz: float = 10.0,
        max_speed_mps: float = 15.0,
        min_alt_m: float = 1.5,
        max_alt_m: float = 45.0,
        geofence_xy: Tuple[float, float, float, float] = (0.0, 800.0, 0.0, 600.0),
        offboard_timeout_sec: float = 0.5,
    ):
        self.min_cmd_interval_sec = 1.0 / max(1.0, max_cmd_rate_hz)
        self.max_speed_mps = max_speed_mps
        self.min_alt_m = min_alt_m
        self.max_alt_m = max_alt_m
        self.geofence_xy = geofence_xy
        self.offboard_timeout_sec = offboard_timeout_sec
        self._last_cmd_ts: Optional[float] = None
        self.state: FlightState = FlightState.PREFLIGHT
        self.last_cmd_acknowledged: bool = False

    def transition_state(self, new_state: FlightState) -> None:
        self.state = new_state

    def record_command_ack(self, result_code: int) -> bool:
        self.last_cmd_acknowledged = (int(result_code) == MAV_RESULT_ACCEPTED)
        if not self.last_cmd_acknowledged and self.state not in (FlightState.RTL, FlightState.EMERGENCY):
            self.state = FlightState.DEGRADED_OPERATION
        return self.last_cmd_acknowledged

    def validate_and_clamp(
        self,
        cmd: Dict[str, Any],
        telemetry: Dict[str, Any],
        role: str,
        now_sec: Optional[float] = None,
    ) -> Dict[str, Any]:
        ts = now_sec if now_sec is not None else time.time()

        # Pilot RC/manual override yields offboard control immediately
        if telemetry.get("rc_override", False):
            self.state = FlightState.DEGRADED_OPERATION
            return {"accepted": False, "reason": "MANUAL_RC_OVERRIDE", "state": self.state.value, "command": None}

        if self._last_cmd_ts is not None and (ts - self._last_cmd_ts) < self.min_cmd_interval_sec:
            return {"accepted": False, "reason": "RATE_LIMIT_EXCEEDED", "state": self.state.value, "command": None}

        bat = float(telemetry.get("battery", {}).get("remaining_pct", 0.0))
        mot_h = float(telemetry.get("motor", {}).get("health", 0.0))
        stale = bool(telemetry.get("telemetry_stale", False))
        hb_lost = bool(telemetry.get("heartbeat_lost", False))

        if hb_lost or stale or bat < 18.0 or mot_h < 0.22:
            self.state = FlightState.EMERGENCY if (hb_lost or stale) else FlightState.RTL
            self._last_cmd_ts = ts
            reason = "HEARTBEAT_LOST_EMERGENCY" if hb_lost else ("STALE_TELEMETRY_EMERGENCY" if stale else "EMERGENCY_RTL_OVERRIDE")
            return {
                "accepted": True,
                "reason": reason,
                "state": self.state.value,
                "command": {"mode": "RTL", "vx": 0.0, "vy": 0.0, "vz": -0.8, "speed_mps": 0.0},
            }

        if role == "Return to Home / Land":
            self.state = FlightState.RTL
            self._last_cmd_ts = ts
            return {
                "accepted": True,
                "reason": "ROLE_RTL",
                "state": self.state.value,
                "command": {"mode": "RTL", "vx": 0.0, "vy": 0.0, "vz": -0.8, "speed_mps": 0.0},
            }

        # Localization-loss safety: prohibit position-dependent movement when c_Localization < 0.40
        loc_c = float(cmd.get("c_Localization", 1.0))
        if cmd.get("relay_mode") == "STATIONARY_RELAY" or (role == "Communication relay" and loc_c < 0.40):
            self.state = FlightState.DEGRADED_OPERATION
            self._last_cmd_ts = ts
            return {
                "accepted": True,
                "reason": "STATIONARY_RELAY_LOCALIZATION_LOSS",
                "state": self.state.value,
                "command": {"mode": "HOLD_STATIONARY", "vx": 0.0, "vy": 0.0, "vz": 0.0, "speed_mps": 0.0},
            }

        x_min, x_max, y_min, y_max = self.geofence_xy
        tx = max(x_min, min(x_max, float(cmd.get("target_x", 0.0))))
        ty = max(y_min, min(y_max, float(cmd.get("target_y", 0.0))))
        tz = max(self.min_alt_m, min(self.max_alt_m, float(cmd.get("target_z", 7.0))))
        spd = max(0.0, min(self.max_speed_mps, float(cmd.get("speed_mps", 5.0))))

        self.state = FlightState.MISSION_EXECUTION
        self._last_cmd_ts = ts
        return {
            "accepted": True,
            "reason": "VALIDATED",
            "state": self.state.value,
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
    """Non-flight-tested PX4/ROS 2 interface specification stub."""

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
        new_role, _, _ = self.role_sel.select_best_role(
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
            "flight_state": self.guard.state.value,
            "guard_result": checked,
        }
