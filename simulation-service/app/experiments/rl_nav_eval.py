import os
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

import csv
import json
import math
import random
from pathlib import Path
from typing import Dict, Any, List, Tuple

import numpy as np

from app.environment.pettingzoo_env import DisasterSwarmParallelEnv, RL_ROLES
from app.coordination.rl_swarm_controller import SwarmRLController, DEFAULT_RL_METRICS

OUT_DIR = Path(__file__).resolve().parent / "outputs"


def _run_nav_episode(
    strategy: str,
    role: str,
    seed: int,
    num_drones: int = 6,
    max_steps: int = 40,
    rl_ctrl: SwarmRLController = None,
) -> Dict[str, Any]:
    rng = random.Random(seed)
    env = DisasterSwarmParallelEnv(num_drones=num_drones, num_floors=3)
    env.max_steps = max_steps
    roles = [role] * num_drones
    obs_dict, _ = env.reset(seed=seed, options={"roles": roles})

    total_reward = 0.0
    total_path_len = 0.0
    collisions = 0
    steps_to_first_victim = None
    relay_degrees: List[float] = []
    energy_consumed = 0.0
    prev_pos = {a: (env.drone_state[a]["x"], env.drone_state[a]["y"]) for a in env.agents}

    for step in range(1, max_steps + 1):
        actions = {}
        for a in env.agents:
            obs = obs_dict[a]
            fdx, fdy = float(obs[3]), float(obs[4])
            if strategy == "A_RANDOM":
                vx, vy = rng.uniform(-1.0, 1.0), rng.uniform(-1.0, 1.0)
            elif strategy == "B_WAYPOINT":
                vx, vy = fdx, fdy
            elif strategy == "C_RL_ONLY":
                if rl_ctrl and rl_ctrl.rl_active:
                    vx, vy = rl_ctrl.predict_steering(obs.tolist())
                else:
                    vx, vy = fdx, fdy
            else:  # D_HYBRID_RL_WAYPOINT
                if rl_ctrl and rl_ctrl.rl_active:
                    rvx, rvy = rl_ctrl.predict_steering(obs.tolist())
                    vx, vy = 0.65 * rvx + 0.35 * fdx, 0.65 * rvy + 0.35 * fdy
                else:
                    vx, vy = fdx, fdy
            actions[a] = np.array([vx, vy, 0.0, 1.0], dtype=np.float32)

        obs_dict, rewards, terms, _, _ = env.step(actions)
        total_reward += sum(rewards.values()) / max(1, len(rewards))

        # Path length, collisions (<35px), energy, relay connectivity
        positions = [(env.drone_state[a]["x"], env.drone_state[a]["y"]) for a in env.agents]
        for idx, a in enumerate(env.agents):
            px, py = prev_pos[a]
            nx, ny = positions[idx]
            step_d = math.hypot(nx - px, ny - py)
            total_path_len += step_d
            prev_pos[a] = (nx, ny)
            energy_consumed += 0.15 + 0.01 * step_d
            for j in range(idx + 1, len(positions)):
                if math.hypot(nx - positions[j][0], ny - positions[j][1]) < 35.0:
                    collisions += 1
            if role == "Communication relay" and a in env.mesh.graph:
                relay_degrees.append(float(env.mesh.graph.degree(a)))

        if steps_to_first_victim is None and any(v["detected"] for v in env.sim_env.victims):
            steps_to_first_victim = step

        if all(terms.values()):
            break

    cov_pct = env.sim_env.get_coverage_percentage()
    victims_found = sum(1 for v in env.sim_env.victims if v["detected"])
    victim_pct = (victims_found / max(1, len(env.sim_env.victims))) * 100.0
    avg_relay_deg = (sum(relay_degrees) / len(relay_degrees)) if relay_degrees else 0.0

    return {
        "strategy": strategy,
        "role": role,
        "seed": seed,
        "area_coverage_pct": round(cov_pct, 2),
        "victim_detection_pct": round(victim_pct, 2),
        "path_length": round(total_path_len / max(1, num_drones), 1),
        "steps_to_first_victim": steps_to_first_victim if steps_to_first_victim is not None else max_steps,
        "collision_count": collisions,
        "episode_reward": round(total_reward, 3),
        "energy_consumption": round(energy_consumed / max(1, num_drones), 2),
        "avg_relay_degree": round(avg_relay_deg, 2),
    }


def run_rl_navigation_evaluation(
    seeds: List[int] = None,
    max_steps: int = 35,
    save_outputs: bool = True,
) -> Dict[str, Any]:
    seeds = seeds or [42, 43, 44]
    strategies = ["A_RANDOM", "B_WAYPOINT", "C_RL_ONLY", "D_HYBRID_RL_WAYPOINT"]
    roles = RL_ROLES[:4]
    rl_ctrl = SwarmRLController()

    rows: List[Dict[str, Any]] = []
    for role in roles:
        for strat in strategies:
            ep_runs = [_run_nav_episode(strat, role, s, max_steps=max_steps, rl_ctrl=rl_ctrl) for s in seeds]
            rows.append({
                "role": role,
                "strategy": strat,
                "episodes": len(seeds),
                "area_coverage_pct": round(sum(r["area_coverage_pct"] for r in ep_runs) / len(ep_runs), 2),
                "victim_detection_pct": round(sum(r["victim_detection_pct"] for r in ep_runs) / len(ep_runs), 2),
                "path_length": round(sum(r["path_length"] for r in ep_runs) / len(ep_runs), 1),
                "steps_to_first_victim": round(sum(r["steps_to_first_victim"] for r in ep_runs) / len(ep_runs), 1),
                "collision_count": round(sum(r["collision_count"] for r in ep_runs) / len(ep_runs), 2),
                "episode_reward": round(sum(r["episode_reward"] for r in ep_runs) / len(ep_runs), 3),
                "energy_consumption": round(sum(r["energy_consumption"] for r in ep_runs) / len(ep_runs), 2),
                "avg_relay_degree": round(sum(r["avg_relay_degree"] for r in ep_runs) / len(ep_runs), 2),
            })

    summary_by_strategy: Dict[str, Dict[str, float]] = {}
    for strat in strategies:
        s_rows = [r for r in rows if r["strategy"] == strat]
        summary_by_strategy[strat] = {
            "mean_area_coverage_pct": round(sum(r["area_coverage_pct"] for r in s_rows) / len(s_rows), 2),
            "mean_victim_detection_pct": round(sum(r["victim_detection_pct"] for r in s_rows) / len(s_rows), 2),
            "mean_episode_reward": round(sum(r["episode_reward"] for r in s_rows) / len(s_rows), 3),
            "mean_collision_count": round(sum(r["collision_count"] for r in s_rows) / len(s_rows), 2),
            "mean_path_length": round(sum(r["path_length"] for r in s_rows) / len(s_rows), 1),
        }

    result = {
        "rl_status": rl_ctrl.get_status(),
        "seeds": seeds,
        "per_role_results": rows,
        "summary_by_strategy": summary_by_strategy,
    }

    if save_outputs:
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        csv_path = OUT_DIR / "rl_navigation_eval.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

        json_path = OUT_DIR / "rl_navigation_eval.json"
        json_path.write_text(json.dumps(result, indent=2), encoding="utf-8")

        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt

            if DEFAULT_RL_METRICS.exists():
                m_data = json.loads(DEFAULT_RL_METRICS.read_text(encoding="utf-8"))
                ep_rews = m_data.get("episode_rewards", [])
                if ep_rews:
                    plt.figure(figsize=(7, 4))
                    plt.plot(range(1, len(ep_rews) + 1), ep_rews, color="#2563EB", linewidth=1.5)
                    plt.title("MAPPO Training Episode Rewards")
                    plt.xlabel("Episode")
                    plt.ylabel("Mean Agent Reward")
                    plt.grid(alpha=0.3)
                    plt.tight_layout()
                    plt.savefig(OUT_DIR / "rl_training_rewards.png", dpi=140)
                    plt.close()

            plt.figure(figsize=(7, 4))
            strats = list(summary_by_strategy.keys())
            vals = [summary_by_strategy[s]["mean_episode_reward"] for s in strats]
            plt.bar(strats, vals, color=["#94A3B8", "#3B82F6", "#10B981", "#6366F1"])
            plt.title("Navigation Strategy Mean Episode Reward")
            plt.ylabel("Mean Episode Reward")
            plt.xticks(rotation=15, ha="right")
            plt.grid(axis="y", alpha=0.3)
            plt.tight_layout()
            plt.savefig(OUT_DIR / "rl_eval_rewards.png", dpi=140)
            plt.close()
        except Exception:
            pass

    return result


if __name__ == "__main__":
    out = run_rl_navigation_evaluation()
    print(json.dumps(out["summary_by_strategy"], indent=2))
