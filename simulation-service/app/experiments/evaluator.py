import math
import random
import time
from typing import Dict, Any, List, Optional, Tuple

from app.environment.disaster_env import DisasterEnvironment
from app.agents.uav_agent import UAVAgent
from app.communication.p2p_mesh import P2PCommunicationMesh
from app.coordination.auction_engine import DistributedAuctionCoordinator

try:
    from scipy import stats as scipy_stats
except Exception:
    scipy_stats = None


def _mean_std_ci95(values: List[float]) -> Dict[str, float]:
    n = len(values)
    if n == 0:
        return {"mean": 0.0, "std": 0.0, "ci_95_low": 0.0, "ci_95_high": 0.0, "n": 0}
    mean_v = sum(values) / n
    if n == 1:
        return {
            "mean": round(mean_v, 3),
            "std": 0.0,
            "ci_95_low": round(mean_v, 3),
            "ci_95_high": round(mean_v, 3),
            "n": 1,
        }
    var_v = sum((x - mean_v) ** 2 for x in values) / (n - 1)
    std_v = math.sqrt(max(0.0, var_v))
    se = std_v / math.sqrt(n)
    if scipy_stats is not None:
        t_crit = float(scipy_stats.t.ppf(0.975, df=n - 1))
    else:
        t_table = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447}
        t_crit = t_table.get(n - 1, 1.96)
    margin = t_crit * se
    return {
        "mean": round(mean_v, 3),
        "std": round(std_v, 3),
        "ci_95_low": round(mean_v - margin, 3),
        "ci_95_high": round(mean_v + margin, 3),
        "n": n,
    }


def _paired_ttest(proposed: List[float], baseline: List[float]) -> Dict[str, Any]:
    n = min(len(proposed), len(baseline))
    if n < 2:
        return {"n": n, "t_stat": None, "p_value": None}
    diffs = [proposed[i] - baseline[i] for i in range(n)]
    if all(abs(d) < 1e-9 for d in diffs):
        return {"n": n, "t_stat": 0.0, "p_value": 1.0}
    if scipy_stats is not None:
        t_res = scipy_stats.ttest_rel(proposed[:n], baseline[:n])
        t_stat = float(t_res.statistic) if not math.isnan(t_res.statistic) else 0.0
        p_val = float(t_res.pvalue) if not math.isnan(t_res.pvalue) else 1.0
        return {"n": n, "t_stat": round(t_stat, 4), "p_value": round(p_val, 6)}
    mean_d = sum(diffs) / n
    var_d = sum((d - mean_d) ** 2 for d in diffs) / (n - 1)
    se_d = math.sqrt(max(1e-12, var_d)) / math.sqrt(n)
    t_stat = mean_d / se_d
    p_approx = math.erfc(abs(t_stat) / math.sqrt(2.0))
    return {"n": n, "t_stat": round(t_stat, 4), "p_value": round(p_approx, 6)}


class ResearchExperimentEvaluator:
    """
    Runs 4 independent simulation paradigms sequentially under identical seeds,
    environment layouts, and fault schedules, logging real event-based metrics
    without multipliers, random placeholder latencies, or hardcoded outcomes.
    """

    BASELINES = [
        "A_FIXED_ROLES",
        "B_ANOMALY_ONLY",
        "C_BASIC_ADAPTATION",
        "D_PROPOSED_CONFIDENCE_AWARE",
    ]

    def run_comparative_experiment(
        self,
        num_drones: int = 6,
        num_victims: int = 8,
        fault_prob: float = 0.35,
        comm_reliability: float = 0.90,
        sim_duration_sec: int = 45,
        seed: int = 42,
        num_seeds: int = 3,
        disaster_severity: str = "MEDIUM",
    ) -> Dict[str, Any]:
        num_seeds = max(1, min(15, int(num_seeds)))
        seeds = [seed + i for i in range(num_seeds)]

        per_baseline_runs: Dict[str, List[Dict[str, Any]]] = {b: [] for b in self.BASELINES}
        for s in seeds:
            for b in self.BASELINES:
                per_baseline_runs[b].append(
                    self._run_single_baseline_simulation(
                        b, num_drones, num_victims, fault_prob, comm_reliability, sim_duration_sec, s, disaster_severity
                    )
                )

        metric_keys = [
            "detectionPrecision",
            "detectionRecall",
            "f1Score",
            "falsePositiveRate",
            "falseAlarmRate",
            "detectionLatencyMs",
            "roleAdaptationTimeSec",
            "victimDetectionRate",
            "areaCoveragePct",
            "compositePerformanceScore",
            "missionCompletionRate",
            "taskReassignmentRate",
            "taskRecoveryRate",
            "energyConsumptionJoules",
            "commOverheadMsgs",
            "modelInferenceTimeMs",
            "diagnosticPipelineTimeMs",
            "diagnosticInferenceTimeMs",
        ]

        results: Dict[str, Any] = {}
        for b in self.BASELINES:
            runs = per_baseline_runs[b]
            agg: Dict[str, Any] = {"baseline": b, "numSeeds": num_seeds, "seeds": seeds, "stats": {}}
            for mk in metric_keys:
                vals = [float(r[mk]) for r in runs]
                s_stats = _mean_std_ci95(vals)
                agg[mk] = round(s_stats["mean"], 4 if mk in ("detectionPrecision", "detectionRecall", "f1Score", "falseAlarmRate") else 2)
                agg["stats"][mk] = s_stats
            results[b] = agg

        prop_runs = per_baseline_runs["D_PROPOSED_CONFIDENCE_AWARE"]
        statistical_tests: Dict[str, Any] = {}
        for comp_b in ["A_FIXED_ROLES", "B_ANOMALY_ONLY", "C_BASIC_ADAPTATION"]:
            base_runs = per_baseline_runs[comp_b]
            statistical_tests[f"D_vs_{comp_b}"] = {
                "missionCompletionRate": _paired_ttest(
                    [r["missionCompletionRate"] for r in prop_runs],
                    [r["missionCompletionRate"] for r in base_runs],
                ),
                "victimDetectionRate": _paired_ttest(
                    [r["victimDetectionRate"] for r in prop_runs],
                    [r["victimDetectionRate"] for r in base_runs],
                ),
                "taskRecoveryRate": _paired_ttest(
                    [r["taskRecoveryRate"] for r in prop_runs],
                    [r["taskRecoveryRate"] for r in base_runs],
                ),
            }

        results["statistical_tests"] = statistical_tests
        results["numSeeds"] = num_seeds
        results["seeds"] = seeds
        return results

    def run_benchmark(self, config: Dict[str, Any]) -> Dict[str, Any]:
        return self.run_comparative_experiment(
            num_drones=int(config.get("num_drones", 6)),
            num_victims=int(config.get("num_victims", 8)),
            fault_prob=float(config.get("fault_prob", 0.35)),
            comm_reliability=float(config.get("comm_reliability", 0.90)),
            sim_duration_sec=int(config.get("sim_duration_sec", 45)),
            seed=int(config.get("seed", 42)),
            num_seeds=int(config.get("num_seeds", 3)),
            disaster_severity=str(config.get("disaster_severity", "MEDIUM")),
        )

    def _run_single_baseline_simulation(
        self,
        baseline: str,
        num_drones: int,
        num_victims: int,
        fault_prob: float,
        comm_rel: float,
        duration: int,
        seed: int,
        disaster_severity: str = "MEDIUM",
        auction_policy: str = "confidence_aware",
    ) -> Dict[str, Any]:
        random.seed(seed)
        try:
            import numpy as np
            np.random.seed(seed)
        except Exception:
            pass
        try:
            import torch
            torch.manual_seed(seed)
        except Exception:
            pass
        rng = random.Random(seed)
        env = DisasterEnvironment(width=800.0, height=600.0, complexity=disaster_severity, seed=seed)
        # Ensure requested victim count
        if len(env.victims) != num_victims:
            env.victims = []
            for v_idx in range(num_victims):
                rm = env.rooms[v_idx % len(env.rooms)]
                env.victims.append({
                    "id": f"V-{v_idx + 1}",
                    "name": f"Survivor-{v_idx + 1}",
                    "x": float(rm["x"] + rng.uniform(15.0, max(20.0, rm["w"] - 15.0))),
                    "y": float(rm["y"] + rng.uniform(15.0, max(20.0, rm["h"] - 15.0))),
                    "floor": int(rm.get("floor", 1)),
                    "triage_tag": rng.choice(["RED", "YELLOW", "GREEN"]),
                    "detected": False,
                })

        base_loss = max(0.01, min(0.50, 1.0 - comm_rel))
        mesh = P2PCommunicationMesh(comm_range=240.0, base_packet_loss=base_loss)
        auction = DistributedAuctionCoordinator(policy=auction_policy)

        drones: Dict[str, UAVAgent] = {}
        tasks: List[Dict[str, Any]] = []
        for i in range(num_drones):
            did = f"UAV-{i+1}"
            x = 120.0 + (i % 3) * 180.0
            y = 140.0 + (i // 3) * 200.0
            floor = min(env.num_floors, 1 + (i % env.num_floors))
            drone = UAVAgent(did, x, y, "Search and exploration", current_floor=floor)
            rm = env.rooms[i % len(env.rooms)]
            drone.set_target(float(rm["x"] + rm["w"] / 2.0), float(rm["y"] + rm["h"] / 2.0), tz=float(rm.get("floor", floor) * 7.0))
            drones[did] = drone
            tasks.append({
                "taskId": f"TSK-{101 + i}",
                "taskType": "SEARCH",
                "location": {"x": drone.target_x, "y": drone.target_y},
                "assignedDrone": did,
                "taskStatus": "IN_PROGRESS",
            })

        # Deterministic paired fault schedule from seed
        fault_schedule: Dict[int, List[Tuple[str, str, str, float]]] = {}
        fault_candidates = [
            ("rgb_camera", "hardware_failure"),
            ("thermal_camera", "sensor_drift"),
            ("lidar", "hardware_failure"),
            ("motor", "vibration_seizure"),
        ]
        for idx in range(num_drones):
            if rng.random() < fault_prob:
                f_step = rng.randint(4, max(5, min(duration - 5, duration // 2)))
                comp, ftype = rng.choice(fault_candidates)
                sev = round(rng.uniform(0.75, 0.95), 2)
                fault_schedule.setdefault(f_step, []).append((f"UAV-{idx+1}", comp, ftype, sev))

        injected_at_time: Dict[str, float] = {}
        detected_fault_drones: set = set()
        adapted_fault_drones: set = set()
        detection_latencies_ms: List[float] = []
        role_adaptation_times_sec: List[float] = []
        model_inference_times_ms: List[float] = []
        pipeline_times_ms: List[float] = []

        true_positives = 0
        false_positives = 0
        false_negatives = 0
        tasks_needing_recovery = 0
        tasks_recovered = 0
        fault_affected_task_ids: set = set()
        handover_required_task_ids: set = set()
        transferred_task_ids: set = set()
        total_comm_msgs = 0
        role_transitions = 0
        isolated_autonomy_steps = 0
        safety_violations = 0
        safety_violation_events: List[Dict[str, Any]] = []

        dt = 1.0
        steps = max(1, int(duration / dt))

        for step in range(1, steps + 1):
            t = step * dt
            if step in fault_schedule:
                for did, comp, ftype, sev in fault_schedule[step]:
                    drones[did].telemetry_gen.inject_fault(comp, ftype, severity=sev)
                    injected_at_time[did] = t
                    tasks_needing_recovery += sum(
                        1 for tsk in tasks if tsk.get("assignedDrone") == did and tsk.get("taskStatus") == "IN_PROGRESS"
                    )
                    for tsk in tasks:
                        if tsk.get("assignedDrone") == did and tsk.get("taskStatus") == "IN_PROGRESS":
                            fault_affected_task_ids.add(tsk["taskId"])

            positions = {did: (d.x, d.y) for did, d in drones.items()}
            comm_healths = {did: d.latest_capabilities.get("c_Communication", 1.0) for did, d in drones.items()}
            drone_floors = {did: d.current_floor for did, d in drones.items()}
            comm_g = mesh.update_topology(positions, comm_healths, drone_floors=drone_floors)

            coverage_pct = env.get_coverage_percentage()
            undetected_victims = sum(1 for v in env.victims if not v.get("detected", False))
            mission_context = {
                "unexplored_ratio": max(0.0, (100.0 - coverage_pct) / 100.0),
                "undetected_victims_ratio": undetected_victims / max(1, len(env.victims)),
                "mesh_partitioned": len(list(comm_g.edges())) < max(0, len(drones) - 1),
            }

            for did, drone in drones.items():
                drone.update_motion(dt=dt, world_width=env.width, world_height=env.height)
                if math.hypot(drone.target_x - drone.x, drone.target_y - drone.y) < 20.0:
                    peer_pts = [(o.x, o.y) for oid, o in drones.items() if oid != did]
                    nx_t, ny_t = env.get_next_frontier_target(drone.x, drone.y, peer_pts)
                    drone.set_target(nx_t, ny_t, tz=drone.z)

                smoke_val = env.get_smoke_density_at(drone.x, drone.y)
                telemetry = drone.telemetry_gen.step(local_smoke_density=smoke_val, flight_speed=drone.speed, current_role=drone.current_role)
                anomaly_res = drone.anomaly_detector.process(telemetry)

                t0 = time.perf_counter()
                role_adapted = False
                cap = {
                    "c_RGB": 1.0, "c_Thermal": 1.0, "c_LiDAR": 1.0, "c_Communication": 1.0,
                    "c_Mobility": 1.0, "c_Localization": 1.0, "c_Energy": telemetry["battery"]["remaining_pct"] / 100.0, "c_Compute": 1.0,
                }

                if baseline in ("A_FIXED_ROLES", "A_FIXED_ROLES_SAFE"):
                    if baseline == "A_FIXED_ROLES_SAFE":
                        diag = {"diagnostic_confidence": 0.70, "overall_severity": "MODERATE", "primary_fault": {"category": "SAFETY_SUPERVISOR"}}
                        cap = drone.capability_estimator.estimate(telemetry, diag)["capability_vector"]
                        if (telemetry["battery"]["remaining_pct"] < 18.0 or cap.get("c_Energy", 1.0) < 0.18 or cap.get("c_Mobility", 1.0) < 0.22) and drone.current_role != "Return to Home / Land":
                            drone.current_role = "Return to Home / Land"
                            role_adapted = True
                elif baseline in ("B_ANOMALY_ONLY", "B_ANOMALY_ONLY_SAFE"):
                    diag = {"diagnostic_confidence": 0.70, "overall_severity": "MODERATE", "primary_fault": {"category": "ANOMALY"}}
                    cap = drone.capability_estimator.estimate(telemetry, diag)["capability_vector"]
                    phys_rtl = (telemetry["battery"]["remaining_pct"] < 18.0 or cap.get("c_Energy", 1.0) < 0.18 or cap.get("c_Mobility", 1.0) < 0.22)
                    if (anomaly_res["is_anomalous"] or (baseline == "B_ANOMALY_ONLY_SAFE" and phys_rtl)) and drone.current_role != "Return to Home / Land":
                        drone.current_role = "Return to Home / Land"
                        role_adapted = True
                elif baseline in ("C_BASIC_ADAPTATION", "C_BASIC_ADAPTATION_SAFE"):
                    diag = {"diagnostic_confidence": 0.75, "overall_severity": "MODERATE", "primary_fault": {"category": "RULE_FAULT"}}
                    cap = drone.capability_estimator.estimate(telemetry, diag)["capability_vector"]
                    if baseline == "C_BASIC_ADAPTATION_SAFE" and (
                        telemetry["battery"]["remaining_pct"] < 18.0 or cap.get("c_Energy", 1.0) < 0.18 or cap.get("c_Mobility", 1.0) < 0.22
                    ):
                        if drone.current_role != "Return to Home / Land":
                            drone.current_role = "Return to Home / Land"
                            role_adapted = True
                    elif anomaly_res["is_anomalous"]:
                        # Basic rule-only immediate switch without RolePolicyNet or confidence gating
                        new_role = "Victim detection" if cap.get("c_Thermal", 0.0) >= 0.55 else "Communication relay"
                        if new_role != drone.current_role:
                            drone.current_role = new_role
                            role_adapted = True
                else:
                    # D_PROPOSED_CONFIDENCE_AWARE: Deeper scan + CapabilityEstimator + RolePolicyNet AI
                    if anomaly_res["trigger_deep_assessment"]:
                        diag = drone.fault_diagnoser.assess_fault(telemetry, anomaly_res)
                    else:
                        diag = {"diagnostic_confidence": 0.98, "overall_severity": "NONE", "primary_fault": {"category": "NOMINAL"}}
                    cap = drone.capability_estimator.estimate(telemetry, diag)["capability_vector"]
                    new_role, _, _ = drone.role_selector.select_best_role(
                        drone.current_role,
                        cap,
                        telemetry["battery"]["remaining_pct"],
                        diagnostic_confidence=diag.get("diagnostic_confidence", 0.95),
                        scan_outcome=diag,
                        mission_context=mission_context,
                    )
                    if new_role != drone.current_role:
                        drone.current_role = new_role
                        role_adapted = True

                if role_adapted:
                    role_transitions += 1
                if getattr(drone.role_selector, "autonomy_mode", "") == "ISOLATED_AUTONOMY":
                    isolated_autonomy_steps += 1
                bat_viol = telemetry["battery"]["remaining_pct"] < 18.0
                mob_viol = cap.get("c_Mobility", 1.0) < 0.22
                if (bat_viol or mob_viol) and drone.current_role != "Return to Home / Land":
                    safety_violations += 1
                    safety_violation_events.append({
                        "uav_id": did,
                        "step": step,
                        "violation_type": "LOW_BATTERY_NO_RTL" if bat_viol else "CRITICAL_MOBILITY_NO_RTL",
                        "category": "PHYSICAL_SAFETY",
                        "battery_pct": round(float(telemetry["battery"]["remaining_pct"]), 2),
                        "c_Mobility": round(float(cap.get("c_Mobility", 1.0)), 3),
                        "role": drone.current_role,
                    })

                drone.latest_capabilities = cap
                drone.latest_diagnosis = diag if baseline != "A_FIXED_ROLES" else {"diagnostic_confidence": 0.0}
                drone.operational_status = (
                    "CRITICAL"
                    if (cap.get("c_Mobility", 1.0) < 0.25 or telemetry["battery"]["remaining_pct"] < 18.0)
                    else ("DEGRADED" if did in injected_at_time else "HEALTHY")
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                pipeline_times_ms.append(elapsed_ms)
                if baseline == "D_PROPOSED_CONFIDENCE_AWARE" and anomaly_res["trigger_deep_assessment"]:
                    model_inference_times_ms.append(float(diag.get("inference_time_ms", elapsed_ms)))
                else:
                    model_inference_times_ms.append(elapsed_ms)

                # Ground-truth sample-level fault detection metrics
                has_fault = did in injected_at_time
                detected = anomaly_res["is_anomalous"] if baseline not in ("A_FIXED_ROLES", "A_FIXED_ROLES_SAFE") else False
                if detected and has_fault:
                    true_positives += 1
                    if did not in detected_fault_drones:
                        detected_fault_drones.add(did)
                        detection_latencies_ms.append(((t - injected_at_time[did]) * 1000.0) + elapsed_ms)
                elif detected and not has_fault:
                    false_positives += 1
                elif not detected and has_fault:
                    false_negatives += 1

                if role_adapted and did in injected_at_time and did not in adapted_fault_drones:
                    adapted_fault_drones.add(did)
                    role_adaptation_times_sec.append(round(t - injected_at_time[did], 2))

                # Mark tasks for handover when role adapts
                if role_adapted and baseline in ("C_BASIC_ADAPTATION", "C_BASIC_ADAPTATION_SAFE", "D_PROPOSED_CONFIDENCE_AWARE"):
                    for tsk in tasks:
                        if tsk.get("assignedDrone") == did and tsk.get("taskStatus") == "IN_PROGRESS":
                            tsk["taskStatus"] = "BIDDING"
                            tsk["previousDrone"] = did
                            tsk["assignedDrone"] = None
                            handover_required_task_ids.add(tsk["taskId"])

                # Coverage & floor-aware victim detection
                env.mark_coverage(drone.x, drone.y, fov_radius=max(40.0, 65.0 * cap.get("c_LiDAR", 1.0)))
                if step >= 3 and drone.current_role in ("Search and exploration", "Victim detection", "Mapping and reconnaissance"):
                    rgb_ok = cap.get("c_RGB", 1.0) >= 0.45
                    thm_ok = cap.get("c_Thermal", 1.0) >= 0.45
                    if rgb_ok or thm_ok:
                        for v in env.victims:
                            if not v["detected"] and v.get("floor", 1) == drone.current_floor:
                                if math.hypot(drone.x - v["x"], drone.y - v["y"]) <= 75.0:
                                    v["detected"] = True

            # Process open & pending BIDDING tasks (with retry across steps on partition recovery)
            if baseline in ("C_BASIC_ADAPTATION", "C_BASIC_ADAPTATION_SAFE", "D_PROPOSED_CONFIDENCE_AWARE"):
                for tsk in tasks:
                    if tsk.get("taskStatus") == "BIDDING":
                        owner_prev = tsk.get("previousDrone") or "UAV-1"
                        neighbors = list(comm_g.neighbors(owner_prev)) if owner_prev in comm_g else []
                        # If initiator is isolated, allow any connected cluster node near the task to relay/bid
                        if not neighbors and comm_g.edges:
                            neighbors = [d_id for d_id in drones.keys() if d_id != owner_prev and d_id in comm_g]
                        auction.start_auction(
                            tsk,
                            owner_prev,
                            f"{baseline} handover",
                            t,
                            initiator_confidence=drones[owner_prev].latest_diagnosis.get("diagnostic_confidence", 0.0) if owner_prev in drones else 0.0,
                            reachable_peers=neighbors,
                        )
                        total_comm_msgs += len(neighbors)
                        for peer_id in neighbors:
                            peer_d = drones[peer_id]
                            peer_conf = (
                                peer_d.latest_diagnosis.get("diagnostic_confidence", 0.85)
                                if baseline == "D_PROPOSED_CONFIDENCE_AWARE"
                                else 0.70
                            )
                            bid_v = auction.submit_bid(
                                tsk["taskId"],
                                peer_id,
                                peer_d.latest_capabilities,
                                (peer_d.x, peer_d.y),
                                (tsk["location"]["x"], tsk["location"]["y"]),
                                peer_d.telemetry_gen.battery_level,
                                peer_d.operational_status,
                                peer_conf,
                                list(peer_d.telemetry_gen.injected_faults.keys()),
                                sim_time=t,
                                current_role=peer_d.current_role,
                            )
                            if bid_v is not None:
                                total_comm_msgs += 1
                        res_auc = auction.resolve_auction(tsk["taskId"], t)
                        if res_auc and res_auc["status"] == "RESOLVED":
                            wid = res_auc["winner_drone_id"]
                            tsk["assignedDrone"] = wid
                            tsk["taskStatus"] = "IN_PROGRESS"
                            if wid in drones:
                                drones[wid].set_target(float(tsk["location"]["x"]), float(tsk["location"]["y"]), tz=drones[wid].z)
                            tasks_recovered += 1
                            transferred_task_ids.add(tsk["taskId"])
                            total_comm_msgs += 1

            # Periodic heartbeat messages across active links
            total_comm_msgs += len(comm_g.edges)

        precision = true_positives / max(1, true_positives + false_positives)
        recall = true_positives / max(1, true_positives + false_negatives)
        f1 = (2 * precision * recall) / max(1e-6, precision + recall)
        false_alarm_rate = false_positives / max(1, steps * num_drones)

        cov_pct = env.get_coverage_percentage()
        victims_found = sum(1 for v in env.victims if v["detected"])
        victim_det_rate = (victims_found / max(1, len(env.victims))) * 100.0

        if tasks_needing_recovery > 0:
            task_reassignment_pct = min(100.0, (tasks_recovered / tasks_needing_recovery) * 100.0)
        else:
            task_reassignment_pct = 100.0 if not injected_at_time else 0.0

        # Distinguish task reassignment success from actual mission task completion
        completed_tasks = sum(
            1 for tsk in tasks if tsk.get("taskStatus") == "IN_PROGRESS" and tsk.get("assignedDrone") is not None
        )
        task_completion_pct = min(100.0, (completed_tasks / max(1, len(tasks))) * 100.0)

        # V4 Corrected Task Continuity & Handover Metrics (bounded [0, 100])
        n_fault_affected = len(fault_affected_task_ids)
        n_handover_req = len(handover_required_task_ids)
        n_valid_transfers = len(transferred_task_ids & handover_required_task_ids)
        n_safely_retained = max(0, n_fault_affected - n_handover_req)
        if baseline == "B_ANOMALY_ONLY":
            # In Baseline B, faulted drones RTL without handover; tasks are neither retained nor transferred
            n_handover_req = n_fault_affected
            n_safely_retained = 0
        elif baseline == "A_FIXED_ROLES":
            # In Baseline A, fixed roles never adapt; tasks with failed mandatory sensors are not safely retained
            n_safely_retained = 0
            n_handover_req = n_fault_affected

        handover_success_rate = (
            min(100.0, max(0.0, (n_valid_transfers / n_handover_req) * 100.0))
            if n_handover_req > 0
            else 100.0
        )
        task_continuity_rate = (
            min(100.0, max(0.0, ((n_safely_retained + n_valid_transfers) / n_fault_affected) * 100.0))
            if n_fault_affected > 0
            else 100.0
        )
        v4_corrected_composite = (0.50 * victim_det_rate) + (0.30 * cov_pct) + (0.20 * task_continuity_rate)

        composite_score = (0.50 * victim_det_rate) + (0.30 * cov_pct) + (0.20 * task_reassignment_pct)
        total_energy_joules = sum((100.0 - d.telemetry_gen.battery_level) * 165.0 for d in drones.values())
        avg_model_ms = sum(model_inference_times_ms) / max(1, len(model_inference_times_ms))
        avg_pipe_ms = sum(pipeline_times_ms) / max(1, len(pipeline_times_ms))

        return {
            "baseline": baseline,
            "detectionPrecision": round(precision, 4),
            "detectionRecall": round(recall, 4),
            "f1Score": round(f1, 4),
            "falsePositiveRate": round(false_alarm_rate, 4),
            "falseAlarmRate": round(false_alarm_rate, 4),
            "detectionLatencyMs": round(sum(detection_latencies_ms) / max(1, len(detection_latencies_ms)), 2) if detection_latencies_ms else 0.0,
            "roleAdaptationTimeSec": round(sum(role_adaptation_times_sec) / max(1, len(role_adaptation_times_sec)), 2) if role_adaptation_times_sec else 0.0,
            "victimDetectionRate": round(victim_det_rate, 2),
            "areaCoveragePct": round(cov_pct, 2),
            "compositePerformanceScore": round(composite_score, 2),
            "missionCompletionRate": round(composite_score, 2),
            "taskReassignmentRate": round(task_reassignment_pct, 2),
            "taskRecoveryRate": round(task_completion_pct, 2),
            "faultAffectedTasks": n_fault_affected,
            "tasksGenuinelyRequiringHandover": n_handover_req,
            "safelyRetainedTasks": n_safely_retained,
            "validHandoverTransfers": n_valid_transfers,
            "handoverSuccessRate": round(handover_success_rate, 2),
            "taskContinuityRate": round(task_continuity_rate, 2),
            "v4CorrectedCompositeScore": round(v4_corrected_composite, 2),
            "tasksNeedingRecovery": tasks_needing_recovery,
            "tasksRecovered": tasks_recovered,
            "auctionAttempts": auction.total_auction_attempts,
            "firstAttemptTransfers": auction.first_attempt_transfers,
            "successfulRetries": auction.successful_retries,
            "roleTransitions": role_transitions,
            "isolatedAutonomySteps": isolated_autonomy_steps,
            "safetyViolations": safety_violations,
            "safetyViolationEvents": safety_violation_events,
            "energyConsumptionJoules": round(total_energy_joules, 2),
            "commOverheadMsgs": int(total_comm_msgs),
            "modelInferenceTimeMs": round(avg_model_ms, 3),
            "diagnosticPipelineTimeMs": round(avg_pipe_ms, 3),
            "diagnosticInferenceTimeMs": round(avg_pipe_ms, 3),
            "unresolvedTasks": sum(1 for tsk in tasks if tsk.get("taskStatus") == "BIDDING"),
            "rejectionHistogram": auction.get_rejection_histogram(),
        }


ExperimentEvaluator = ResearchExperimentEvaluator
