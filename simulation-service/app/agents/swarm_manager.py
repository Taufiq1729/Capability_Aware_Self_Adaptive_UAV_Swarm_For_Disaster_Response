import math
import random
import time
from typing import Dict, Any, List, Optional, Tuple

from app.environment.disaster_env import DisasterEnvironment
from app.agents.uav_agent import UAVAgent
from app.communication.p2p_mesh import P2PCommunicationMesh
from app.coordination.auction_engine import DistributedAuctionCoordinator
from app.coordination.rl_swarm_controller import build_drone_rl_observation

DRONE_NAMES = [
    "UAV-Alpha", "UAV-Beta", "UAV-Gamma", "UAV-Delta",
    "UAV-Epsilon", "UAV-Zeta", "UAV-Eta", "UAV-Theta",
    "UAV-Iota", "UAV-Kappa", "UAV-Lambda", "UAV-Mu"
]

DRONE_COLORS = [
    "#06B6D4", # Alpha: Electric Cyan
    "#10B981", # Beta: Vivid Emerald
    "#F59E0B", # Gamma: Bright Amber
    "#8B5CF6", # Delta: Neon Purple
    "#EC4899", # Epsilon: Radiant Pink
    "#3B82F6", # Zeta: Royal Blue
    "#14B8A6", # Eta: Teal
    "#F97316", # Theta: Vivid Orange
    "#A855F7", # Iota: Bright Violet
    "#84CC16", # Kappa: Lime Green
    "#E11D48", # Lambda: Crimson Rose
    "#0284C7"  # Mu: Sky Blue
]

class SwarmManager:
    """
    Manages decentralized UAV swarm simulation lifecycle,
    coordination events, disaster interactions, and research state.
    """
    def __init__(self, num_drones: int = 6, seed: int = 42, complexity: str = "MEDIUM"):
        self.num_drones = max(3, min(12, num_drones))
        self.seed = seed
        self.complexity = complexity
        self.sim_time = 0.0
        self.step_count = 0
        self.is_running = False
        self.sim_speed = 1.0
        
        self.env = DisasterEnvironment(width=800.0, height=600.0, complexity=complexity, seed=seed)
        self.mesh = P2PCommunicationMesh(comm_range=240.0, base_packet_loss=0.03)
        self.auction_coordinator = DistributedAuctionCoordinator()
        
        self.drones: Dict[str, UAVAgent] = {}
        self.tasks: List[Dict[str, Any]] = []
        self.recent_events: List[Dict[str, Any]] = []
        self._wear_rng = random.Random()
        self.next_wear_step: int = self._wear_rng.randint(12, 24)
        self.total_comm_msgs: int = 0
        self.fault_injected_times: Dict[str, float] = {}
        self.detection_latencies_ms: List[float] = []
        self.role_adaptation_times_sec: List[float] = []
        self.tasks_needing_recovery: int = 0
        self.tasks_recovered: int = 0
        
        self.initialize_swarm()
        self.initialize_tasks()

        # Compute initial topology so topology snapshot is immediately populated on startup
        positions = {did: (d.x, d.y) for did, d in self.drones.items()}
        comm_healths = {did: 1.0 for did in self.drones.keys()}
        drone_floors = {did: d.current_floor for did, d in self.drones.items()}
        self.mesh.update_topology(positions, comm_healths, drone_floors=drone_floors)

    def initialize_swarm(self):
        """
        Initializes swarm nodes.
        CRITICAL REQUIREMENT: At start, ALL drones work on SEARCHING!
        Battery of all drones reduces at the exact same uniform rate at start.
        """
        self.drones.clear()
        
        # Spread initial nodes neatly across the south staging courtyard so drones & labels never overlap
        floor_positions = [
            (110.0, 520.0, 1),
            (225.0, 520.0, 1),
            (340.0, 520.0, 1),
            (460.0, 520.0, 2),
            (575.0, 520.0, 2),
            (685.0, 520.0, 2),
            (165.0, 475.0, 3),
            (280.0, 475.0, 3),
            (400.0, 475.0, 1),
            (520.0, 475.0, 2),
            (635.0, 475.0, 3),
            (725.0, 475.0, 3)
        ]

        for i in range(self.num_drones):
            did = DRONE_NAMES[i % len(DRONE_NAMES)]
            color = DRONE_COLORS[i % len(DRONE_COLORS)]
            pos = floor_positions[i % len(floor_positions)]
            x, y, raw_floor = pos
            floor = min(raw_floor, self.env.num_floors)
            
            # ALL drones initialize in SEARCH role!
            initial_role = "Search and exploration"
            
            drone = UAVAgent(
                drone_id=did,
                init_x=x,
                init_y=y,
                initial_role=initial_role,
                assigned_color=color,
                current_floor=floor
            )

            # Assign distinct independent rectangular grid sweep + room waypoints per drone index
            # Divides map into 6 independent non-overlapping sectors covering [95..705] x [95..505]
            col_idx = i % 3
            row_idx = (i // 3) % 2
            sx0 = 95.0 + col_idx * 205.0
            sx1 = min(705.0, sx0 + 195.0)
            sy0 = 95.0 + row_idx * 205.0
            sy1 = min(505.0, sy0 + 195.0)
            mid_x = (sx0 + sx1) * 0.5
            mid_y = (sy0 + sy1) * 0.5
            z_alt = float(floor * 6.5)

            drone.sector_bounds = (sx0, sy0, sx1, sy1)
            patrol = [
                {"x": sx0 + 25.0, "y": sy0 + 25.0, "z": z_alt},
                {"x": sx1 - 25.0, "y": sy0 + 25.0, "z": z_alt},
                {"x": sx1 - 25.0, "y": mid_y, "z": z_alt},
                {"x": sx0 + 25.0, "y": mid_y, "z": z_alt},
                {"x": sx0 + 25.0, "y": sy1 - 25.0, "z": z_alt},
                {"x": sx1 - 25.0, "y": sy1 - 25.0, "z": z_alt},
            ]
            # Also include nearest unassigned room sweep inside this drone's zone
            if len(self.env.rooms) > 0:
                rm = self.env.rooms[i % len(self.env.rooms)]
                patrol.append({
                    "x": max(95.0, min(705.0, float(rm["x"] + rm["w"] * 0.5))),
                    "y": max(95.0, min(505.0, float(rm["y"] + rm["h"] * 0.5))),
                    "z": float(rm.get("floor", floor) * 6.5),
                })
            drone.set_patrol_route(patrol)

            self.drones[did] = drone

    def initialize_tasks(self):
        """
        Generates initial search tasks across building rooms.
        Every drone starts with a search task, ensuring uniform battery consumption at start.
        """
        self.tasks.clear()
        
        for idx, (did, drone) in enumerate(self.drones.items()):
            # Find closest room to drone
            room = self.env.rooms[idx % len(self.env.rooms)]
            task_type = "SEARCH"
            
            tsk = {
                "taskId": f"TSK-{101 + idx}",
                "title": f"Floor {room['floor']} {room['name']} Autonomous Search",
                "taskType": task_type,
                "location": {"x": float(room["x"] + room["w"] / 2.0), "y": float(room["y"] + room["h"] / 2.0)},
                "assignedDrone": did,
                "previousDrone": None,
                "acquiredFrom": None,
                "handoverReason": None,
                "handoverConfidence": None,
                "handoverTimestamp": None,
                "taskStatus": "IN_PROGRESS",
                "priority": 8 + (idx % 3),
                "assignedBasedOnHealth": {
                    "healthStatus": "HEALTHY",
                    "confidence": 0.98,
                    "reason": "Nominal sensor baseline; active search deployment"
                },
                "handoverHistory": []
            }
            self.tasks.append(tsk)
            drone.assigned_tasks = [tsk["taskId"]]

    def reset(self, num_drones: Optional[int] = None, seed: Optional[int] = None, complexity: Optional[str] = None):
        if seed is not None:
            self.seed = seed
        if num_drones is not None:
            self.num_drones = max(3, min(12, num_drones))
        if complexity is not None:
            self.complexity = complexity
            
        self.sim_time = 0.0
        self.step_count = 0
        self.env.reset(self.seed, self.complexity)
        self.initialize_swarm()
        self.initialize_tasks()

        # Compute initial topology so topology snapshot is immediately populated on startup
        positions = {did: (d.x, d.y) for did, d in self.drones.items()}
        comm_healths = {did: 1.0 for did in self.drones.keys()}
        drone_floors = {did: d.current_floor for did, d in self.drones.items()}
        self.mesh.update_topology(positions, comm_healths, drone_floors=drone_floors)
        self.recent_events.clear()
        self.next_wear_step = self._wear_rng.randint(12, 24)
        self.total_comm_msgs = 0
        self.fault_injected_times.clear()
        self.detection_latencies_ms.clear()
        self.role_adaptation_times_sec.clear()
        self.tasks_needing_recovery = 0
        self.tasks_recovered = 0

    def inject_fault(self, drone_id: str, component: str, fault_type: str, severity: float = 0.8, gradual: bool = False) -> Dict[str, Any]:
        drone = self.drones.get(drone_id)
        if not drone:
            return {"success": False, "error": f"Drone {drone_id} not found"}

        drone.telemetry_gen.inject_fault(component, fault_type, severity, gradual)
        self.fault_injected_times[drone_id] = self.sim_time
        event = {
            "eventType": "FAULT_INJECTED",
            "droneId": drone_id,
            "component": component,
            "faultType": fault_type,
            "severity": severity,
            "gradual": gradual,
            "timestamp": self.sim_time,
            "message": f"Injected {fault_type} on {component} of {drone_id}"
        }
        self.recent_events.append(event)
        return {"success": True, "event": event}

    def clear_fault(self, drone_id: str, component: Optional[str] = None):
        drone = self.drones.get(drone_id)
        if drone:
            drone.telemetry_gen.clear_fault(component)
            if not drone.telemetry_gen.injected_faults:
                drone.status_latched = None

    def set_environment_params(self, dust_level: Optional[float] = None, comm_range: Optional[float] = None):
        if dust_level is not None:
            self.env.global_dust_level = max(0.0, min(1.0, dust_level))
        if comm_range is not None:
            self.mesh.comm_range = max(60.0, min(600.0, comm_range))

    def step(self, dt: float = 1.0) -> Dict[str, Any]:
        """
        Executes one full simulation time step.
        """
        self.step_count += 1
        self.sim_time += dt
        prev_event_count = len(self.recent_events)
        
        # 1. Update motion and step edge intelligence for each drone
        drone_states = []
        positions = {}
        comm_healths = {}
        drone_floors = {}

        all_victims_found = len(self.env.victims) > 0 and all(v.get("detected", False) for v in self.env.victims)
        coverage_pct = self.env.get_coverage_percentage()
        drone_list = list(self.drones.keys())
        undetected_victims = sum(1 for v in self.env.victims if not v.get("detected", False))
        mission_context = {
            "unexplored_ratio": max(0.0, (100.0 - coverage_pct) / 100.0),
            "undetected_victims_ratio": undetected_victims / max(1, len(self.env.victims)),
            "mesh_partitioned": len(list(self.mesh.graph.edges())) < max(0, len(self.drones) - 1),
        }

        # Pick at most ONE random eligible drone at random intervals (not sequential Alpha->Beta->Gamma)
        selected_wear_id = None
        if self.step_count >= self.next_wear_step:
            eligible_ids = [
                d_id for d_id, dr in self.drones.items()
                if not dr.telemetry_gen.injected_faults
                and dr.current_role in ("Search and exploration", "Victim detection")
            ]
            if eligible_ids:
                selected_wear_id = self._wear_rng.choice(eligible_ids)
            self.next_wear_step = self.step_count + self._wear_rng.randint(14, 32)

        for d_idx, (did, drone) in enumerate(self.drones.items()):
            # Local smoke density at drone location
            smoke_val = self.env.get_smoke_density_at(drone.x, drone.y)

            # Recall only after all victims are found AND building sweep coverage >= 88%
            if all_victims_found and coverage_pct >= 88.0 and drone.current_role != "Return to Home / Land":
                drone.current_role = "Return to Home / Land"
                drone.adaptation_reason = "Sweep & triage complete (>88% coverage): Returning to staging pad."
            elif drone.current_role in ["Search and exploration", "Victim detection", "Mapping and reconnaissance"]:
                # Once current waypoint is reached (or peer target overlaps), claim next unexplored cell far from peers
                dist_to_target = math.hypot(drone.target_x - drone.x, drone.target_y - drone.y)
                peer_pts = [
                    (other.target_x, other.target_y)
                    for oid, other in self.drones.items()
                    if oid != did
                ] + [
                    (other.x, other.y)
                    for oid, other in self.drones.items()
                    if oid != did
                ]
                too_close_to_peer_target = any(
                    math.hypot(drone.target_x - px, drone.target_y - py) < 75.0
                    for px, py in peer_pts[:max(0, len(self.drones) - 1)]
                )
                if (dist_to_target <= 18.0 or too_close_to_peer_target) and self.step_count >= 14:
                    nx_t, ny_t = self.env.get_next_frontier_target(
                        drone.x,
                        drone.y,
                        peer_pts,
                        getattr(drone, "sector_bounds", None),
                    )
                    drone.set_target(nx_t, ny_t, tz=drone.z)

            # Stochastic autonomous disaster wear on the randomly chosen drone
            if did == selected_wear_id:
                comp, ftype = self._wear_rng.choice([
                    ("rgb_camera", "hardware_failure"),
                    ("thermal_camera", "sensor_drift"),
                    ("lidar", "hardware_failure"),
                    ("comm_radio", "packet_corruption"),
                    ("motor", "vibration_seizure"),
                ])
                sev = round(self._wear_rng.uniform(0.78, 0.96), 2)
                drone.telemetry_gen.inject_fault(comp, ftype, severity=sev, gradual=False)
                self.fault_injected_times[did] = self.sim_time
                self.recent_events.append({
                    "eventType": "AUTONOMOUS_FAULT_DETECTED",
                    "droneId": did,
                    "component": comp,
                    "faultType": ftype,
                    "timestamp": round(self.sim_time, 1),
                    "message": f"Autonomous wear: {did} experienced {ftype} on {comp} during disaster sweep."
                })
            
            # Build local 18D RL observation and update motion with MAPPO policy steering
            peer_positions = [(other.x, other.y) for oid, other in self.drones.items() if oid != did]
            if self.env.smoke_zones:
                sz = min(self.env.smoke_zones, key=lambda z: math.hypot(z["x"] - drone.x, z["y"] - drone.y))
                hotspot_xy = (float(sz["x"]), float(sz["y"]))
            else:
                hotspot_xy = (drone.target_x, drone.target_y)
            if peer_positions:
                relay_xy = (
                    sum(p[0] for p in peer_positions) / len(peer_positions),
                    sum(p[1] for p in peer_positions) / len(peer_positions),
                )
            else:
                relay_xy = (drone.x, drone.y)
            rl_obs = build_drone_rl_observation(
                x=drone.x,
                y=drone.y,
                floor=drone.current_floor,
                role=drone.current_role,
                frontier_xy=(drone.target_x, drone.target_y),
                peer_positions=peer_positions,
                smoke_density=smoke_val,
                hotspot_xy=hotspot_xy,
                relay_xy=relay_xy,
                width=self.env.width,
                height=self.env.height,
            )

            # Physical motion + peer separation dispersion so drones maintain clear spacing
            drone.update_motion(dt=dt, world_width=self.env.width, world_height=self.env.height, rl_obs=rl_obs)
            for oid, other in self.drones.items():
                if oid == did:
                    continue
                sep_dx = drone.x - other.x
                sep_dy = drone.y - other.y
                sep_dist = math.hypot(sep_dx, sep_dy)
                if 0.01 < sep_dist < 85.0:
                    push = ((85.0 - sep_dist) / 85.0) * 14.0
                    drone.x = max(85.0, min(self.env.width - 85.0, drone.x + (sep_dx / sep_dist) * push))
                    drone.y = max(85.0, min(self.env.height - 85.0, drone.y + (sep_dy / sep_dist) * push))
            
            # Local edge intelligence pipeline (Stages 1-5)
            # Battery consumption is strictly determined by drone.current_role
            state = drone.step_edge_intelligence(local_smoke_density=smoke_val, mission_context=mission_context)
            drone_states.append(state)
            if state.get("anomaly", {}).get("is_anomalous") and did in self.fault_injected_times:
                inj_t = self.fault_injected_times.pop(did)
                inf_ms = float(state.get("diagnosis", {}).get("inference_time_ms", 0.5))
                self.detection_latencies_ms.append(round((self.sim_time - inj_t) * 1000.0 + inf_ms, 2))
            
            positions[did] = (drone.x, drone.y)
            comm_healths[did] = drone.latest_capabilities.get("c_Communication", 1.0)
            drone_floors[did] = drone.current_floor

            # Sensor coverage marking & victim detection only during active flight (dt > 0)
            if dt > 0.0:
                drone_fov = 82.0 * drone.latest_capabilities.get("c_LiDAR", 1.0)
                self.env.mark_coverage(drone.x, drone.y, fov_radius=max(48.0, drone_fov))

                # Check for victim detection in FOV & Automated START Triage
                if self.step_count >= 3:
                    for victim in self.env.victims:
                        if not victim["detected"]:
                            dist = math.hypot(drone.x - victim["x"], drone.y - victim["y"])
                            # Check sensory capability
                            rgb_cap = drone.latest_capabilities.get("c_RGB", 1.0)
                            thm_cap = drone.latest_capabilities.get("c_Thermal", 1.0)
                            
                            if dist <= 45.0 and (rgb_cap >= 0.50 or thm_cap >= 0.55):
                                victim["detected"] = True
                                victim["detected_by"] = did
                                victim["detected_at_step"] = self.step_count
                                victim["detection_modality"] = "THERMAL_FLIR" if thm_cap > rgb_cap else "RGB_VISION"
                                victim["triage_step"] = self.step_count
                                
                                t_tag = victim.get("triage_tag", "RED")
                                self.recent_events.append({
                                    "eventType": "VICTIM_LOCATED",
                                    "victimId": victim["id"],
                                    "droneId": did,
                                    "triageTag": t_tag,
                                    "vitalSummary": f"Temp {victim.get('vital_temp_c', 37.0)}°C, Pulse {victim.get('pulse_bpm', 80)} BPM",
                                    "location": {"x": victim["x"], "y": victim["y"], "floor": victim["floor"]},
                                    "modality": victim["detection_modality"],
                                    "timestamp": round(self.sim_time, 1)
                                })

                                # Automated Emergency First-Aid / Radio Beacon Drop for Immediate (RED/YELLOW) Survivors
                                if t_tag in ["RED", "YELLOW"] and victim.get("payload_status") != "DELIVERED":
                                    mob_cap = drone.latest_capabilities.get("c_Mobility", 1.0)
                                    if mob_cap >= 0.35:
                                        victim["payload_status"] = "DELIVERED"
                                        victim["payload_delivered_by"] = did
                                        victim["payload_delivered_at_step"] = self.step_count
                                        self.recent_events.append({
                                            "eventType": "EMERGENCY_PAYLOAD_DELIVERED",
                                            "victimId": victim["id"],
                                            "droneId": did,
                                            "triageTag": t_tag,
                                            "location": {"x": victim["x"], "y": victim["y"], "floor": victim["floor"]},
                                            "message": f"UAV {did} deployed emergency medical beacon kit to {t_tag} survivor ({victim['name']}).",
                                            "timestamp": round(self.sim_time, 1)
                                        })

            # 2. Check for Role Adaptation & Task Reassignment Need
            if state["role_changed"]:
                if did in self.fault_injected_times:
                    self.role_adaptation_times_sec.append(round(self.sim_time - self.fault_injected_times[did], 2))
                prev_role = state["previous_role"]
                new_role = state["current_role"]
                event = {
                    "eventType": "ROLE_CHANGED",
                    "droneId": did,
                    "previousRole": prev_role,
                    "newRole": new_role,
                    "reason": state["adaptation_reason"],
                    "timestamp": round(self.sim_time, 1)
                }
                self.recent_events.append(event)

                # Autonomous Stairwell Mesh Self-Healing:
                # If role adapted to Communication Relay, dispatch drone to the central vertical architectural stairwell
                if "relay" in new_role.lower():
                    drone.set_target(390.0, 310.0, tz=18.0)
                    self.recent_events.append({
                        "eventType": "AUTONOMOUS_MESH_RELAY_DISPATCH",
                        "droneId": did,
                        "target": "Central Stairwell Vertical RF Anchor (390, 310)",
                        "reason": "Relocating to stairwell line-of-sight duct to heal 3D floor network partition.",
                        "timestamp": round(self.sim_time, 1)
                    })

                # Check if this drone held tasks requiring capabilities it no longer possesses
                for task in self.tasks:
                    if task.get("assignedDrone") == did and task.get("taskStatus") == "IN_PROGRESS":
                        auction = self.auction_coordinator.start_auction(
                            task=task,
                            initiating_drone_id=did,
                            reason=f"Primary sensor degraded ({state['diagnosis']['primary_fault']['category']}). Role autonomously adapted from '{prev_role}' to '{new_role}'.",
                            sim_time=self.sim_time,
                            initiator_health_status=state["operational_status"],
                            initiator_fault=state["diagnosis"]["primary_fault"]["category"],
                            initiator_confidence=state["diagnosis"]["diagnostic_confidence"]
                        )
                        task["taskStatus"] = "BIDDING"
                        task["previousDrone"] = did
                        task["assignedDrone"] = None
                        self.tasks_needing_recovery += 1
                        self.total_comm_msgs += len(list(self.mesh.graph.neighbors(did))) if did in self.mesh.graph else 0
                        self.recent_events.append({
                            "eventType": "TASK_REASSIGNMENT_REQUESTED",
                            "taskId": task["taskId"],
                            "initiatingDrone": did,
                            "reason": auction["reason"],
                            "timestamp": round(self.sim_time, 1)
                        })

        # 3. Update P2P Communication Mesh Topology using NetworkX (Stage 6) with 3D Floor Attenuation
        comm_graph = self.mesh.update_topology(positions, comm_healths, drone_floors=drone_floors)
        topology_snapshot = self.mesh.get_topology_snapshot()
        if dt > 0.0:
            self.total_comm_msgs += len(comm_graph.edges)

        # 4. Process Simulated Decentralized Task Auctions with Connected Peers (Stage 7)
        for task_id, auction in list(self.auction_coordinator.active_auctions.items()):
            if auction["status"] == "UNRESOLVED" and self.step_count % 2 == 0:
                task_obj = next((t for t in self.tasks if t["taskId"] == task_id), None)
                if task_obj and task_obj.get("taskStatus") == "BIDDING":
                    auction = self.auction_coordinator.start_auction(
                        task=task_obj,
                        initiating_drone_id=auction["initiating_drone_id"],
                        reason=auction["reason"],
                        sim_time=self.sim_time,
                        initiator_health_status=auction.get("initiator_health_status", "DEGRADED"),
                        initiator_fault=auction.get("initiator_fault", "Hardware Degradation"),
                        initiator_confidence=auction.get("initiator_confidence", 0.0),
                    )
            if auction["status"] == "OPEN":
                initiator = auction["initiating_drone_id"]
                reachable_peers = list(comm_graph.neighbors(initiator)) if initiator in comm_graph else []
                
                for peer_id in reachable_peers:
                    peer_drone = self.drones[peer_id]
                    bid_val = self.auction_coordinator.submit_bid(
                        task_id=task_id,
                        drone_id=peer_id,
                        drone_cap=peer_drone.latest_capabilities,
                        drone_pos=(peer_drone.x, peer_drone.y),
                        task_loc=(auction["task"]["location"]["x"], auction["task"]["location"]["y"]),
                        battery_pct=peer_drone.telemetry_gen.battery_level,
                        health_status=peer_drone.operational_status,
                        diagnostic_confidence=peer_drone.latest_diagnosis.get("diagnostic_confidence", 0.98),
                        active_faults=list(peer_drone.telemetry_gen.injected_faults.keys())
                    )
                    if bid_val is not None:
                        self.total_comm_msgs += 1
                        self.recent_events.append({
                            "eventType": "BID_SUBMITTED",
                            "taskId": task_id,
                            "droneId": peer_id,
                            "bidScore": bid_val,
                            "healthStatus": peer_drone.operational_status,
                            "diagnosticConfidence": peer_drone.latest_diagnosis.get("diagnostic_confidence", 0.98),
                            "timestamp": round(self.sim_time, 1)
                        })

                # Resolve auction
                resolved_auction = self.auction_coordinator.resolve_auction(task_id, self.sim_time)
                if resolved_auction and resolved_auction["status"] == "RESOLVED":
                    self.tasks_recovered += 1
                    self.total_comm_msgs += 1
                    winner_id = resolved_auction["winner_drone_id"]
                    winner_drone = self.drones[winner_id]
                    initiator_id = resolved_auction["initiating_drone_id"]
                    initiator_drone = self.drones.get(initiator_id)
                    winner_bid = resolved_auction["bids"][winner_id]

                    # 1. Update task assignment & lineage
                    for t in self.tasks:
                        if t["taskId"] == task_id:
                            t["assignedDrone"] = winner_id
                            t["previousDrone"] = initiator_id
                            t["acquiredFrom"] = initiator_id
                            t["handoverReason"] = f"Acquired from {initiator_id} due to {resolved_auction.get('initiator_fault')} (Diag Conf: {round(resolved_auction.get('initiator_confidence', 0.95)*100)}%)"
                            t["handoverTimestamp"] = round(self.sim_time, 1)
                            t["taskStatus"] = "IN_PROGRESS"
                            t["assignedBasedOnHealth"] = {
                                "healthStatus": winner_drone.operational_status,
                                "confidence": winner_bid.get("diagnostic_confidence", 0.98),
                                "winningBidScore": winner_bid["score"],
                                "reason": f"Highest healthy bid ({winner_bid['score']}) based on intact sensor payload"
                            }
                            if "handoverHistory" not in t:
                                t["handoverHistory"] = []
                            t["handoverHistory"].append({
                                "fromDrone": initiator_id,
                                "toDrone": winner_id,
                                "reason": t["handoverReason"],
                                "initiatorHealth": resolved_auction.get("initiator_health_status", "DEGRADED"),
                                "winnerHealth": winner_drone.operational_status,
                                "bidScore": winner_bid["score"],
                                "timestamp": round(self.sim_time, 1)
                            })
                            
                            if task_id not in winner_drone.assigned_tasks:
                                winner_drone.assigned_tasks.append(task_id)
                            if initiator_drone and task_id in initiator_drone.assigned_tasks:
                                initiator_drone.assigned_tasks.remove(task_id)
                            winner_drone.set_target(t["location"]["x"], t["location"]["y"])
                            break

                    # 2. Failing drone receives alternative low-power Communication Relay task
                    if initiator_drone and initiator_drone.current_role == "Communication relay":
                        relay_task_id = f"TSK-RELAY-{initiator_id}"
                        existing_relay = next((t for t in self.tasks if t["taskId"] == relay_task_id), None)
                        if not existing_relay:
                            # Position relay drone at midpoint of swarm using NetworkX graph centroid
                            centroid_x = sum(d.x for d in self.drones.values()) / max(1, len(self.drones))
                            centroid_y = sum(d.y for d in self.drones.values()) / max(1, len(self.drones))
                            
                            new_relay_task = {
                                "taskId": relay_task_id,
                                "title": f"Dynamic Mesh Relay Link ({initiator_id})",
                                "taskType": "COMMUNICATION_RELAY",
                                "location": {"x": round(centroid_x, 1), "y": round(centroid_y, 1)},
                                "assignedDrone": initiator_id,
                                "previousDrone": None,
                                "acquiredFrom": None,
                                "handoverReason": f"Autonomously assigned alternative Relay role following {resolved_auction.get('initiator_fault')}",
                                "handoverConfidence": resolved_auction.get("initiator_confidence", 0.95),
                                "handoverTimestamp": round(self.sim_time, 1),
                                "taskStatus": "IN_PROGRESS",
                                "priority": 9,
                                "assignedBasedOnHealth": {
                                    "healthStatus": initiator_drone.operational_status,
                                    "confidence": resolved_auction.get("initiator_confidence", 0.95),
                                    "reason": "Radio intact; powers down cameras for eco-hover (draws only 0.10% battery/step)"
                                },
                                "handoverHistory": []
                            }
                            self.tasks.append(new_relay_task)
                            initiator_drone.assigned_tasks = [relay_task_id]
                            initiator_drone.set_target(centroid_x, centroid_y)
                    elif initiator_drone and not initiator_drone.assigned_tasks and initiator_drone.current_role != "Return to Home / Land":
                        alt_type = "VICTIM_DETECTION" if initiator_drone.current_role == "Victim detection" else "MAPPING"
                        alt_id = f"TSK-ALT-{initiator_id}-{self.step_count}"
                        self.tasks.append({
                            "taskId": alt_id,
                            "title": f"Adapted {initiator_drone.current_role} ({initiator_id})",
                            "taskType": alt_type,
                            "location": {"x": round(initiator_drone.target_x, 1), "y": round(initiator_drone.target_y, 1)},
                            "assignedDrone": initiator_id,
                            "previousDrone": None,
                            "acquiredFrom": None,
                            "handoverReason": f"RolePolicyNet adapted to {initiator_drone.current_role}",
                            "handoverConfidence": resolved_auction.get("initiator_confidence", 0.95),
                            "handoverTimestamp": round(self.sim_time, 1),
                            "taskStatus": "IN_PROGRESS",
                            "priority": 8,
                            "assignedBasedOnHealth": {
                                "healthStatus": initiator_drone.operational_status,
                                "confidence": resolved_auction.get("initiator_confidence", 0.95),
                                "reason": f"Surviving sensors support {initiator_drone.current_role}"
                            },
                            "handoverHistory": []
                        })
                        initiator_drone.assigned_tasks = [alt_id]

                    self.recent_events.append({
                        "eventType": "TASK_REASSIGNED",
                        "taskId": task_id,
                        "fromDrone": initiator_id,
                        "awardedTo": winner_id,
                        "winningScore": winner_bid["score"],
                        "timestamp": round(self.sim_time, 1)
                    })

        # Return full simulation state snapshot
        detailed_states = {d["drone_id"]: d for d in drone_states}
        
        return {
            "step": self.step_count,
            "sim_time": round(self.sim_time, 1),
            "is_running": self.is_running,
            "coverage_percent": self.env.get_coverage_percentage(),
            "victims_detected": len([v for v in self.env.victims if v["detected"]]),
            "total_victims": len(self.env.victims),
            "drones": [d.to_dict() for d in self.drones.values()],
            "environment": self.env.to_dict(),
            "topology": topology_snapshot,
            "tasks": self.tasks,
            "step_events": self.recent_events[prev_event_count:],
            "recent_events": list(reversed(self.recent_events[-15:])),
            "detailed_drone_states": detailed_states,
            "live_metrics": self.get_live_run_metrics(),
        }

    def get_live_run_metrics(self) -> Dict[str, Any]:
        """Returns real measured metrics accumulated from the current live simulation run."""
        total_v = max(1, len(self.env.victims))
        det_v = sum(1 for v in self.env.victims if v.get("detected"))
        victim_det_rate = (det_v / total_v) * 100.0
        cov_pct = self.env.get_coverage_percentage()
        if self.tasks_needing_recovery > 0:
            task_rec_pct = min(100.0, (self.tasks_recovered / self.tasks_needing_recovery) * 100.0)
        else:
            task_rec_pct = 100.0
        mission_comp = (0.50 * victim_det_rate) + (0.30 * cov_pct) + (0.20 * task_rec_pct)
        energy_j = sum((100.0 - d.telemetry_gen.battery_level) * 165.0 for d in self.drones.values())
        avg_lat_ms = (
            sum(self.detection_latencies_ms) / len(self.detection_latencies_ms)
            if self.detection_latencies_ms
            else 0.0
        )
        avg_adapt_sec = (
            sum(self.role_adaptation_times_sec) / len(self.role_adaptation_times_sec)
            if self.role_adaptation_times_sec
            else 0.0
        )
        return {
            "baseline": "LIVE_SIMULATION_RUN",
            "seed": self.seed,
            "complexity": self.complexity,
            "numDrones": self.num_drones,
            "step": self.step_count,
            "simTime": round(self.sim_time, 1),
            "victimsDetected": det_v,
            "totalVictims": len(self.env.victims),
            "victimDetectionRate": round(victim_det_rate, 2),
            "areaCoveragePct": round(cov_pct, 2),
            "taskRecoveryRate": round(task_rec_pct, 2),
            "missionCompletionRate": round(mission_comp, 2),
            "detectionLatencyMs": round(avg_lat_ms, 2),
            "roleAdaptationTimeSec": round(avg_adapt_sec, 2),
            "energyConsumptionJoules": round(energy_j, 2),
            "commOverheadMsgs": int(self.total_comm_msgs),
        }
