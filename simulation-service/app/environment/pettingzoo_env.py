import functools
import math
import random
from typing import Dict, Any, List, Optional, Tuple

import numpy as np
from gymnasium.spaces import Box
from pettingzoo import ParallelEnv

from app.environment.disaster_env import DisasterEnvironment
from app.communication.p2p_mesh import P2PCommunicationMesh

RL_ROLES = [
    "Search and exploration",
    "Victim detection",
    "Mapping and reconnaissance",
    "Communication relay",
    "Return to Home / Land",
]


class DisasterSwarmParallelEnv(ParallelEnv):
    """
    PettingZoo Multi-Agent Reinforcement Learning Parallel Environment
    backed by real DisasterEnvironment & P2PCommunicationMesh physics.

    Observation Space (18D per UAV):
      [x_norm, y_norm, floor_norm,
       frontier_dx, frontier_dy,
       peer_dx, peer_dy, nearest_peer_dist_norm,
       smoke_density,
       hotspot_dx, hotspot_dy,
       relay_dx, relay_dy,
       role_one_hot (5)]
    Action Space (4D per UAV):
      [vx_norm, vy_norm, dz_norm, sensor_mode] in [-1..1]^3 x [0..1]
      (compatible with both 2D RL steering and 4D test actions)
    """

    metadata = {"render_modes": ["human", "rgb_array"], "name": "disaster_swarm_v2"}

    def __init__(self, num_drones: int = 6, width: float = 800.0, height: float = 600.0, num_floors: int = 3):
        super().__init__()
        self.num_drones = num_drones
        self.width = width
        self.height = height
        self.num_floors = num_floors

        self.possible_agents = [f"UAV-{i}" for i in range(num_drones)]
        self.agents = self.possible_agents[:]

        self._action_spaces = {
            agent: Box(
                low=np.array([-5.0, -5.0, -2.0, 0.0], dtype=np.float32),
                high=np.array([5.0, 5.0, 2.0, 1.0], dtype=np.float32),
                dtype=np.float32,
            )
            for agent in self.possible_agents
        }
        self._observation_spaces = {
            agent: Box(low=-1.5, high=1.5, shape=(18,), dtype=np.float32)
            for agent in self.possible_agents
        }

        self.sim_env = DisasterEnvironment(width=width, height=height, complexity="MEDIUM", seed=42)
        self.mesh = P2PCommunicationMesh(comm_range=240.0, base_packet_loss=0.02)
        self.drone_state: Dict[str, Dict[str, Any]] = {}
        self.step_idx = 0
        self.max_steps = 45

    @functools.lru_cache(maxsize=None)
    def observation_space(self, agent: str):
        return self._observation_spaces[agent]

    @functools.lru_cache(maxsize=None)
    def action_space(self, agent: str):
        return self._action_spaces[agent]

    def reset(
        self,
        seed: Optional[int] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Dict[str, np.ndarray], Dict[str, Dict]]:
        s = seed if seed is not None else random.randint(1, 10000)
        rng = random.Random(s)
        complexity = (options or {}).get("complexity", "MEDIUM")
        self.sim_env.reset(seed=s, complexity=complexity)
        self.agents = self.possible_agents[:]
        self.step_idx = 0

        forced_roles = (options or {}).get("roles")
        self.drone_state.clear()
        for idx, agent in enumerate(self.agents):
            role = (
                forced_roles[idx]
                if forced_roles and idx < len(forced_roles)
                else rng.choice(RL_ROLES[:4])
            )
            x = 120.0 + (idx % 3) * 200.0 + rng.uniform(-20.0, 20.0)
            y = 160.0 + (idx // 3) * 220.0 + rng.uniform(-20.0, 20.0)
            floor = min(self.sim_env.num_floors, 1 + (idx % self.sim_env.num_floors))
            self.drone_state[agent] = {
                "x": x,
                "y": y,
                "home_x": x,
                "home_y": y,
                "floor": floor,
                "role": role,
                "battery": 100.0,
            }

        self._sync_mesh()
        observations = {agent: self._build_obs(agent) for agent in self.agents}
        infos = {agent: {"role": self.drone_state[agent]["role"]} for agent in self.agents}
        return observations, infos

    def _sync_mesh(self) -> None:
        positions = {a: (st["x"], st["y"]) for a, st in self.drone_state.items()}
        comm_h = {a: 1.0 for a in self.drone_state.keys()}
        floors = {a: st["floor"] for a, st in self.drone_state.items()}
        self.mesh.update_topology(positions, comm_h, drone_floors=floors)

    def _unit_vec(self, x1: float, y1: float, x2: float, y2: float) -> Tuple[float, float, float]:
        dx = x2 - x1
        dy = y2 - y1
        d = math.hypot(dx, dy)
        if d < 1e-6:
            return 0.0, 0.0, 0.0
        return dx / d, dy / d, d

    def _build_obs(self, agent: str) -> np.ndarray:
        st = self.drone_state[agent]
        x, y, floor = st["x"], st["y"], st["floor"]
        role = st["role"]

        peer_pts = [(o["x"], o["y"]) for oa, o in self.drone_state.items() if oa != agent]
        fx, fy = self.sim_env.get_next_frontier_target(x, y, peer_pts)
        fdx, fdy, _ = self._unit_vec(x, y, fx, fy)

        if peer_pts:
            nearest_peer = min(peer_pts, key=lambda p: math.hypot(p[0] - x, p[1] - y))
            pdx, pdy, pdist = self._unit_vec(x, y, nearest_peer[0], nearest_peer[1])
            pdist_norm = min(1.0, pdist / 300.0)
        else:
            pdx, pdy, pdist_norm = 0.0, 0.0, 1.0

        smoke = self.sim_env.get_smoke_density_at(x, y)

        # Thermal/smoke hotspot: nearest smoke zone or undetected victim room center
        if self.sim_env.smoke_zones:
            sz = min(self.sim_env.smoke_zones, key=lambda z: math.hypot(z["x"] - x, z["y"] - y))
            hdx, hdy, _ = self._unit_vec(x, y, sz["x"], sz["y"])
        else:
            hdx, hdy = fdx, fdy

        # Relay anchor: centroid of peers
        if peer_pts:
            cx = sum(p[0] for p in peer_pts) / len(peer_pts)
            cy = sum(p[1] for p in peer_pts) / len(peer_pts)
            rdx, rdy, _ = self._unit_vec(x, y, cx, cy)
        else:
            rdx, rdy = 0.0, 0.0

        role_oh = [1.0 if role == r else 0.0 for r in RL_ROLES]
        return np.array(
            [
                x / self.width,
                y / self.height,
                floor / 5.0,
                fdx,
                fdy,
                pdx,
                pdy,
                pdist_norm,
                smoke,
                hdx,
                hdy,
                rdx,
                rdy,
                *role_oh,
            ],
            dtype=np.float32,
        )

    def step(
        self, actions: Dict[str, np.ndarray]
    ) -> Tuple[Dict[str, np.ndarray], Dict[str, float], Dict[str, bool], Dict[str, bool], Dict[str, Dict]]:
        self.step_idx += 1
        rewards: Dict[str, float] = {}
        speed = 22.0

        for agent in self.agents:
            st = self.drone_state[agent]
            act = np.asarray(actions.get(agent, np.zeros(4, dtype=np.float32)), dtype=np.float32)
            vx = float(np.clip(act[0], -1.0, 1.0)) * speed
            vy = float(np.clip(act[1], -1.0, 1.0)) * speed

            prev_x, prev_y = st["x"], st["y"]
            st["x"] = max(85.0, min(self.width - 85.0, st["x"] + vx))
            st["y"] = max(85.0, min(self.height - 85.0, st["y"] + vy))

            role = st["role"]
            prev_cov = int(np.sum(self.sim_env.coverage_grid))
            self.sim_env.mark_coverage(st["x"], st["y"], fov_radius=65.0)
            new_cells = max(0, int(np.sum(self.sim_env.coverage_grid)) - prev_cov)

            # Peer crowding penalty
            peer_pts = [(o["x"], o["y"]) for oa, o in self.drone_state.items() if oa != agent]
            min_peer_d = min((math.hypot(st["x"] - px, st["y"] - py) for px, py in peer_pts), default=300.0)
            crowd_pen = max(0.0, (70.0 - min_peer_d) / 70.0) * 0.35

            # Movement alignment with role-relevant vector
            move_norm = math.hypot(st["x"] - prev_x, st["y"] - prev_y)
            mdx = (st["x"] - prev_x) / max(1e-6, move_norm)
            mdy = (st["y"] - prev_y) / max(1e-6, move_norm)

            obs = self._build_obs(agent)
            fdx, fdy = float(obs[3]), float(obs[4])
            hdx, hdy = float(obs[9]), float(obs[10])
            rdx, rdy = float(obs[11]), float(obs[12])

            if role == "Search and exploration":
                align = mdx * fdx + mdy * fdy
                r = 0.25 * new_cells + 0.35 * align - crowd_pen
            elif role == "Victim detection":
                v_found = 0
                for v in self.sim_env.victims:
                    if not v["detected"] and math.hypot(st["x"] - v["x"], st["y"] - v["y"]) <= 75.0:
                        v["detected"] = True
                        v_found += 1
                align = mdx * hdx + mdy * hdy
                r = 2.0 * v_found + 0.15 * new_cells + 0.30 * align - crowd_pen
            elif role == "Mapping and reconnaissance":
                # Encourage sweeping outer room perimeters
                edge_dist = min(st["x"] - 85.0, self.width - 85.0 - st["x"], st["y"] - 85.0, self.height - 85.0 - st["y"])
                perimeter_bonus = 0.20 if edge_dist < 110.0 else 0.0
                align = mdx * fdx + mdy * fdy
                r = 0.22 * new_cells + perimeter_bonus + 0.25 * align - crowd_pen
            elif role == "Communication relay":
                align = mdx * rdx + mdy * rdy
                self._sync_mesh()
                deg = self.mesh.graph.degree(agent) if agent in self.mesh.graph else 0
                r = 0.15 * deg + 0.30 * align
            else:
                h_dx, h_dy, _ = self._unit_vec(st["x"], st["y"], st["home_x"], st["home_y"])
                r = 0.40 * (mdx * h_dx + mdy * h_dy)

            rewards[agent] = float(round(r, 4))

        self._sync_mesh()
        observations = {agent: self._build_obs(agent) for agent in self.agents}
        done = self.step_idx >= self.max_steps
        terminations = {agent: done for agent in self.agents}
        truncations = {agent: False for agent in self.agents}
        infos = {agent: {"role": self.drone_state[agent]["role"]} for agent in self.agents}
        return observations, rewards, terminations, truncations, infos
