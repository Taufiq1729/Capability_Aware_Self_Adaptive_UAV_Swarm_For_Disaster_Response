import json
import time
from typing import Dict, List

import numpy as np
import torch
import torch.nn as nn

from app.environment.pettingzoo_env import DisasterSwarmParallelEnv, RL_ROLES
from app.coordination.rl_swarm_controller import (
    SwarmActorCritic,
    DEFAULT_RL_CKPT,
    DEFAULT_RL_METRICS,
)


def train_mappo(
    num_episodes: int = 120,
    gamma: float = 0.96,
    gae_lambda: float = 0.95,
    clip_eps: float = 0.2,
    lr: float = 1.5e-3,
    ppo_epochs: int = 4,
    seed: int = 42,
) -> Dict[str, object]:
    """
    Trains a parameter-shared Multi-Agent PPO policy inside DisasterSwarmParallelEnv
    using tanh-squashed Gaussian actions with exact Jacobian log-probability corrections.
    """
    t_start = time.time()
    torch.manual_seed(seed)
    np.random.seed(seed)

    env = DisasterSwarmParallelEnv(num_drones=6, num_floors=3)
    model = SwarmActorCritic(obs_dim=18, hidden_dim=64, action_dim=2)
    optimizer = torch.optim.Adam(model.parameters(), lr=lr)

    episode_rewards: List[float] = []

    for ep in range(num_episodes):
        if ep % 3 == 0:
            roles = ["Search and exploration"] * 4 + ["Victim detection", "Communication relay"]
        elif ep % 3 == 1:
            roles = ["Victim detection"] * 3 + ["Mapping and reconnaissance"] * 2 + ["Communication relay"]
        else:
            roles = [RL_ROLES[i % 4] for i in range(6)]

        obs_dict, _ = env.reset(seed=seed + 100 + ep, options={"roles": roles})

        buf_obs: Dict[str, List[np.ndarray]] = {a: [] for a in env.agents}
        buf_act: Dict[str, List[np.ndarray]] = {a: [] for a in env.agents}
        buf_logp: Dict[str, List[float]] = {a: [] for a in env.agents}
        buf_rew: Dict[str, List[float]] = {a: [] for a in env.agents}
        buf_val: Dict[str, List[float]] = {a: [] for a in env.agents}

        ep_total_r = 0.0
        for _ in range(env.max_steps):
            actions_env = {}
            with torch.no_grad():
                for a in env.agents:
                    o_t = torch.tensor(obs_dict[a], dtype=torch.float32).unsqueeze(0)
                    # act_t is already tanh-squashed to (-1, 1) and logp_t includes Jacobian
                    act_t, logp_t, _, val_t = model.get_action_and_value(o_t)
                    act_np = act_t[0].numpy()
                    actions_env[a] = np.array([act_np[0], act_np[1], 0.0, 1.0], dtype=np.float32)
                    buf_obs[a].append(obs_dict[a])
                    buf_act[a].append(act_np)
                    buf_logp[a].append(float(logp_t.item()))
                    buf_val[a].append(float(val_t.item()))

            next_obs, rewards, terms, _, _ = env.step(actions_env)
            for a in env.agents:
                buf_rew[a].append(rewards[a])
                ep_total_r += rewards[a]
            obs_dict = next_obs
            if all(terms.values()):
                break

        episode_rewards.append(round(ep_total_r / max(1, len(env.agents)), 4))

        all_obs, all_act, all_logp, all_ret, all_adv = [], [], [], [], []
        for a in env.agents:
            T = len(buf_rew[a])
            adv = np.zeros(T, dtype=np.float32)
            last_gae = 0.0
            for t in reversed(range(T)):
                next_v = buf_val[a][t + 1] if t + 1 < T else 0.0
                delta = buf_rew[a][t] + gamma * next_v - buf_val[a][t]
                last_gae = delta + gamma * gae_lambda * last_gae
                adv[t] = last_gae
            ret = adv + np.array(buf_val[a], dtype=np.float32)
            all_obs.extend(buf_obs[a])
            all_act.extend(buf_act[a])
            all_logp.extend(buf_logp[a])
            all_ret.extend(ret.tolist())
            all_adv.extend(adv.tolist())

        t_obs = torch.tensor(np.array(all_obs), dtype=torch.float32)
        t_act = torch.tensor(np.array(all_act), dtype=torch.float32)
        t_old_logp = torch.tensor(np.array(all_logp), dtype=torch.float32)
        t_ret = torch.tensor(np.array(all_ret), dtype=torch.float32)
        t_adv = torch.tensor(np.array(all_adv), dtype=torch.float32)
        t_adv = (t_adv - t_adv.mean()) / (t_adv.std() + 1e-8)

        for _ in range(ppo_epochs):
            _, new_logp, entropy, new_val = model.get_action_and_value(t_obs, t_act)
            ratio = torch.exp(new_logp - t_old_logp)
            surr1 = ratio * t_adv
            surr2 = torch.clamp(ratio, 1.0 - clip_eps, 1.0 + clip_eps) * t_adv
            actor_loss = -torch.min(surr1, surr2).mean()
            critic_loss = nn.functional.mse_loss(new_val, t_ret)
            loss = actor_loss + 0.5 * critic_loss - 0.01 * entropy.mean()

            optimizer.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 0.5)
            optimizer.step()

    elapsed = round(time.time() - t_start, 2)
    DEFAULT_RL_CKPT.parent.mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "arch": SwarmActorCritic.ARCH_ID,
            "obs_dim": SwarmActorCritic.OBS_DIM,
            "action_dim": SwarmActorCritic.ACTION_DIM,
            "seed": seed,
            "model_state_dict": model.state_dict(),
        },
        DEFAULT_RL_CKPT,
    )

    metrics = {
        "algorithm": "Parameter-Shared Multi-Agent PPO (SquashedPPO)",
        "seed": seed,
        "episodes": num_episodes,
        "training_time_sec": elapsed,
        "initial_avg_reward": round(float(np.mean(episode_rewards[:10])), 3),
        "final_avg_reward": round(float(np.mean(episode_rewards[-10:])), 3),
        "episode_rewards": episode_rewards,
    }
    DEFAULT_RL_METRICS.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return metrics


if __name__ == "__main__":
    res = train_mappo()
    print(json.dumps({k: v for k, v in res.items() if k != "episode_rewards"}, indent=2))
