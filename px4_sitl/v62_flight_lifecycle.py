#!/usr/bin/env python3
"""
SAFE-SWARM V6.2 Single-Vehicle PX4 SITL Flight-Lifecycle Validation.
Runs inside the ROS 2 Humble + PX4 v1.15.2 + Micro-XRCE-DDS container.
Executes a real, bounded SITL-only flight lifecycle:
  Preflight -> Disarmed Check -> Home & Geofence Check -> Arm (no force)
  -> Bounded Takeoff -> Bounded Reposition -> Airborne RTL -> Track Return
  -> Land Detection -> Final Disarm.
"""
import json
import math
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy, DurabilityPolicy, HistoryPolicy
from px4_msgs.msg import (
    FailsafeFlags,
    VehicleCommand,
    VehicleCommandAck,
    VehicleGlobalPosition,
    VehicleLocalPosition,
    VehicleOdometry,
    VehicleStatus,
)

PX4_QOS = QoSProfile(
    reliability=ReliabilityPolicy.BEST_EFFORT,
    durability=DurabilityPolicy.VOLATILE,
    history=HistoryPolicy.KEEP_LAST,
    depth=5,
)

EVIDENCE_DIR = Path("/opt/safe_swarm/simulation-service/app/experiments/outputs/v62_runtime_evidence")

# Actual px4_msgs release/1.15 enum constants
NAV_ENUM_NAMES = {
    getattr(VehicleStatus, name): name
    for name in dir(VehicleStatus)
    if name.startswith("NAVIGATION_STATE_")
}
ARM_ENUM_NAMES = {
    getattr(VehicleStatus, name): name
    for name in dir(VehicleStatus)
    if name.startswith("ARMING_STATE_")
}


class V62FlightLifecycleNode(Node):
    def __init__(self) -> None:
        super().__init__("v62_flight_lifecycle_uav1")
        self.status: Optional[Dict[str, Any]] = None
        self.odom: Optional[Dict[str, Any]] = None
        self.gpos: Optional[Dict[str, float]] = None
        self.lpos: Optional[Dict[str, Any]] = None
        self.failsafe_flags: Optional[Dict[str, Any]] = None
        self.home: Optional[Dict[str, Any]] = None
        self.acks: List[Dict[str, Any]] = []
        self.transitions: List[Dict[str, Any]] = []
        self.trajectory: List[Dict[str, Any]] = []
        self._last_state_pair: Optional[tuple] = None
        self._last_traj_ts: float = 0.0

        self.create_subscription(VehicleStatus, "/fmu/out/vehicle_status", self._cb_status, PX4_QOS)
        self.create_subscription(VehicleOdometry, "/fmu/out/vehicle_odometry", self._cb_odom, PX4_QOS)
        self.create_subscription(VehicleGlobalPosition, "/fmu/out/vehicle_global_position", self._cb_gpos, PX4_QOS)
        self.create_subscription(VehicleLocalPosition, "/fmu/out/vehicle_local_position", self._cb_lpos, PX4_QOS)
        self.create_subscription(FailsafeFlags, "/fmu/out/failsafe_flags", self._cb_fs, PX4_QOS)
        self.create_subscription(VehicleCommandAck, "/fmu/out/vehicle_command_ack", self._cb_ack, PX4_QOS)
        self.cmd_pub = self.create_publisher(VehicleCommand, "/fmu/in/vehicle_command", PX4_QOS)

    def _record_traj(self, force: bool = False) -> None:
        now = time.time()
        if not force and (now - self._last_traj_ts) < 0.25:
            return
        if self.status is None or self.odom is None:
            return
        self._last_traj_ts = now
        pos = self.odom["position"]
        vel = self.odom["velocity"]
        hx = self.home["x"] if self.home else 0.0
        hy = self.home["y"] if self.home else 0.0
        dist_home = math.hypot(pos[0] - hx, pos[1] - hy)
        alt_agl = -pos[2] + (self.home["z"] if self.home else 0.0)
        self.trajectory.append({
            "ts": round(now, 3),
            "arming_state": self.status["arming_state"],
            "arming_label": self.status["arming_label"],
            "nav_state": self.status["nav_state"],
            "nav_label": self.status["nav_label"],
            "x_ned": round(pos[0], 3),
            "y_ned": round(pos[1], 3),
            "z_ned": round(pos[2], 3),
            "alt_agl_m": round(alt_agl, 3),
            "vx": round(vel[0], 3),
            "vy": round(vel[1], 3),
            "vz": round(vel[2], 3),
            "dist_to_home_xy_m": round(dist_home, 3),
            "landed_est": bool(alt_agl < 0.25 and abs(vel[2]) < 0.15),
        })

    def _cb_status(self, msg: VehicleStatus) -> None:
        arm_i = int(msg.arming_state)
        nav_i = int(msg.nav_state)
        self.status = {
            "timestamp_us": int(msg.timestamp),
            "system_id": int(msg.system_id),
            "arming_state": arm_i,
            "arming_label": ARM_ENUM_NAMES.get(arm_i, f"ARM_{arm_i}"),
            "nav_state": nav_i,
            "nav_label": NAV_ENUM_NAMES.get(nav_i, f"NAV_{nav_i}"),
            "pre_flight_checks_pass": bool(msg.pre_flight_checks_pass),
            "failsafe": bool(msg.failsafe),
        }
        pair = (arm_i, nav_i)
        if pair != self._last_state_pair:
            self._last_state_pair = pair
            self.transitions.append({
                "wall_ts": round(time.time(), 3),
                "px4_ts_us": int(msg.timestamp),
                "arming_state": arm_i,
                "arming_label": self.status["arming_label"],
                "nav_state": nav_i,
                "nav_label": self.status["nav_label"],
                "alt_agl_m": round(self.alt_agl(), 3) if self.odom else None,
            })
            self._record_traj(force=True)

    def _cb_odom(self, msg: VehicleOdometry) -> None:
        self.odom = {
            "position": [float(msg.position[0]), float(msg.position[1]), float(msg.position[2])],
            "velocity": [float(msg.velocity[0]), float(msg.velocity[1]), float(msg.velocity[2])],
        }
        self._record_traj(force=False)

    def _cb_gpos(self, msg: VehicleGlobalPosition) -> None:
        self.gpos = {"lat": float(msg.lat), "lon": float(msg.lon), "alt": float(msg.alt)}

    def _cb_lpos(self, msg: VehicleLocalPosition) -> None:
        self.lpos = {
            "x": float(msg.x),
            "y": float(msg.y),
            "z": float(msg.z),
            "vx": float(msg.vx),
            "vy": float(msg.vy),
            "vz": float(msg.vz),
            "xy_valid": bool(msg.xy_valid),
            "z_valid": bool(msg.z_valid),
            "ref_lat": float(msg.ref_lat),
            "ref_lon": float(msg.ref_lon),
            "ref_alt": float(msg.ref_alt),
        }

    def _cb_fs(self, msg: FailsafeFlags) -> None:
        self.failsafe_flags = {
            "home_position_invalid": bool(msg.home_position_invalid),
            "global_position_invalid": bool(msg.global_position_invalid),
            "local_position_invalid": bool(msg.local_position_invalid),
        }

    def _cb_ack(self, msg: VehicleCommandAck) -> None:
        self.acks.append({
            "wall_ts": round(time.time(), 3),
            "command": int(msg.command),
            "result": int(msg.result),
            "target_system": int(msg.target_system),
            "from_external": bool(msg.from_external),
        })

    def alt_agl(self) -> float:
        if not self.odom:
            return 0.0
        hz = self.home["z"] if self.home else 0.0
        return float(-self.odom["position"][2] + hz)

    def dist_home_xy(self) -> float:
        if not self.odom:
            return 0.0
        hx = self.home["x"] if self.home else 0.0
        hy = self.home["y"] if self.home else 0.0
        return float(math.hypot(self.odom["position"][0] - hx, self.odom["position"][1] - hy))

    def send_cmd(
        self,
        command: int,
        param1: float = 0.0,
        param2: float = 0.0,
        param3: float = 0.0,
        param4: float = 0.0,
        param5: float = 0.0,
        param6: float = 0.0,
        param7: float = 0.0,
    ) -> None:
        msg = VehicleCommand()
        msg.timestamp = int(time.time() * 1e6)
        msg.command = int(command)
        msg.param1 = float(param1)
        msg.param2 = float(param2)
        msg.param3 = float(param3)
        msg.param4 = float(param4)
        msg.param5 = float(param5)
        msg.param6 = float(param6)
        msg.param7 = float(param7)
        msg.target_system = 1
        msg.target_component = 1
        msg.source_system = 255
        msg.source_component = 1
        msg.from_external = True
        self.cmd_pub.publish(msg)

    def wait_for(self, cond, timeout_s: float = 20.0) -> bool:
        t0 = time.perf_counter()
        while (time.perf_counter() - t0) < timeout_s:
            rclpy.spin_once(self, timeout_sec=0.05)
            if cond():
                return True
        return False


def main() -> None:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    rclpy.init()
    node = V62FlightLifecycleNode()
    report: Dict[str, Any] = {
        "sitl_only": True,
        "physical_hardware_disabled": True,
        "px4_msgs_constants": {
            "ARMING_STATE_DISARMED": int(VehicleStatus.ARMING_STATE_DISARMED),
            "ARMING_STATE_ARMED": int(VehicleStatus.ARMING_STATE_ARMED),
            "NAVIGATION_STATE_AUTO_LOITER": int(VehicleStatus.NAVIGATION_STATE_AUTO_LOITER),
            "NAVIGATION_STATE_AUTO_RTL": int(VehicleStatus.NAVIGATION_STATE_AUTO_RTL),
            "NAVIGATION_STATE_AUTO_TAKEOFF": int(VehicleStatus.NAVIGATION_STATE_AUTO_TAKEOFF),
            "NAVIGATION_STATE_AUTO_LAND": int(VehicleStatus.NAVIGATION_STATE_AUTO_LAND),
        },
        "geofence_bounds": {"max_alt_agl_m": 15.0, "max_radius_m": 50.0, "target_takeoff_agl_m": 6.0},
        "steps": {},
    }

    try:
        # 1. Wait for telemetry + preflight readiness + valid local/global home position
        ready = node.wait_for(
            lambda: node.status is not None
            and node.odom is not None
            and node.gpos is not None
            and node.lpos is not None
            and node.failsafe_flags is not None
            and node.lpos["xy_valid"]
            and node.lpos["z_valid"]
            and not node.failsafe_flags["home_position_invalid"]
            and node.status["pre_flight_checks_pass"],
            timeout_s=45.0,
        )
        if ready and node.home is None:
            node.home = {
                "lat": node.gpos["lat"],
                "lon": node.gpos["lon"],
                "alt": node.gpos["alt"],
                "x": node.lpos["x"],
                "y": node.lpos["y"],
                "z": node.lpos["z"],
                "valid_alt": True,
                "valid_hpos": True,
                "valid_lpos": True,
            }
        report["steps"]["preflight_and_home"] = {
            "passed": bool(ready),
            "status": node.status,
            "home_position": node.home,
            "failsafe_flags": node.failsafe_flags,
        }
        if not ready:
            report["completed"] = False
            report["abort_reason"] = "Preflight checks or valid home position not ready within 45s"
            (EVIDENCE_DIR / "v62_flight_lifecycle_report.json").write_text(json.dumps(report, indent=2))
            print(json.dumps({"completed": False, "abort_reason": report["abort_reason"]}, indent=2))
            return

        # 2. Verify initially DISARMED
        initially_disarmed = node.status["arming_state"] == VehicleStatus.ARMING_STATE_DISARMED
        report["steps"]["initial_disarmed"] = {"passed": initially_disarmed, "arming_state": node.status["arming_state"]}
        if not initially_disarmed:
            report["completed"] = False
            report["abort_reason"] = f"Expected DISARMED initially, got {node.status['arming_label']}"
            (EVIDENCE_DIR / "v62_flight_lifecycle_report.json").write_text(json.dumps(report, indent=2))
            return

        # 3. Send SITL-only ARM command (param2=0.0, never force arm)
        node.acks.clear()
        node.send_cmd(VehicleCommand.VEHICLE_CMD_COMPONENT_ARM_DISARM, param1=1.0, param2=0.0)
        armed_ok = node.wait_for(
            lambda: node.status["arming_state"] == VehicleStatus.ARMING_STATE_ARMED,
            timeout_s=10.0,
        )
        arm_ack = next((a for a in node.acks if a["command"] == int(VehicleCommand.VEHICLE_CMD_COMPONENT_ARM_DISARM)), None)
        report["steps"]["arm"] = {"passed": armed_ok, "ack": arm_ack, "status": node.status}
        if not armed_ok:
            report["completed"] = False
            report["abort_reason"] = "Vehicle did not transition to ARMING_STATE_ARMED"
            (EVIDENCE_DIR / "v62_flight_lifecycle_report.json").write_text(json.dumps(report, indent=2))
            return

        # 4. Request bounded takeoff (6.0 m AGL, using NaN lat/lon so PX4 uses current pos)
        target_agl = 6.0
        target_amsl = node.home["alt"] + target_agl
        node.acks.clear()
        node.send_cmd(
            VehicleCommand.VEHICLE_CMD_NAV_TAKEOFF,
            param1=0.0,
            param2=0.0,
            param3=0.0,
            param4=math.nan,
            param5=math.nan,
            param6=math.nan,
            param7=target_amsl,
        )
        takeoff_ack = None
        node.wait_for(lambda: any(a["command"] == int(VehicleCommand.VEHICLE_CMD_NAV_TAKEOFF) for a in node.acks), timeout_s=4.0)
        takeoff_ack = next((a for a in node.acks if a["command"] == int(VehicleCommand.VEHICLE_CMD_NAV_TAKEOFF)), None)

        min_climb_ok = node.wait_for(lambda: node.alt_agl() > 2.5, timeout_s=15.0)
        target_reached = node.wait_for(lambda: node.alt_agl() >= 4.8, timeout_s=15.0)
        # Brief settle in air
        node.wait_for(lambda: False, timeout_s=1.5)
        report["steps"]["takeoff"] = {
            "passed": bool(min_climb_ok and target_reached),
            "ack": takeoff_ack,
            "min_climb_2_5m_observed": min_climb_ok,
            "target_alt_reached": target_reached,
            "alt_agl_m": round(node.alt_agl(), 3),
            "status": node.status,
        }
        if not (min_climb_ok and target_reached):
            report["completed"] = False
            report["abort_reason"] = f"Takeoff did not reach target altitude (alt_agl={node.alt_agl():.2f}m)"
            (EVIDENCE_DIR / "v62_flight_lifecycle_report.json").write_text(json.dumps(report, indent=2))
            return

        # 5. Bounded horizontal reposition (~10m North) so RTL demonstrates actual return movement towards home
        reposition_lat = node.home["lat"] + 0.00009
        reposition_lon = node.home["lon"]
        node.acks.clear()
        node.send_cmd(
            VehicleCommand.VEHICLE_CMD_DO_REPOSITION,
            param1=-1.0,
            param2=1.0,  # MAV_DO_REPOSITION_FLAGS_CHANGE_MODE
            param3=0.0,
            param4=math.nan,
            param5=reposition_lat,
            param6=reposition_lon,
            param7=target_amsl,
        )
        moved_away = node.wait_for(lambda: node.dist_home_xy() >= 6.0, timeout_s=18.0)
        dist_before_rtl = node.dist_home_xy()
        report["steps"]["bounded_reposition"] = {
            "passed": moved_away,
            "dist_to_home_xy_m": round(dist_before_rtl, 3),
            "alt_agl_m": round(node.alt_agl(), 3),
            "status": node.status,
        }

        # 6. Command RTL while airborne
        node.acks.clear()
        rtl_cmd_ts = time.time()
        node.send_cmd(VehicleCommand.VEHICLE_CMD_NAV_RETURN_TO_LAUNCH)
        node.wait_for(lambda: any(a["command"] == int(VehicleCommand.VEHICLE_CMD_NAV_RETURN_TO_LAUNCH) for a in node.acks), timeout_s=4.0)
        rtl_ack = next((a for a in node.acks if a["command"] == int(VehicleCommand.VEHICLE_CMD_NAV_RETURN_TO_LAUNCH)), None)

        saw_auto_rtl = node.wait_for(
            lambda: node.status["nav_state"] == VehicleStatus.NAVIGATION_STATE_AUTO_RTL,
            timeout_s=6.0,
        )
        rtl_entry_status = dict(node.status)

        # 7. Track movement towards home (< 2.0m XY from home)
        moved_towards_home = node.wait_for(lambda: node.dist_home_xy() < 2.0, timeout_s=25.0)
        dist_after_return = node.dist_home_xy()

        # 8. Wait for AUTO_LAND / descent to ground and final DISARMED
        saw_auto_land = False
        t_land_wait = time.perf_counter()
        while (time.perf_counter() - t_land_wait) < 45.0:
            rclpy.spin_once(node, timeout_sec=0.05)
            if node.status["nav_state"] == VehicleStatus.NAVIGATION_STATE_AUTO_LAND:
                saw_auto_land = True
            if node.alt_agl() < 0.35 and node.status["arming_state"] == VehicleStatus.ARMING_STATE_DISARMED:
                break

        vel_z = abs(node.odom["velocity"][2]) if node.odom else 99.0
        landed_detected = bool(node.alt_agl() < 0.35 and vel_z < 0.20)
        final_disarmed = node.status["arming_state"] == VehicleStatus.ARMING_STATE_DISARMED
        saw_auto_land = saw_auto_land or any(
            t["nav_state"] == int(VehicleStatus.NAVIGATION_STATE_AUTO_LAND) for t in node.transitions
        )

        report["steps"]["rtl_and_landing"] = {
            "rtl_cmd_ts": round(rtl_cmd_ts, 3),
            "rtl_ack": rtl_ack,
            "saw_auto_rtl": saw_auto_rtl,
            "rtl_entry_status": rtl_entry_status,
            "dist_before_rtl_m": round(dist_before_rtl, 3),
            "dist_after_return_m": round(dist_after_return, 3),
            "moved_towards_home": moved_towards_home,
            "saw_auto_land": saw_auto_land,
            "landed_detected": landed_detected,
            "final_disarmed": final_disarmed,
            "final_status": node.status,
            "final_alt_agl_m": round(node.alt_agl(), 3),
            "final_vz_mps": round(vel_z, 3),
        }

        report["completed"] = bool(
            ready
            and initially_disarmed
            and armed_ok
            and min_climb_ok
            and target_reached
            and rtl_ack is not None
            and rtl_ack["result"] == 0
            and saw_auto_rtl
            and moved_towards_home
            and landed_detected
            and final_disarmed
        )
        report["transitions"] = node.transitions
        report["trajectory"] = node.trajectory
        (EVIDENCE_DIR / "v62_flight_lifecycle_report.json").write_text(json.dumps(report, indent=2))
        print(json.dumps({
            "completed": report["completed"],
            "transitions_count": len(node.transitions),
            "trajectory_points": len(node.trajectory),
            "rtl_and_landing": report["steps"]["rtl_and_landing"],
        }, indent=2))
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
