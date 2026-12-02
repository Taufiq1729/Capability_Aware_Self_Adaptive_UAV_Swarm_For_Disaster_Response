import math
import uuid
from typing import Dict, Any, List, Optional, Tuple

REJECTION_REASONS = (
    "NO_REACHABLE_PEERS",
    "LOW_BATTERY",
    "INSUFFICIENT_MOBILITY",
    "FAILED_REQUIRED_COMPONENT",
    "INSUFFICIENT_CAPABILITY",
    "LOW_DIAGNOSTIC_CONFIDENCE",
    "CRITICAL_HEALTH_STATE",
    "DUPLICATE_TASK_OWNERSHIP",
    "AUCTION_TIMEOUT",
    "NO_VALID_BIDS",
)


class DistributedAuctionCoordinator:
    """
    Stage 7: Simulated Decentralized Task Reallocation via Local Auctions.
    Note: Implemented as a shared in-memory coordinator that simulates peer-to-peer
    local auctions constrained by the NetworkX communication topology.

    Separates:
      A. Hard safety eligibility (battery, mobility, non-CRITICAL, required sensors, confidence >= 0.50)
      B. Soft confidence-aware bid ranking among eligible peers

    Enforces atomic task ownership (never two simultaneous owners), duplicate-bid protection,
    bid deadlines, timeout/retry recovery, and full rejection-reason instrumentation.
    """

    def __init__(self, auction_timeout_sec: float = 3.0, min_bid_confidence: float = 0.50, policy: str = "confidence_aware"):
        self.active_auctions: Dict[str, Dict[str, Any]] = {}
        self.reallocation_events: List[Dict[str, Any]] = []
        self.task_owners: Dict[str, str] = {}
        self.auction_timeout_sec = auction_timeout_sec
        self.min_bid_confidence = min_bid_confidence
        self.policy = policy
        self.rejection_histogram: Dict[str, int] = {r: 0 for r in REJECTION_REASONS}
        self.abandoned_task_traces: List[Dict[str, Any]] = []
        self.total_auction_attempts: int = 0
        self.first_attempt_transfers: int = 0
        self.successful_retries: int = 0

    def _record_rejection(self, auction: Dict[str, Any], drone_id: str, reason: str, details: Dict[str, Any]) -> None:
        if reason not in self.rejection_histogram:
            self.rejection_histogram[reason] = 0
        self.rejection_histogram[reason] += 1
        auction.setdefault("rejections", {})[drone_id] = {"reason": reason, **details}

    def start_auction(
        self,
        task: Dict[str, Any],
        initiating_drone_id: str,
        reason: str,
        sim_time: float,
        initiator_health_status: str = "DEGRADED",
        initiator_fault: str = "Hardware Degradation",
        initiator_confidence: Optional[float] = None,
        reachable_peers: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        task_id = task["taskId"]
        existing = self.active_auctions.get(task_id)
        if existing and existing.get("status") == "OPEN" and sim_time <= existing.get("bid_deadline", sim_time):
            return existing

        # Release stale ownership by initiator when surrendering task
        if self.task_owners.get(task_id) == initiating_drone_id:
            self.task_owners.pop(task_id, None)

        auction_id = f"AUC-{task_id}-{uuid.uuid4().hex[:6]}"
        conf_val = round(float(initiator_confidence), 3) if initiator_confidence is not None else 0.0
        auction = {
            "auction_id": auction_id,
            "taskId": task_id,
            "task": task,
            "initiating_drone_id": initiating_drone_id,
            "initiator_health_status": initiator_health_status,
            "initiator_fault": initiator_fault,
            "initiator_confidence": conf_val,
            "reason": reason,
            "reachable_candidates": list(reachable_peers or []),
            "bids": {},
            "rejections": {},
            "started_at": sim_time,
            "bid_deadline": sim_time + self.auction_timeout_sec,
            "status": "OPEN",
            "winner_drone_id": None,
            "retry_count": (existing.get("retry_count", 0) + 1) if existing else 0,
        }
        self.active_auctions[task_id] = auction
        self.total_auction_attempts += 1
        return auction

    def submit_bid(
        self,
        task_id: str,
        drone_id: str,
        drone_cap: Dict[str, float],
        drone_pos: Tuple[float, float],
        task_loc: Tuple[float, float],
        battery_pct: float,
        health_status: str = "HEALTHY",
        diagnostic_confidence: Optional[float] = None,
        active_faults: Optional[List[str]] = None,
        sim_time: Optional[float] = None,
        current_role: Optional[str] = None,
    ) -> Optional[float]:
        auction = self.active_auctions.get(task_id)
        if not auction or auction["status"] != "OPEN":
            return None

        if sim_time is not None and sim_time > auction.get("bid_deadline", float("inf")):
            self._record_rejection(auction, drone_id, "AUCTION_TIMEOUT", {"sim_time": sim_time})
            return None

        if drone_id == auction["initiating_drone_id"]:
            return None

        # Duplicate-bid & duplicate-ownership protection
        if drone_id in auction["bids"]:
            return auction["bids"][drone_id]["score"]
        if self.task_owners.get(task_id) is not None:
            self._record_rejection(auction, drone_id, "DUPLICATE_TASK_OWNERSHIP", {"current_owner": self.task_owners[task_id]})
            return None

        if drone_id not in auction["reachable_candidates"]:
            auction["reachable_candidates"].append(drone_id)

        # Missing confidence must NEVER default to 0.95
        if diagnostic_confidence is None or math.isnan(float(diagnostic_confidence)):
            self._record_rejection(auction, drone_id, "LOW_DIAGNOSTIC_CONFIDENCE", {"confidence": None})
            return None
        conf_val = float(diagnostic_confidence)

        # A. Hard safety eligibility
        if battery_pct < 20.0:
            self._record_rejection(auction, drone_id, "LOW_BATTERY", {"battery_pct": battery_pct})
            return None

        if drone_cap.get("c_Mobility", 0.0) < 0.35:
            self._record_rejection(auction, drone_id, "INSUFFICIENT_MOBILITY", {"c_Mobility": drone_cap.get("c_Mobility", 0.0)})
            return None

        if health_status == "CRITICAL":
            self._record_rejection(auction, drone_id, "CRITICAL_HEALTH_STATE", {"health_status": health_status})
            return None

        if conf_val < self.min_bid_confidence:
            self._record_rejection(auction, drone_id, "LOW_DIAGNOSTIC_CONFIDENCE", {"confidence": conf_val})
            return None

        task = auction["task"]
        task_type = task.get("taskType", "SEARCH")
        faults = active_faults or []

        if task_type in ["SEARCH", "VISUAL_SEARCH"]:
            if "rgb_camera" in faults and drone_cap.get("c_Thermal", 0.0) < 0.50:
                self._record_rejection(auction, drone_id, "FAILED_REQUIRED_COMPONENT", {"faults": faults})
                return None
            req_cap = max(drone_cap.get("c_RGB", 0.0), drone_cap.get("c_Thermal", 0.0))
        elif task_type == "VICTIM_DETECTION":
            if "thermal_camera" in faults:
                self._record_rejection(auction, drone_id, "FAILED_REQUIRED_COMPONENT", {"faults": faults})
                return None
            req_cap = drone_cap.get("c_Thermal", 0.0)
        elif task_type == "MAPPING":
            if "lidar" in faults and drone_cap.get("c_RGB", 0.0) < 0.60:
                self._record_rejection(auction, drone_id, "FAILED_REQUIRED_COMPONENT", {"faults": faults})
                return None
            req_cap = max(drone_cap.get("c_LiDAR", 0.0), drone_cap.get("c_RGB", 0.0)) * drone_cap.get("c_Localization", 0.0)
        elif task_type == "COMMUNICATION_RELAY":
            if "comm_radio" in faults or "communication" in faults:
                self._record_rejection(auction, drone_id, "FAILED_REQUIRED_COMPONENT", {"faults": faults})
                return None
            req_cap = drone_cap.get("c_Communication", 0.0)
        else:
            req_cap = 0.50

        if req_cap < 0.45:
            self._record_rejection(auction, drone_id, "INSUFFICIENT_CAPABILITY", {"req_cap": round(req_cap, 3)})
            return None

        # B. Soft bid ranking among eligible peers (Policies A, B, C)
        health_multiplier = 1.0 if health_status == "HEALTHY" else 0.70
        dist = math.hypot(drone_pos[0] - task_loc[0], drone_pos[1] - task_loc[1])
        norm_dist_factor = max(0.1, 1.0 - (dist / 1000.0))
        energy_factor = max(0.0, min(1.0, battery_pct / 100.0))
        confidence_factor = max(0.0, min(1.0, conf_val))

        if self.policy == "capability_dominant":
            bid_score = round(
                0.55 * req_cap
                + 0.15 * confidence_factor
                + 0.10 * health_multiplier
                + 0.12 * norm_dist_factor
                + 0.08 * energy_factor,
                4,
            )
        elif self.policy == "risk_energy_aware":
            bid_score = round(
                0.40 * req_cap
                + 0.20 * energy_factor
                + 0.15 * confidence_factor
                + 0.15 * norm_dist_factor
                + 0.10 * health_multiplier,
                4,
            )
        else:
            bid_score = round(
                0.35 * req_cap
                + 0.25 * confidence_factor
                + 0.15 * health_multiplier
                + 0.15 * norm_dist_factor
                + 0.10 * energy_factor,
                4,
            )

        auction["bids"][drone_id] = {
            "score": bid_score,
            "drone_id": drone_id,
            "health_status": health_status,
            "diagnostic_confidence": round(conf_val, 3),
            "distance": round(dist, 1),
            "capability_val": round(req_cap, 3),
            "battery_pct": round(battery_pct, 1),
            "current_role": current_role or "unknown",
        }
        return bid_score

    def resolve_auction(self, task_id: str, sim_time: float) -> Optional[Dict[str, Any]]:
        auction = self.active_auctions.get(task_id)
        if not auction or auction["status"] != "OPEN":
            return None

        bids = auction["bids"]
        initiator_id = auction["initiating_drone_id"]
        duration = round(max(0.0, sim_time - auction["started_at"]), 2)

        if not bids:
            if not auction.get("reachable_candidates"):
                self.rejection_histogram["NO_REACHABLE_PEERS"] += 1
                reason_code = "NO_REACHABLE_PEERS"
            else:
                self.rejection_histogram["NO_VALID_BIDS"] += 1
                reason_code = "NO_VALID_BIDS"

            auction["status"] = "UNRESOLVED"
            trace = {
                "auction_id": auction["auction_id"],
                "taskId": task_id,
                "owning_uav": initiator_id,
                "required_role": auction["task"].get("taskType", "SEARCH"),
                "reachable_candidates": auction.get("reachable_candidates", []),
                "rejections": auction.get("rejections", {}),
                "failure_reason": reason_code,
                "duration": duration,
                "final_status": "UNRESOLVED",
            }
            self.abandoned_task_traces.append(trace)
            self.reallocation_events.append({
                "eventType": "TASK_UNRESOLVED",
                "auction_id": auction["auction_id"],
                "taskId": task_id,
                "initiator": initiator_id,
                "winner": None,
                "reason": f"Auction unresolved ({reason_code})",
                "timestamp": round(sim_time, 1),
            })
            return auction

        # Atomic ownership check before award
        if self.task_owners.get(task_id) is not None:
            self.rejection_histogram["DUPLICATE_TASK_OWNERSHIP"] += 1
            auction["status"] = "UNRESOLVED"
            return auction

        best_drone_id = max(bids.keys(), key=lambda d: bids[d]["score"])
        winning_bid = bids[best_drone_id]
        auction["winner_drone_id"] = best_drone_id
        auction["status"] = "RESOLVED"
        self.task_owners[task_id] = best_drone_id
        if auction.get("retry_count", 0) == 0:
            self.first_attempt_transfers += 1
        else:
            self.successful_retries += 1

        event = {
            "eventType": "TASK_REASSIGNED",
            "auction_id": auction["auction_id"],
            "taskId": task_id,
            "initiator": initiator_id,
            "initiatorHealth": auction.get("initiator_health_status", "DEGRADED"),
            "initiatorFault": auction.get("initiator_fault", "Hardware Degradation"),
            "initiatorConfidence": auction.get("initiator_confidence", 0.0),
            "winner": best_drone_id,
            "winnerHealth": winning_bid.get("health_status", "HEALTHY"),
            "winnerConfidence": winning_bid.get("diagnostic_confidence", 0.0),
            "winningScore": winning_bid["score"],
            "allBids": bids,
            "duration": duration,
            "timestamp": round(sim_time, 1),
            "reason": auction["reason"],
        }
        self.reallocation_events.append(event)
        return auction

    def get_rejection_histogram(self) -> Dict[str, int]:
        return dict(self.rejection_histogram)

    def get_recent_events(self, limit: int = 25) -> List[Dict[str, Any]]:
        return self.reallocation_events[-limit:]
