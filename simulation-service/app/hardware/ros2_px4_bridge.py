import math
import time
from typing import Dict, Any, List, Optional

from app.edge_ai.anomaly_detector import EdgeAnomalyDetector
from app.edge_ai.fault_diagnoser import EdgeFaultDiagnoser
from app.edge_ai.capability_estimator import CapabilityEstimator
from app.adaptation.role_selector import SafetyConstrainedRoleSelector
from app.communication.p2p_mesh import P2PCommunicationMesh
from app.hardware.hil_interface import HardwareSafetyGuard, FlightState
from app.hardware.px4_sitl_adapter import PX4SITLAdapter, enu_to_ned
from app.hardware.feature_contract import evaluate_raw_features_against_contract

try:
    import rclpy  # type: ignore
    from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy, HistoryPolicy  # type: ignore
    ROS2_RCLPY_AVAILABLE = True
except ImportError:
    rclpy = None
    QoSProfile = None
    ROS2_RCLPY_AVAILABLE = False


def ned_to_enu(x_ned: float, y_ned: float, z_ned: float) -> Dict[str, float]:
    """Converts PX4 NED coordinates (m) to SAFE-SWARM ENU coordinates (m)."""
    return {"x_enu": float(y_ned), "y_enu": float(x_ned), "z_enu": -float(z_ned)}


FEATURE_PROVENANCE_MATRIX: List[Dict[str, Any]] = [
    {"idx": 0, "name": "battery_remaining_pct", "unit": "%", "classification": "A_DIRECT_PX4", "topic": "/fmu/out/battery_status", "range": [0.0, 100.0]},
    {"idx": 1, "name": "battery_voltage_v", "unit": "V", "classification": "A_DIRECT_PX4", "topic": "/fmu/out/battery_status", "range": [18.0, 26.0]},
    {"idx": 2, "name": "battery_temp_c", "unit": "degC", "classification": "A_DIRECT_PX4", "topic": "/fmu/out/battery_status", "range": [0.0, 90.0]},
    {"idx": 3, "name": "battery_drain_rate", "unit": "%/step", "classification": "C_DERIVED", "topic": "/fmu/out/battery_status", "range": [0.0, 10.0]},
    {"idx": 4, "name": "motor_vibration_g", "unit": "G", "classification": "C_DERIVED", "topic": "/fmu/out/sensor_combined", "range": [0.0, 15.0]},
    {"idx": 5, "name": "motor_temp_c", "unit": "degC", "classification": "E_UNAVAILABLE", "topic": "none (fault_adapter)", "range": [20.0, 120.0]},
    {"idx": 6, "name": "rgb_fps", "unit": "Hz", "classification": "E_UNAVAILABLE", "topic": "none (payload_adapter)", "range": [0.0, 60.0]},
    {"idx": 7, "name": "rgb_clarity_index", "unit": "0-1", "classification": "E_UNAVAILABLE", "topic": "none (payload_adapter)", "range": [0.0, 1.0]},
    {"idx": 8, "name": "thermal_netd_mk", "unit": "mK", "classification": "E_UNAVAILABLE", "topic": "none (payload_adapter)", "range": [20.0, 500.0]},
    {"idx": 9, "name": "thermal_drift_offset", "unit": "degC", "classification": "E_UNAVAILABLE", "topic": "none (payload_adapter)", "range": [0.0, 10.0]},
    {"idx": 10, "name": "lidar_point_rate_hz", "unit": "Hz", "classification": "E_UNAVAILABLE", "topic": "none (payload_adapter)", "range": [0.0, 150000.0]},
    {"idx": 11, "name": "lidar_range_noise_cm", "unit": "cm", "classification": "E_UNAVAILABLE", "topic": "none (payload_adapter)", "range": [0.0, 50.0]},
    {"idx": 12, "name": "gps_hdop", "unit": "m", "classification": "A_DIRECT_PX4", "topic": "/fmu/out/vehicle_gps_position", "range": [0.3, 20.0]},
    {"idx": 13, "name": "gps_position_drift_m", "unit": "m", "classification": "C_DERIVED", "topic": "/fmu/out/vehicle_gps_position", "range": [0.0, 20.0]},
    {"idx": 14, "name": "comm_rssi_dbm", "unit": "dBm", "classification": "E_UNAVAILABLE", "topic": "none (radio_adapter)", "range": [-110.0, -20.0]},
    {"idx": 15, "name": "comm_packet_loss_rate", "unit": "0-1", "classification": "E_UNAVAILABLE", "topic": "none (radio_adapter)", "range": [0.0, 1.0]},
    {"idx": 16, "name": "compute_cpu_load_pct", "unit": "%", "classification": "C_DERIVED", "topic": "/proc/stat or adapter", "range": [0.0, 100.0]},
    {"idx": 17, "name": "smoke_density", "unit": "0-1", "classification": "B_GAZEBO_SENSOR", "topic": "gazebo_env/smoke", "range": [0.0, 1.0]},
]


class PX4ROS2VehicleBridge:
    """
    Isolated per-vehicle PX4 SITL / ROS 2 (uXRCE-DDS) bridge.
    Maps live PX4 uORB messages into SAFE-SWARM's 18D TCN telemetry schema,
    runs SwarmHealthTCN -> CapabilityEstimator -> SafetyConstrainedRoleSelector,
    and enforces HardwareSafetyGuard before emitting PX4 offboard commands.
    """

    def __init__(
        self,
        drone_id: str,
        system_id: int = 1,
        namespace: str = "",
        allow_arming: bool = False,
        sitl_test_profile: bool = False,
        max_staleness_sec: float = 1.5,
    ):
        self.drone_id = drone_id
        self.system_id = system_id
        self.namespace = namespace.strip("/")
        self.allow_arming = bool(allow_arming and sitl_test_profile)
        self.sitl_test_profile = sitl_test_profile
        self.max_staleness_sec = max_staleness_sec

        self.connection_status = "OFFLINE"
        self.current_role = "Search and exploration"
        self.px4_nav_state = "UNKNOWN"
        self.armed = False
        self.last_rx_ts: Optional[float] = None
        self.position_enu = {"x_enu": 0.0, "y_enu": 0.0, "z_enu": 0.0}
        self.velocity_enu = {"vx_enu": 0.0, "vy_enu": 0.0, "vz_enu": 0.0}
        self.last_ack: Optional[Dict[str, Any]] = None
        self.injected_faults: Dict[str, float] = {}

        self.anomaly_detector = EdgeAnomalyDetector(drone_id)
        self.fault_diagnoser = EdgeFaultDiagnoser(drone_id)
        self.capability_estimator = CapabilityEstimator(drone_id)
        self.role_selector = SafetyConstrainedRoleSelector(drone_id)
        self.safety_guard = HardwareSafetyGuard(max_cmd_rate_hz=10.0)
        self.sitl_adapter = PX4SITLAdapter(system_id=system_id, dds_interface="127.0.0.1")

    def topic(self, suffix: str) -> str:
        prefix = f"/{self.namespace}" if self.namespace else ""
        return f"{prefix}{suffix}"

    def inject_sitl_fault(self, component: str, severity: float = 0.85) -> None:
        self.injected_faults[component] = max(0.0, min(1.0, float(severity)))

    def clear_sitl_faults(self) -> None:
        self.injected_faults.clear()

    def ingest_px4_bundle(self, px4_msgs: Dict[str, Any], now_sec: Optional[float] = None, strict_missing: bool = False) -> Dict[str, Any]:
        """
        Converts a PX4 uXRCE-DDS topic bundle (vehicle_status, vehicle_odometry,
        battery_status, sensor_combined, vehicle_gps_position) into SAFE-SWARM's
        canonical telemetry dictionary and attaches a 18-feature provenance_audit.
        When strict_missing=True, unavailable payload/radio sensors are marked
        explicitly degraded/missing rather than filled with nominal defaults.
        """
        ts = now_sec if now_sec is not None else time.time()
        v_stat = px4_msgs.get("vehicle_status", {})
        if int(v_stat.get("system_id", self.system_id)) != self.system_id:
            raise ValueError(f"Vehicle ID mismatch: expected sysid={self.system_id}, got {v_stat.get('system_id')}")

        msg_ts = float(px4_msgs.get("timestamp_sec", ts))
        stale = (ts - msg_ts) > self.max_staleness_sec
        self.last_rx_ts = ts
        self.connection_status = "TELEMETRY_STALE" if stale else "CONNECTED"

        self.armed = int(v_stat.get("arming_state", 1)) == 2
        self.px4_nav_state = str(v_stat.get("nav_state_label", v_stat.get("nav_state", "UNKNOWN")))

        odom = px4_msgs.get("vehicle_odometry", {})
        pos_ned = odom.get("position", [0.0, 0.0, 0.0])
        vel_ned = odom.get("velocity", [0.0, 0.0, 0.0])
        self.position_enu = ned_to_enu(pos_ned[0], pos_ned[1], pos_ned[2])
        v_enu = ned_to_enu(vel_ned[0], vel_ned[1], vel_ned[2])
        self.velocity_enu = {"vx_enu": v_enu["x_enu"], "vy_enu": v_enu["y_enu"], "vz_enu": v_enu["z_enu"]}

        bat = px4_msgs.get("battery_status", {})
        # PX4 battery_status.remaining is in [0.0, 1.0]; -1 means unavailable -> conservative 0.0
        rem_raw = bat.get("remaining", -1.0)
        rem_pct = max(0.0, min(100.0, float(rem_raw) * 100.0)) if (rem_raw is not None and float(rem_raw) >= 0.0) else 0.0
        volt_v = float(bat["voltage_v"]) if "voltage_v" in bat and math.isfinite(float(bat["voltage_v"])) else 19.0
        bat_temp = float(bat.get("temperature", 28.0)) if math.isfinite(float(bat.get("temperature", 28.0))) else 45.0

        imu = px4_msgs.get("sensor_combined", {})
        acc = imu.get("accelerometer_m_s2", [0.0, 0.0, -9.81])
        vib_g = abs(math.sqrt(sum(float(a) ** 2 for a in acc)) / 9.80665 - 1.0) * 4.0 + 0.7

        gps = px4_msgs.get("vehicle_gps_position", {})
        hdop = float(gps.get("hdop", 6.0)) if gps else 6.0
        fix_type = int(gps.get("fix_type", 0)) if gps else 0
        gps_acc = 1.0 if fix_type >= 3 else 0.2

        # Apply controlled adapter-level fault injection if requested for SITL experiments
        mot_h = 1.0 - self.injected_faults.get("motor", 0.0)
        rgb_h = 1.0 - self.injected_faults.get("rgb_camera", 0.0)
        thm_h = 1.0 - self.injected_faults.get("thermal_camera", 0.0)
        lid_h = 1.0 - self.injected_faults.get("lidar", 0.0)
        rad_h = 1.0 - self.injected_faults.get("comm_radio", 0.0)
        if "battery" in self.injected_faults:
            rem_pct = min(rem_pct, max(5.0, 100.0 * (1.0 - self.injected_faults["battery"])))
        if "motor" in self.injected_faults:
            vib_g += 4.5 * self.injected_faults["motor"]
        smoke_present = "environment" in px4_msgs and "smoke_density" in px4_msgs.get("environment", {})
        smoke = float(px4_msgs.get("environment", {}).get("smoke_density", 0.0))

        payload_present = {
            "motor_temp_c": "motor" in self.injected_faults,
            "rgb_camera": "rgb_camera" in px4_msgs or "rgb_camera" in self.injected_faults,
            "thermal_camera": "thermal_camera" in px4_msgs or "thermal_camera" in self.injected_faults,
            "lidar": "lidar" in px4_msgs or "lidar" in self.injected_faults,
            "comm_radio": "communication" in px4_msgs or "comm_radio" in self.injected_faults,
        }
        missing_features: List[str] = []
        if not payload_present["motor_temp_c"]:
            missing_features.append("motor_temp_c")
        if not payload_present["rgb_camera"]:
            missing_features.extend(["rgb_fps", "rgb_clarity_index"])
        if not payload_present["thermal_camera"]:
            missing_features.extend(["thermal_netd_mk", "thermal_drift_offset"])
        if not payload_present["lidar"]:
            missing_features.extend(["lidar_point_rate_hz", "lidar_range_noise_cm"])
        if not payload_present["comm_radio"]:
            missing_features.extend(["comm_rssi_dbm", "comm_packet_loss_rate"])
        if not smoke_present:
            missing_features.append("smoke_density")

        # When strict_missing=True, do not fill unavailable payload/radio sensors with nominal values
        if strict_missing:
            mot_temp = 42.0 + (35.0 * self.injected_faults["motor"]) if payload_present["motor_temp_c"] else 0.0
            rgb_fps = 30.0 * rgb_h if payload_present["rgb_camera"] else 0.0
            rgb_clarity = max(0.0, rgb_h * (1.0 - 0.55 * smoke)) if payload_present["rgb_camera"] else 0.0
            rgb_hw = max(0.0, min(1.0, rgb_h)) if payload_present["rgb_camera"] else 0.0
            thm_netd = 48.0 + 180.0 * self.injected_faults.get("thermal_camera", 0.0) if payload_present["thermal_camera"] else 0.0
            thm_drift = 3.5 * self.injected_faults.get("thermal_camera", 0.0) if payload_present["thermal_camera"] else 0.0
            thm_hw = max(0.0, min(1.0, thm_h)) if payload_present["thermal_camera"] else 0.0
            lid_rate = 98000.0 * lid_h if payload_present["lidar"] else 0.0
            lid_noise = 1.2 + 20.0 * self.injected_faults.get("lidar", 0.0) if payload_present["lidar"] else 0.0
            lid_hw = max(0.0, min(1.0, lid_h)) if payload_present["lidar"] else 0.0
            rssi = -55.0 - 40.0 * self.injected_faults.get("comm_radio", 0.0) if payload_present["comm_radio"] else -110.0
            pkt_loss = min(1.0, 0.02 + 0.85 * self.injected_faults.get("comm_radio", 0.0)) if payload_present["comm_radio"] else 1.0
            rad_hw = max(0.0, min(1.0, rad_h)) if payload_present["comm_radio"] else 0.0
        else:
            mot_temp = 42.0 + (35.0 * self.injected_faults.get("motor", 0.0))
            rgb_fps = 30.0 * rgb_h
            rgb_clarity = max(0.0, rgb_h * (1.0 - 0.55 * smoke))
            rgb_hw = max(0.0, min(1.0, rgb_h))
            thm_netd = 48.0 + 180.0 * self.injected_faults.get("thermal_camera", 0.0)
            thm_drift = 3.5 * self.injected_faults.get("thermal_camera", 0.0)
            thm_hw = max(0.0, min(1.0, thm_h))
            lid_rate = 98000.0 * lid_h
            lid_noise = 1.2 + 20.0 * self.injected_faults.get("lidar", 0.0)
            lid_hw = max(0.0, min(1.0, lid_h))
            rssi = -55.0 - 40.0 * self.injected_faults.get("comm_radio", 0.0)
            pkt_loss = min(1.0, 0.02 + 0.85 * self.injected_faults.get("comm_radio", 0.0))
            rad_hw = max(0.0, min(1.0, rad_h))

        cpu_load = min(100.0, 35.0 + 60.0 * self.injected_faults.get("compute", 0.0))
        gps_hdop_val = hdop + (5.0 * self.injected_faults.get("gps", 0.0))
        gps_drift_val = 0.2 + (4.5 * self.injected_faults.get("gps", 0.0))
        bat_drain_val = 0.35 + (1.5 if "battery" in self.injected_faults else 0.0)

        # Contract evaluation across all 18 features
        raw_18 = [
            rem_pct if (bat and float(bat.get("remaining", -1.0)) >= 0.0) else None,
            float(bat["voltage_v"]) if ("voltage_v" in bat) else None,
            float(bat["temperature"]) if ("temperature" in bat) else None,
            bat_drain_val if bool(bat) else None,
            vib_g if bool(imu) else None,
            mot_temp if payload_present["motor_temp_c"] else None,
            rgb_fps if payload_present["rgb_camera"] else None,
            rgb_clarity if payload_present["rgb_camera"] else None,
            thm_netd if payload_present["thermal_camera"] else None,
            thm_drift if payload_present["thermal_camera"] else None,
            lid_rate if payload_present["lidar"] else None,
            lid_noise if payload_present["lidar"] else None,
            gps_hdop_val if bool(gps) else None,
            gps_drift_val if bool(gps) else None,
            rssi if payload_present["comm_radio"] else None,
            pkt_loss if payload_present["comm_radio"] else None,
            cpu_load,
            smoke if smoke_present else None,
        ]
        supported_18 = [
            True, True, True, True, True,
            payload_present["motor_temp_c"],
            payload_present["rgb_camera"], payload_present["rgb_camera"],
            payload_present["thermal_camera"], payload_present["thermal_camera"],
            payload_present["lidar"], payload_present["lidar"],
            True, True,
            payload_present["comm_radio"], payload_present["comm_radio"],
            True,
            smoke_present,
        ]
        contract_eval = evaluate_raw_features_against_contract(
            raw_18,
            supported_18,
            timestamps=[msg_ts] * 18,
            now_sec=ts,
        )

        return {
            "drone_id": self.drone_id,
            "timestamp_sec": msg_ts,
            "telemetry_stale": stale,
            "heartbeat_lost": stale,
            "rc_override": bool(v_stat.get("rc_override", False)),
            "feature_contract": contract_eval,
            "provenance_audit": {
                "timestamp_sec": msg_ts,
                "freshness_sec": round(max(0.0, ts - msg_ts), 4),
                "strict_missing": strict_missing,
                "missing_features": missing_features,
                "available_count": 18 - len(missing_features),
                "unavailable_count": len(missing_features),
                "fault_injection_active": sorted(self.injected_faults.keys()),
            },
            "battery": {
                "remaining_pct": rem_pct,
                "voltage_v": volt_v,
                "temperature_c": bat_temp,
                "drain_rate_pct": 0.35 + (1.5 if "battery" in self.injected_faults else 0.0),
            },
            "motor": {
                "vibration_g": vib_g,
                "temperature_c": mot_temp,
                "health": max(0.0, min(1.0, mot_h)),
            },
            "rgb_camera": {
                "fps": rgb_fps,
                "clarity_index": rgb_clarity,
                "hardware_health": rgb_hw,
            },
            "thermal_camera": {
                "netd_mk": thm_netd,
                "drift_offset": thm_drift,
                "hardware_health": thm_hw,
            },
            "lidar": {
                "point_rate_hz": lid_rate,
                "range_noise_cm": lid_noise,
                "hardware_health": lid_hw,
            },
            "localization": {
                "hdop": hdop + (5.0 * self.injected_faults.get("gps", 0.0)),
                "position_drift_m": 0.2 + (4.5 * self.injected_faults.get("gps", 0.0)),
                "accuracy": max(0.0, min(1.0, gps_acc * (1.0 - self.injected_faults.get("gps", 0.0)))),
            },
            "communication": {
                "rssi_dbm": rssi,
                "packet_loss_rate": pkt_loss,
                "radio_health": rad_hw,
            },
            "compute": {
                "cpu_load_pct": min(100.0, 35.0 + 60.0 * self.injected_faults.get("compute", 0.0)),
            },
            "environment": {"smoke_density": smoke},
        }

    def step_closed_loop(self, px4_msgs: Dict[str, Any], nav_target_enu: Dict[str, Any], now_sec: Optional[float] = None) -> Dict[str, Any]:
        t0 = time.perf_counter()
        tel = self.ingest_px4_bundle(px4_msgs, now_sec=now_sec)
        anom = self.anomaly_detector.process(tel)
        diag = self.fault_diagnoser.assess_fault(tel, anom)
        cap_res = self.capability_estimator.estimate(tel, diag)
        cap = cap_res["capability_vector"]
        new_role, _, reason = self.role_selector.select_best_role(
            self.current_role,
            cap,
            tel["battery"]["remaining_pct"],
            diagnostic_confidence=diag.get("diagnostic_confidence", 0.5),
            scan_outcome=diag,
        )
        self.current_role = new_role

        relay_mode = None
        if new_role == "Communication relay":
            relay_mode = "STATIONARY_RELAY" if cap.get("c_Localization", 0.0) < 0.40 else "MOBILE_RELAY"

        guarded_target = {**nav_target_enu, "c_Localization": cap.get("c_Localization", 1.0)}
        if relay_mode is not None:
            guarded_target["relay_mode"] = relay_mode

        checked = self.safety_guard.validate_and_clamp(guarded_target, tel, new_role, now_sec=now_sec)
        cmd_dispatched = False
        if checked["accepted"]:
            if checked["command"]["mode"] == "RTL":
                cmd_dispatched = self.sitl_adapter.trigger_emergency_rtl(checked["reason"])
            elif checked["command"]["mode"] == "HOLD_STATIONARY":
                cmd_dispatched = False  # Stationary hold: no relocation setpoint emitted
            elif self.allow_arming or self.sitl_test_profile:
                cmd_dispatched = self.sitl_adapter.send_navigation_command(checked["command"])

        if self.safety_guard.state == FlightState.EMERGENCY:
            self.connection_status = "EMERGENCY"
        elif new_role == "Return to Home / Land" or self.role_selector.autonomy_mode != "CONNECTED_AUTONOMY":
            self.connection_status = "DEGRADED"

        return {
            "drone_id": self.drone_id,
            "system_id": self.system_id,
            "namespace": self.namespace,
            "connection_status": self.connection_status,
            "px4_nav_state": self.px4_nav_state,
            "autonomy_mode": self.role_selector.autonomy_mode,
            "role": new_role,
            "relay_mode": relay_mode,
            "reason": reason,
            "diagnostic_confidence": diag.get("diagnostic_confidence"),
            "predicted_faults": diag.get("torch_assessment", {}).get("fault_probabilities", {}),
            "capabilities": cap,
            "position_enu": dict(self.position_enu),
            "command_dispatched": cmd_dispatched,
            "guard_result": checked,
            "loop_latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        }


class PX4MultiVehicleCoordinator:
    """Manages N isolated PX4ROS2VehicleBridge instances and updates the simulated NetworkX mesh."""

    def __init__(self, num_vehicles: int = 3, sitl_test_profile: bool = False):
        self.bridges: Dict[str, PX4ROS2VehicleBridge] = {
            f"UAV-{i}": PX4ROS2VehicleBridge(
                drone_id=f"UAV-{i}",
                system_id=i,
                namespace=f"uav_{i}",
                allow_arming=False,
                sitl_test_profile=sitl_test_profile,
            )
            for i in range(1, num_vehicles + 1)
        }
        self.mesh = P2PCommunicationMesh(comm_range=240.0, base_packet_loss=0.05)

    def step_fleet(self, per_uav_msgs: Dict[str, Dict[str, Any]], nav_targets: Dict[str, Dict[str, Any]], now_sec: Optional[float] = None) -> Dict[str, Any]:
        outputs = {}
        positions = {}
        comm_healths = {}
        for did, bridge in self.bridges.items():
            if did in per_uav_msgs:
                out = bridge.step_closed_loop(per_uav_msgs[did], nav_targets.get(did, {"target_x": 0.0, "target_y": 0.0, "target_z": 7.0}), now_sec=now_sec)
                outputs[did] = out
                positions[did] = (out["position_enu"]["x_enu"], out["position_enu"]["y_enu"])
                comm_healths[did] = out["capabilities"].get("c_Communication", 1.0)
        g = self.mesh.update_topology(positions, comm_healths)
        return {
            "vehicles": outputs,
            "simulated_mesh_edges": [list(e) for e in g.edges()],
            "mesh_note": "NetworkX P2P mesh is simulated from vehicle positions (not physical radio hardware).",
        }
