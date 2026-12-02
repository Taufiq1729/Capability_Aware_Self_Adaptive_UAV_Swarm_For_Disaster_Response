# SAFE-SWARM: Confidence-Aware Self-Adaptive UAV Swarm for Disaster Response

An academic-grade, full-stack autonomous multi-agent research platform demonstrating how a decentralized swarm of Unmanned Aerial Vehicles (UAVs) maintains mission continuity inside GPS-denied, multi-storey disaster buildings when individual drones encounter sensor failures, motor wear, battery depletion, environmental smoke obscuration, or RF communication partitions.

![UI Theme: Light Clinical Dashboard](https://img.shields.io/badge/UI%20Theme-Clean%20Light%20Dashboard-2563EB?style=flat-square)
![Stack: React 18 + Three.js + Express + FastAPI + PyTorch](https://img.shields.io/badge/Stack-React%2018%20%2B%20Three.js%20%2B%20FastAPI%20%2B%20PyTorch-10B981?style=flat-square)
![P2P Mesh: NetworkX Dynamic Graph](https://img.shields.io/badge/Mesh-NetworkX%20Ad--Hoc%20P2P-4F46E5?style=flat-square)
![Unit Tests: 64/64 Passing](https://img.shields.io/badge/Unit%20Tests-64%2F64%20Passed-brightgreen?style=flat-square)
![Build: Vite Production Verified](https://img.shields.io/badge/Vite%20Build-Passing%20(0%20errors)-blue?style=flat-square)

---

## 1. System Architecture & 7-Stage Edge Pipeline

Each autonomous UAV executes a 5-stage local edge intelligence pipeline onboard and coordinates across an ad-hoc Peer-to-Peer (P2P) wireless mesh without any centralized ground control station or central task broker:

```text
+---------------------------------------------------------------------------------------------------+
|                                        UAV AGENT (EDGE NODE)                                      |
|                                                                                                   |
|  [Stage 01: Multimodal Telemetry & Role-Aware Energy / Wear Dynamics]                             |
|        │ (Motor vibration/temp, 6S LiPo V/SoC, RGB FPS, FLIR NETD, LiDAR, GNSS, RF RSSI, CPU)     |
|        ▼                                                                                          |
|  [Stage 02: Lightweight Edge Anomaly Detection (Rolling Z-Score & Channel Limits)]                |
|        │ (Low-latency 15-step rolling envelope screening; triggers deep diagnosis on flag)         |
|        ▼                                                                                          |
|  [Stage 03: Multi-Task Temporal Convolutional Network (SwarmHealthTCN-v1)]                         |
|        │ (Dilated causal TCN + temporal attention over 30x18 windows + temperature calibration)     |
|        ▼                                                                                          |
|  [Stage 04: 8D Capability Vector [c_RGB ... c_Compute] + Latched Operational Status]              |
|        │ (Decouples diagnostic confidence Γ_i from raw capability magnitudes; anti-flicker latch) |
|        ▼                                                                                          |
|  [Stage 05: Safety-Constrained Adaptive Role Selector & Cooldown Hysteresis]                      |
|        │ (Non-compensable hard gates across 5 roles + 12-step cooldown + RTL safety floor)        |
+---------------------------------------------------------------------------------------------------+
         │                                               ▲
         ▼ (Task surrendered / Role adapted)             │ (1-hop peer bids evaluated)
+---------------------------------------------------------------------------------------------------+
|               Stage 06: 3D Stairwell-Aware P2P Communication Mesh (NetworkX Graph)                |
|               Stage 07: Decentralized Confidence-Aware Task Auction & Frontier Dispersion         |
+---------------------------------------------------------------------------------------------------+
```

### The 7 Architectural Stages

1. **Stage 01 — Multimodal Telemetry, Role Energy & Stochastic Wear (`app/telemetry/generator.py`, `app/agents/swarm_manager.py`)**  
   Generates continuous telemetry across propulsion, 6S LiPo battery, RGB optical camera, radiometric thermal FLIR, LiDAR, GNSS/localization, RF transceiver, and edge compute.
   - **Role-Aware Power Physics:** Base power draw varies by active role (`Search and exploration`: `0.35`, `Victim detection`: `0.32`, `Mapping and reconnaissance`: `0.24`, `Communication relay`: `0.10`, `Return to Home / Land`: `0.05`), scaled by `0.35` per simulation step (so search consumes `~0.12%/step` while eco-hover relay consumes `~0.035%/step`) plus a motor-damage current multiplier.
   - **Randomized Autonomous Wear:** During search sweeps, an unseeded random scheduler (`_wear_rng`) introduces realistic wear on a randomly selected eligible UAV at randomized intervals (`14–32` steps) rather than sequentially.

2. **Stage 02 — Lightweight Edge Anomaly Detection (`app/edge_ai/anomaly_detector.py`)**  
   Monitors `15`-step rolling baselines across 9 telemetry channels (`motor_vibration`, `motor_temp`, `battery_voltage`, `rgb_fps`, `thermal_netd`, `lidar_noise`, `gps_hdop`, `comm_rssi`, `compute_load`) using nominal limits and statistical Z-scores (`anomaly_threshold = 0.55`). Only persistent or severe anomalies wake Stage 3 inference.

3. **Stage 03 — Trained Multi-Task TCN Fault Diagnosis (`app/edge_ai/torch_health_model.py`, `app/edge_ai/train_tcn.py`, `app/edge_ai/dataset_generator.py`, `app/edge_ai/fault_diagnoser.py`)**  
   Replaces rule-based fault classification with **`SwarmHealthTCN-v1`**, a residual dilated causal Temporal Convolutional Network (`18` channels -> `64` hidden -> dilations `1, 2, 4` -> temporal attention pooling -> 4 heads; `91,605` parameters, `387.76 KB` checkpoint at `app/edge_ai/checkpoints/swarm_health_tcn.pt`).  
   - **Dataset (`data/tcn_dataset/`):** `21,760` episode-split windows (`15,232` train / `3,264` val / `3,264` test across `640` disjoint episodes & `16` scenario types including sudden, gradual, intermittent, compound faults, recovery, and smoke without hardware fault).
   - **Multi-Task Objective & Calibration:** Trained with weighted `BCEWithLogitsLoss` (multi-label 7-component faults), `CrossEntropyLoss` (3-class severity & 3-class smoke/hardware disambiguation), and `SmoothL1Loss` (7 continuous health scores), plus post-training temperature scaling (`ECE` reduced from `0.0522` to `0.0357`, `Brier = 0.1584`, `fault_macro_f1 = 0.9205`, `severity_accuracy = 0.9007`, `env_accuracy = 0.9994`, `health_mae = 0.0263`) and MC Dropout uncertainty.

4. **Stage 04 — Decoupled 8D Capability Vector & Latched Status (`app/edge_ai/capability_estimator.py`, `app/agents/uav_agent.py`)**  
   Produces a normalized 8-dimensional capability vector:
   $$\mathbf{c} = [c_{\text{RGB}}, c_{\text{Thermal}}, c_{\text{LiDAR}}, c_{\text{Communication}}, c_{\text{Mobility}}, c_{\text{Localization}}, c_{\text{Energy}}, c_{\text{Compute}}] \in [0, 1]^8$$
   Diagnostic confidence $\Gamma_i$ is mathematically decoupled from capability levels (e.g., 95% confidence that RGB hardware failed gives $c_{\text{RGB}} = 0.0$ with $\Gamma_i = 0.95$). `UAVAgent` also applies monotonic `status_latched` (`HEALTHY` $\rightarrow$ `DEGRADED` $\rightarrow$ `CRITICAL` until faults are explicitly cleared) to prevent UI/state flickering.

5. **Stage 05 — Safety-Constrained RolePolicyNet AI (`app/adaptation/role_selector.py`, `app/adaptation/role_policy_model.py`, `app/adaptation/train_role_policy.py`)**  
   Enforces **non-compensable hard gates** across 5 roles (`Search and exploration`, `Victim detection`, `Mapping and reconnaissance`, `Communication relay`, `Return to Home / Land`). High scores in unaffected sensors never mask a dead mandatory sensor, low diagnostic confidence ($\Gamma_i < 0.60$), or emergency battery/radio states (`battery < 18%`, `c_Mobility < 0.22`, or `c_Communication < 0.55`). Within feasible roles, the trained PyTorch **`RolePolicyNet`** (`19 -> 64 -> 32 -> 5`; `3,600` train / `900` val / `1,200` test samples; `test_accuracy = 0.9583`, `test_macro_f1 = 0.9561`, checkpoint `app/adaptation/checkpoints/role_policy.pt`) selects the best role from scan outcomes and live mission context (`unexplored_ratio`, `undetected_victims_ratio`, `mesh_partitioned`, battery, current role), with `role_cooldown_steps = 12` hysteresis and `LOA-1` to `LOA-4` autonomy tracking.

6. **Stage 06 — 3D Stairwell-Aware P2P Mesh (`app/communication/p2p_mesh.py`)**  
   Models ad-hoc connectivity as a dynamic `NetworkX` graph with 3D floor-separation physics:
   - **Concrete Floor Slab Attenuation:** Cross-floor links attenuate sharply (`min(55.0, base_range * (0.22 ** floor_diff))`).
   - **Stairwell Waveguide Propagation:** Drones positioned near the stairwell shaft (`(390, 310)`, radius `85`) preserve `0.95 * base_range` vertically across storeys, motivating relay stationing.
   - Computes packet loss, connected components/network partitions, clustering coefficient, and betweenness centrality.

7. **Stage 07 — Decentralized Task Auction & Multi-Agent Frontier Dispersion (`app/coordination/auction_engine.py`, `app/environment/disaster_env.py`)**  
   - **Distributed Auctions:** Eligible neighbors (passing hard gates on battery $\ge 20\%$, mobility $\ge 0.35$, non-`CRITICAL` status, and required subsystem thresholds) compete on relinquished tasks via:
     $$\text{Bid}(i, k) = 0.35 \cdot c_{\text{req}} + 0.25 \cdot \Gamma_i + 0.15 \cdot H_i + 0.15 \cdot \left(1 - \frac{d}{R}\right) + 0.10 \cdot B_i$$
   - **MAPPO RL Role-Specific Flight Control (`app/coordination/rl_swarm_controller.py`, `app/coordination/train_swarm_rl.py`, `app/environment/pettingzoo_env.py`):** A parameter-shared Multi-Agent PPO Actor-Critic (`18 -> 64 -> 64 -> 2` Actor + Critic) trained inside `DisasterSwarmParallelEnv` for `120` episodes (`checkpoints/swarm_rl_ppo.pt`) steers active roles with distinct learned behaviors (`Search`, `Victim detection`, `Mapping`, `Communication relay`), while `Return to Home / Land` remains deterministic.
   - **Frontier Coverage Dispersion:** Exploration UAVs use `get_next_frontier_target()` with sector assignment and inter-drone repulsion to spread into unvisited rooms across floors and triage trapped victims (`RED` / `YELLOW` / `GREEN`) before recalling at $\ge 88\%$ coverage with all victims located.

---

## 2. Three-Tier Codebase Structure

```text
Drone_SEC/
├── simulation-service/          # Python FastAPI + PyTorch + NetworkX + PettingZoo engine (Port 8000)
│   ├── app/
│   │   ├── adaptation/          # Safety-constrained role selector (Stage 5)
│   │   ├── agents/              # UAVAgent edge loop & SwarmManager orchestration
│   │   ├── api/                 # FastAPI REST endpoints consumed by Node.js bridge
│   │   ├── communication/       # NetworkX 3D floor/stairwell P2P mesh (Stage 6)
│   │   ├── coordination/        # Distributed auction engine (Stage 7)
│   │   ├── edge_ai/             # Anomaly detector, PyTorch SwarmHealthNet, diagnoser, capability estimator
│   │   ├── environment/         # DisasterEnvironment (LOW/MEDIUM/HIGH buildings) & PettingZoo wrapper
│   │   ├── experiments/         # 4-baseline research benchmark evaluator
│   │   └── telemetry/           # Multimodal telemetry & role-based drain simulator (Stage 1)
│   └── tests/                   # Core AI unit tests (13 tests)
├── backend/                     # Node.js Express + Socket.IO + MongoDB gateway (Port 5001)
│   ├── config/db.js             # MongoDB connection with automatic in-memory fallback
│   ├── controllers/ & routes/   # REST APIs: /api/simulation, /api/drones, /api/faults, /api/coordination, /api/analytics
│   ├── models/                  # Mongoose schemas (Drone, Mission, FaultEvent, CoordinationEvent, Experiment, Task)
│   └── services/                # pythonClient.js & simulationBridge.js (live Socket.IO broadcaster)
├── frontend/                    # React 18 + Vite + Three.js + Recharts + Tailwind CSS (Port 5173)
│   └── src/
│       ├── context/             # SwarmContext (WebSocket + REST state sync)
│       ├── pages/               # LandingPage, LiveSimulationPage, EdgeAILabPage, CoordinationPage, AnalyticsPage, AboutPage
│       ├── simulation/          # ThreeBuildingSimulation.jsx (3D cutaway + Chase Cam) & CanvasSimulation.jsx (2D Map)
│       └── utils/               # droneDiagnostics.js (degraded subsystem breakdown)
└── docs/                        # architecture.md, api-documentation.md, research-methodology.md
```

---

## 3. Interactive Application Interfaces

1. **Swarm Arena (`/simulation`)**
   - **Dual Synchronized Engines:** Switch between **3D View** (`ThreeBuildingSimulation.jsx` with interactive 3D orbit/rotation and storey cutaway) and **2D Map** (`CanvasSimulation.jsx` room-by-room floor plan & coverage overlay).
   - **Multi-Storey Building Presets:** `LOW` (**2-Floor House**), `MEDIUM` (**3-Floor Clinic**), and `HIGH` (**5-Floor Complex**) featuring walls, doorways, stairwells, smoke zones, and START-triaged victims (`RED`, `YELLOW`, `GREEN`).
   - **Resizable Chase Camera (`S` / `M` / `L` / `XL`):** Third-person Picture-in-Picture viewport tracking the selected UAV with `THREE.Raycaster` wall/slab occlusion clamping so walls never block or clip through the camera view.
   - **Inspector & Fleet Health Table:** Fixed-height stable layout showing B-Spline telemetry smoothing, 8-bar capability vector with decoupled diagnostic confidence, Edge Decision Log, and a **Fleet Table** highlighting exact degraded components per UAV.

2. **Edge AI Lab (`/edge-lab`, with `/fleet` & `/faults` redirects)**
   - Inject sudden or gradual faults (`rgb_camera`, `thermal_camera`, `lidar`, `motor`, `battery`, `gps`, `comm_radio`), clear faults, vary smoke density, and inspect detailed subsystem telemetry dossiers.

3. **P2P Mesh & Coordination (`/coordination`)**
   - Live `NetworkX` communication graph highlighting packet loss, network partitions, clustering coefficient, and relay betweenness centrality, alongside auction handover logs and an interactive bid-scoring sandbox.

4. **Research Benchmarks & Live Run Logging (`/analytics`)**
   - Executes 4 paradigms **independently** across multiple seeds (`numSeeds = 3` default) with paired t-tests and real event-derived metrics, plus **Log Live Run** (`/api/analytics/log-run`, `/api/analytics/runs`) to record actual live simulation runs:
     - `A_FIXED_ROLES` (no adaptation)
     - `B_ANOMALY_ONLY` (anomaly detection triggers conservative safe abort / RTL without role repurposing or auctions)
     - `C_BASIC_ADAPTATION` (immediate rule-only adaptation without `RolePolicyNet` or confidence gating)
     - `D_PROPOSED_CONFIDENCE_AWARE` (deeper scan + `RolePolicyNet` + safety gates + confidence-weighted P2P auctions)

5. **Architecture Guide (`/about`) & Landing (`/`)**
   - Concise light-themed walkthrough of mission steps, UAV roles, failure-adaptation mechanics, and system architecture.

---

## 4. Technology Stack

| Layer | Technologies |
|---|---|
| **Frontend UI** | React 18, Vite 6, Three.js, Tailwind CSS (Clean Light Theme), Recharts, Framer Motion, Lucide React, Socket.IO Client, Axios |
| **Backend Gateway** | Node.js, Express, Socket.IO, MongoDB & Mongoose (with automatic in-memory fallback), Helmet, CORS, Zod, `express-rate-limit` |
| **Simulation & Edge AI** | Python 3, FastAPI, Uvicorn, PyTorch (`SwarmHealthTCN-v1`, `RolePolicyNet`, `SquashedPPO`), NetworkX, PettingZoo, Gymnasium, SciPy, NumPy, Pandas, Scikit-learn, Pydantic |

---

## 5. Quickstart & Local Execution

### Prerequisites
- **Node.js** v18+ and `npm`
- **Python** 3.11+ (with dependencies from `simulation-service/requirements.txt`, plus `torch` if running PyTorch inference)
- **MongoDB** (optional; `backend/config/db.js` automatically activates an in-memory store fallback if MongoDB is not running on `27017`)

### Manual Service Startup (macOS / Linux / Windows)

#### 1. Python Simulation & Edge AI Service (`:8000`)
```bash
cd simulation-service
python3 -m venv venv
source venv/bin/activate   # Windows: .\venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

#### 2. Node.js Express & Socket.IO Gateway (`:5001`)
```bash
cd backend
npm install
node server.js
```

#### 3. React Vite Frontend (`:5173`)
```bash
cd frontend
npm install
npm run dev
```

Once running, open:
- **Web Dashboard:** [http://localhost:5173](http://localhost:5173)
- **Backend Health Check:** [http://localhost:5001/api/health](http://localhost:5001/api/health)
- **Python FastAPI Swagger Docs:** [http://localhost:8000/docs](http://localhost:8000/docs)

### Other Launch Options
- **Windows Batch/PowerShell:** Run `.\start_all.ps1` or double-click `start_all.bat` from the repository root.
- **Docker Compose:**
  ```bash
  docker-compose up --build
  ```

---

## 6. Verification & Build Checks

### Python Unit Tests
```bash
cd simulation-service
$env:PYTHONPATH="."   # macOS/Linux: export PYTHONPATH=.
python -m unittest discover -s tests -v
```
Verified output: `Ran 64 tests in 10.661s` — `OK`.

### Training Scripts (Checkpoints Included)
```bash
cd simulation-service
python -m app.edge_ai.dataset_generator    # generates data/tcn_dataset/ (106,500 ID + 1,860 OOD test windows)
python -m app.edge_ai.train_tcn            # saves app/edge_ai/checkpoints/swarm_health_tcn.pt
python -m app.adaptation.train_role_policy   # saves app/adaptation/checkpoints/role_policy.pt
python -m app.coordination.train_swarm_rl    # saves app/coordination/checkpoints/swarm_rl_ppo.pt
```

### Frontend Production Build
```bash
cd frontend
npm run build
```
Verified output: `2304 modules transformed`, production bundle built in `26.77s` with 0 errors.

> **V6.3 PX4 Feature Alignment & TCN Adaptation**: Added strict 18D contract (`px4_feature_contract_v63.json`, `feature_contract.py`), safe `UNOBSERVABLE`/`INSUFFICIENT_EVIDENCE` states, `240`-episode (`3,840`-window, `12`-regime) PX4 SITL dataset (`v63_px4_dataset/`), and PX4-adapted TCN (`swarm_health_tcn_px4_v63.pt`: locked test `Macro-F1=0.9774` vs V6.2 `0.4008`, `RF=0.9174`, `LiDAR FPR=0.0000`, `ECE=0.0483`). Revalidated 1-UAV flight lifecycle, 3-UAV isolation, and corrected benchmarks (`0/6,000` 1-UAV control misses, 3-UAV `p99=72.18 ms`; `v63_runtime_evidence/`).

> **V6.2 Flight-Lifecycle & Multi-UAV Validation**: Completed full airborne 1-UAV PX4 SITL lifecycle (`DISARMED -> ARMED -> AUTO_TAKEOFF -> reposition -> AUTO_RTL -> return -> Landing detected -> DISARMED`, `124` trajectory points), ground-truth-aligned 10,000-window TCN evaluation (`Macro-F1=0.4432`, `Micro-F1=0.5780`, `Severity Acc=0.7468`), 18D provenance & `strict_missing` audit, 3-UAV heartbeat/XRCE (`Tests A-E`) & command isolation, 5-scenario `STATIONARY_RELAY` validation, and 1,000-cycle benchmarks (`3-UAV p99=49.82 ms`, `0` misses; `v62_runtime_evidence/`).

> **V6.1 Closed-Loop PX4 SITL Validation**: Locked V6 baseline (`v6_locked_baseline/`), added 18D `FEATURE_PROVENANCE_MATRIX` & `STATIONARY_RELAY` (`HOLD_STATIONARY`, `speed_mps=0.0` under `c_Localization < 0.40`), verified controlled RTL enum transitions (`DISARMED (1)` + `AUTO_LOITER (4)` -> `TAKEOFF (17)` -> `AUTO_RTL (5)`), `10,000`-window shadow mode, `1,000`-cycle 1-UAV (6 workloads, `0/6,000` misses) & 3-UAV (`p99=64.54 ms`, `0` misses) latency benchmarks, and 3-UAV fault/command isolation (`v61_runtime_evidence/`).

---

## 7. Additional Documentation

- [System Architecture Specification](docs/architecture.md)
- [REST & Socket.IO API Reference](docs/api-documentation.md)
- [Experimental Research Methodology](docs/research-methodology.md)
