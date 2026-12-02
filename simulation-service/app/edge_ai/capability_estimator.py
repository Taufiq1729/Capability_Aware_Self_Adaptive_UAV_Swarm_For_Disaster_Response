from typing import Dict, Any


class CapabilityEstimator:
    """
    Stage 4: Remaining Capability Estimation.
    Outputs normalized 8D vector [c_RGB, c_Thermal, c_LiDAR, c_Communication,
    c_Mobility, c_Localization, c_Energy, c_Compute] in [0.0, 1.0], integrating
    trained SwarmHealthTCN component-health predictions while keeping diagnostic
    confidence decoupled from capability values.
    """

    def __init__(self, drone_id: str):
        self.drone_id = drone_id

    def estimate(self, telemetry: Dict[str, Any], fault_assessment: Dict[str, Any]) -> Dict[str, Any]:
        torch_res = fault_assessment.get("torch_assessment", {})
        tcn_health = torch_res.get("component_health", {})
        use_tcn = bool(torch_res.get("model_trained", False) and tcn_health)

        # 1. c_RGB
        hw_rgb = telemetry["rgb_camera"]["hardware_health"]
        fps = telemetry["rgb_camera"]["fps"]
        clarity = telemetry["rgb_camera"]["clarity_index"]
        phys_rgb = max(0.0, min(1.0, hw_rgb * (fps / 30.0) * min(1.0, clarity + 0.2)))
        if fps <= 0.0 or hw_rgb <= 0.0:
            c_RGB = 0.0
        elif use_tcn:
            c_RGB = max(0.0, min(1.0, 0.65 * phys_rgb + 0.35 * float(tcn_health.get("rgb_camera", phys_rgb))))
        else:
            c_RGB = phys_rgb

        # 2. c_Thermal
        hw_thermal = telemetry["thermal_camera"]["hardware_health"]
        netd = telemetry["thermal_camera"]["netd_mk"]
        phys_thm = max(0.0, min(1.0, hw_thermal - max(0.0, (netd - 40.0) / 160.0)))
        c_Thermal = max(0.0, min(1.0, 0.65 * phys_thm + 0.35 * float(tcn_health.get("thermal_camera", phys_thm)))) if use_tcn else phys_thm

        # 3. c_LiDAR
        hw_lidar = telemetry["lidar"]["hardware_health"]
        range_noise = telemetry["lidar"]["range_noise_cm"]
        phys_lid = max(0.0, min(1.0, hw_lidar - max(0.0, (range_noise - 2.0) / 25.0)))
        c_LiDAR = max(0.0, min(1.0, 0.65 * phys_lid + 0.35 * float(tcn_health.get("lidar", phys_lid)))) if use_tcn else phys_lid

        # 4. c_Communication
        hw_comm = telemetry["communication"]["radio_health"]
        per = telemetry["communication"]["packet_loss_rate"]
        phys_comm = max(0.0, min(1.0, hw_comm * (1.0 - per)))
        c_Comm = max(0.0, min(1.0, 0.65 * phys_comm + 0.35 * float(tcn_health.get("comm_radio", phys_comm)))) if use_tcn else phys_comm

        # 5. c_Mobility
        hw_motor = telemetry["motor"]["health"]
        vib = telemetry["motor"]["vibration_g"]
        temp = telemetry["motor"]["temperature_c"]
        phys_mob = max(0.0, min(1.0, hw_motor - (max(0.0, (vib - 1.2) / 6.0) * 0.6 + max(0.0, (temp - 50.0) / 40.0) * 0.4)))
        c_Mobility = max(0.0, min(1.0, 0.65 * phys_mob + 0.35 * float(tcn_health.get("motor", phys_mob)))) if use_tcn else phys_mob

        # 6. c_Localization
        hdop = telemetry["localization"]["hdop"]
        phys_loc = max(0.0, min(1.0, telemetry["localization"]["accuracy"] - max(0.0, (hdop - 1.0) / 4.0)))
        c_Loc = max(0.0, min(1.0, 0.65 * phys_loc + 0.35 * float(tcn_health.get("gps", phys_loc)))) if use_tcn else phys_loc

        # 7. c_Energy
        pct_bat = telemetry["battery"]["remaining_pct"]
        c_Energy = max(0.0, min(1.0, pct_bat / 100.0))

        # 8. c_Compute
        cpu_load = telemetry["compute"]["cpu_load_pct"]
        latency = telemetry["compute"]["latency_ms"]
        compute_margin = min(1.0, max(0.0, (100.0 - cpu_load) / 70.0))
        c_Compute = max(0.0, min(1.0, compute_margin * (1.0 if latency < 40 else 40.0 / latency)))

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

        diag_conf = float(fault_assessment.get("diagnostic_confidence", 0.95))
        uncertainty_std = float(torch_res.get("uncertainty_std", 0.02))
        cap_conf_val = round(max(0.1, min(0.99, diag_conf - 0.5 * uncertainty_std)), 3)
        capability_confidence = {k: cap_conf_val for k in capability_vector.keys()}

        critical_caps = min(c_Mobility, c_Energy, c_Comm)
        sensing_caps = min(c_RGB, c_Thermal, c_LiDAR, c_Loc)
        if critical_caps < 0.25 or pct_bat < 18.0:
            op_status = "CRITICAL"
        elif sensing_caps < 0.55 or critical_caps < 0.60:
            op_status = "DEGRADED"
        else:
            op_status = "HEALTHY"

        return {
            "drone_id": self.drone_id,
            "capability_vector": capability_vector,
            "capability_confidence": capability_confidence,
            "operational_status": op_status,
            "diagnostic_confidence": round(diag_conf, 3),
        }
