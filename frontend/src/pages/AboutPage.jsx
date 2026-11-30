import React, { useState, useEffect } from 'react';
import {
  Activity,
  Cpu,
  ShieldCheck,
  Network,
  Radio,
  Eye,
  Wind,
  AlertTriangle,
  CheckCircle2,
  Layers,
  BatteryCharging,
  Gavel
} from 'lucide-react';

const PIPELINE_STAGES = [
  {
    id: 1,
    code: '01',
    title: 'Telemetry Acquisition',
    module: 'TelemetryGenerator',
    layer: 'ONBOARD EDGE',
    desc: 'Samples 12D physical channels: motor vibration (G) & stator temp, 6S LiPo voltage/SoC, RGB FPS, Thermal NETD (mK), LiDAR return density, GNSS HDOP, RF RSSI/SNR, and CPU load.',
    metric: 'Role-Aware Drain: 0.35%/s Search • 0.10%/s Relay'
  },
  {
    id: 2,
    code: '02',
    title: 'B-Spline Edge Monitoring',
    module: 'EdgeAnomalyDetector',
    layer: 'ONBOARD EDGE',
    desc: 'Applies compactly supported cubic B-Spline weights ([1, 4, 6, 4, 1] / 16) over rolling telemetry windows to filter sensor jitter, compute residual RMSE, and trigger deep diagnostics.',
    metric: 'MQA Surprise & Z-Score Envelope Check'
  },
  {
    id: 3,
    code: '03',
    title: 'Deep Fault Assessment',
    module: 'EdgeFaultDiagnoser (PyTorch)',
    layer: 'PYTORCH 1D-CNN',
    desc: 'PyTorchHealthEvaluator isolates affected hardware components and disambiguates atmospheric smoke obscuration from physical sensor burnout, producing Bayesian diagnostic confidence (Γᵢ).',
    metric: 'Decouples Smoke Clarity from Hardware Health'
  },
  {
    id: 4,
    code: '04',
    title: 'Capability Estimation',
    module: 'CapabilityEstimator',
    layer: 'ET-GOA',
    desc: 'Outputs a normalized 8D capability vector [c_RGB, c_Thermal, c_LiDAR, c_Communication, c_Mobility, c_Localization, c_Energy, c_Compute] ∈ [0, 1] decoupled from Γᵢ.',
    metric: 'HEALTHY / DEGRADED / CRITICAL Status'
  },
  {
    id: 5,
    code: '05',
    title: 'Safety-Constrained Role Selection',
    module: 'SafetyConstrainedRoleSelector',
    layer: 'AUTONOMY GATE',
    desc: 'Enforces non-compensable hard gates: a high battery never compensates for a dead camera. Switching requires ΔU > 0.15 hysteresis. Comm faults (<0.55) bar Relay and force direct RTL.',
    metric: 'Auto-Switch: Search → Thermal / Map / Relay / RTL'
  },
  {
    id: 6,
    code: '06',
    title: 'P2P Mesh & Stairwell Waveguide',
    module: 'P2PCommunicationMesh',
    layer: 'NETWORKX MESH',
    desc: 'Models 3D inter-floor concrete slab attenuation (-20 dB) and dispatches Relay UAVs to the central vertical stairwell (390, 310) to restore line-of-sight RF connectivity across storeys.',
    metric: 'Betweenness Centrality & Cluster Healing'
  },
  {
    id: 7,
    code: '07',
    title: 'Decentralized Task Reallocation',
    module: 'DistributedAuctionCoordinator',
    layer: 'CONSENSUS AUCTION',
    desc: '1-hop connected peers submit confidence- and health-weighted bids to atomically claim surrendered search tasks with full handover chain-of-custody—no central broker required.',
    metric: 'Bid = 0.35·Cₖ + 0.25·Γᵢ + 0.15·Hᵢ + 0.15·(1-d/R) + 0.10·Bᵢ'
  }
];

const CHALLENGES = [
  {
    icon: Eye,
    title: 'Camera Failure',
    tag: 'c_RGB < 0.50',
    desc: 'RGB breakdown (0 FPS) bars visual search. The UAV autonomously adapts to Thermal Victim Detection, LiDAR Mapping, or Eco Communication Relay.',
    accent: 'text-orange-400 border-orange-500/30 bg-orange-950/30'
  },
  {
    icon: AlertTriangle,
    title: 'Mobility Degradation',
    tag: 'c_Mobility < 0.45',
    desc: 'Motor vibration spikes (>4.5G) or stator overheating throttle cruise speed and bar high-maneuverability search, shifting to low-speed hover or RTL (<0.22).',
    accent: 'text-amber-400 border-amber-500/30 bg-amber-950/30'
  },
  {
    icon: Wind,
    title: 'Smoke & Visibility Loss',
    tag: 'STAGE 3 DISAMBIGUATION',
    desc: 'Dense disaster smoke obscures optical RGB feeds while Stage 3 confirms intact camera hardware and shifts detection priority to 8–14 μm Thermal FLIR.',
    accent: 'text-cyan-400 border-cyan-500/30 bg-cyan-950/30'
  },
  {
    icon: Radio,
    title: 'Communication Failure',
    tag: 'c_Comm < 0.55 → RTL',
    desc: 'RF transceiver loss bars the Communication Relay role and triggers immediate Return-to-Home (RTL) back to the drone’s initial takeoff coordinates.',
    accent: 'text-red-400 border-red-500/30 bg-red-950/30'
  }
];

const ROLE_SPECS = [
  {
    role: 'Search and exploration',
    gate: 'c_RGB ≥ 0.50 ∧ c_Mobility ≥ 0.45 ∧ c_Loc ≥ 0.40 ∧ Bat ≥ 22%',
    utility: '0.40·RGB + 0.25·Mob + 0.20·Loc + 0.15·Eng',
    drain: '0.35%/s',
    color: 'text-cyan-300 border-cyan-500/30 bg-cyan-950/25'
  },
  {
    role: 'Victim detection',
    gate: 'c_Thermal ≥ 0.55 ∧ c_Mobility ≥ 0.35 ∧ c_Loc ≥ 0.40 ∧ Bat ≥ 20%',
    utility: '0.50·Thermal + 0.25·Loc + 0.25·Eng',
    drain: '0.32%/s',
    color: 'text-emerald-300 border-emerald-500/30 bg-emerald-950/25'
  },
  {
    role: 'Mapping and reconnaissance',
    gate: 'c_LiDAR ≥ 0.50 ∧ c_Loc ≥ 0.50 ∧ c_Mobility ≥ 0.40 ∧ Bat ≥ 22%',
    utility: '0.40·LiDAR + 0.20·RGB + 0.25·Loc + 0.15·Mob',
    drain: '0.24%/s',
    color: 'text-sky-300 border-sky-500/30 bg-sky-950/25'
  },
  {
    role: 'Communication relay',
    gate: 'c_Comm ≥ 0.55 ∧ c_Mobility ≥ 0.20 ∧ Bat ≥ 18%',
    utility: '0.60·Comm + 0.25·Eng + 0.15·Mob (Eco-Hover)',
    drain: '0.10%/s',
    color: 'text-purple-300 border-purple-500/30 bg-purple-950/25'
  },
  {
    role: 'Return to Home / Land',
    gate: 'Triggered if Bat < 18% ∨ c_Comm < 0.55 ∨ c_Mobility < 0.22 ∨ Γᵢ < 0.60',
    utility: 'Direct flight back to initial takeoff (home_x, home_y)',
    drain: '0.05%/s',
    color: 'text-red-300 border-red-500/30 bg-red-950/25'
  }
];

export const AboutPage = () => {
  const [activeStage, setActiveStage] = useState(0);
  const [autoCycle, setAutoCycle] = useState(true);

  useEffect(() => {
    if (!autoCycle) return;
    const timer = setInterval(() => {
      setActiveStage((prev) => (prev + 1) % PIPELINE_STAGES.length);
    }, 2600);
    return () => clearInterval(timer);
  }, [autoCycle]);

  const currentStage = PIPELINE_STAGES[activeStage];

  return (
    <div className="space-y-6 pb-8">
      {/* =================================================================== */}
      {/* 1. INTERACTIVE ANIMATED 7-STAGE SELF-ADAPTATION PIPELINE            */}
      {/* =================================================================== */}
      <div className="bg-slate-900/85 backdrop-blur-xl border border-slate-800 rounded-2xl p-6 shadow-lg space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-slate-800">
          <div>
            <h2 className="text-base font-bold text-slate-100 font-mono flex items-center space-x-2">
              <Layers className="w-4 h-4 text-cyan-400" />
              <span>7-Stage Edge Intelligence &amp; Swarm Coordination Architecture</span>
            </h2>
            <p className="text-xs text-slate-400 font-mono mt-0.5">
              Interactive walkthrough of onboard fault diagnosis, capability gating, and decentralized P2P auction handover
            </p>
          </div>
          <button
            onClick={() => setAutoCycle(!autoCycle)}
            className={`px-3 py-1 rounded-lg text-[11px] font-mono font-bold border transition cursor-pointer ${
              autoCycle
                ? 'bg-emerald-950/70 text-emerald-300 border-emerald-500/40'
                : 'bg-slate-950 text-slate-400 border-slate-800'
            }`}
          >
            {autoCycle ? '● Auto-Flow Active' : '○ Auto-Flow Paused'}
          </button>
        </div>

        {/* Interactive Stage Stepper */}
        <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-2.5">
          {PIPELINE_STAGES.map((st, idx) => {
            const isActive = idx === activeStage;
            return (
              <button
                key={st.id}
                onClick={() => {
                  setAutoCycle(false);
                  setActiveStage(idx);
                }}
                className={`relative p-3 rounded-xl border text-left font-mono transition-all duration-300 cursor-pointer ${
                  isActive
                    ? 'bg-cyan-950/60 border-cyan-400 shadow-[0_0_20px_rgba(6,182,212,0.25)] -translate-y-1'
                    : 'bg-slate-950/60 border-slate-800 hover:border-slate-700 hover:bg-slate-900'
                }`}
              >
                <div className="flex items-center justify-between mb-1.5">
                  <span
                    className={`text-xs font-extrabold px-1.5 py-0.5 rounded ${
                      isActive ? 'bg-cyan-400 text-slate-950' : 'bg-slate-800 text-slate-400'
                    }`}
                  >
                    {st.code}
                  </span>
                  {isActive && <span className="w-2 h-2 rounded-full bg-emerald-400 animate-ping" />}
                </div>
                <div className={`text-[11px] font-bold leading-snug ${isActive ? 'text-white' : 'text-slate-300'}`}>
                  {st.title}
                </div>
                <div className="text-[9px] text-slate-500 mt-1">{st.layer}</div>
              </button>
            );
          })}
        </div>

        {/* Active Stage Technical Detail Card */}
        <div className="bg-slate-950/80 border border-cyan-500/30 rounded-xl p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4 transition-all">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2 text-xs font-mono">
              <span className="text-cyan-400 font-bold">STAGE {currentStage.code}</span>
              <span className="text-slate-600">•</span>
              <span className="text-emerald-400 font-bold">{currentStage.module}</span>
              <span className="text-[10px] px-2 py-0.5 rounded bg-slate-900 border border-slate-700 text-slate-300">
                {currentStage.metric}
              </span>
            </div>
            <h3 className="text-sm font-bold text-white font-mono">{currentStage.title}</h3>
            <p className="text-xs text-slate-300 leading-relaxed">{currentStage.desc}</p>
          </div>
          <CheckCircle2 className="w-8 h-8 text-cyan-400/70 shrink-0 hidden sm:block" />
        </div>
      </div>

      {/* =================================================================== */}
      {/* 2. FOUR DISASTER-RESPONSE FAILURE & DISAMBIGUATION SCENARIOS        */}
      {/* =================================================================== */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {CHALLENGES.map((item) => {
          const Icon = item.icon;
          return (
            <div
              key={item.title}
              className="bg-slate-900/80 backdrop-blur-xl border border-slate-800 hover:border-cyan-500/40 rounded-2xl p-5 space-y-3 transition-all duration-200 hover:-translate-y-0.5 shadow-lg"
            >
              <div className="flex items-center justify-between">
                <div className={`p-2 rounded-xl border ${item.accent}`}>
                  <Icon className="w-4 h-4" />
                </div>
                <span className="text-[10px] font-mono font-bold text-slate-400">{item.tag}</span>
              </div>
              <h3 className="text-sm font-bold text-slate-100 font-mono">{item.title}</h3>
              <p className="text-xs text-slate-400 leading-relaxed">{item.desc}</p>
            </div>
          );
        })}
      </div>

      {/* =================================================================== */}
      {/* 3. SAFETY-CONSTRAINED ROLE MATRIX & SWARM COORDINATION MECHANICS    */}
      {/* =================================================================== */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Non-Compensable Role Gating & Power Dynamics */}
        <div className="lg:col-span-7 bg-slate-900/80 backdrop-blur-xl border border-slate-800 rounded-2xl p-5 shadow-lg space-y-3">
          <div className="flex items-center justify-between pb-3 border-b border-slate-800">
            <div className="flex items-center space-x-2">
              <ShieldCheck className="w-4 h-4 text-emerald-400" />
              <h3 className="text-sm font-bold text-slate-100 font-mono">
                Non-Compensable Role Gates, Utility &amp; Power Profiles
              </h3>
            </div>
            <span className="text-[10px] font-mono text-slate-400">Hysteresis ΔU &gt; 0.15</span>
          </div>

          <div className="space-y-2">
            {ROLE_SPECS.map((r) => (
              <div key={r.role} className={`p-3 rounded-xl border font-mono text-xs space-y-1 ${r.color}`}>
                <div className="flex items-center justify-between">
                  <span className="font-bold text-white">{r.role}</span>
                  <span className="flex items-center space-x-1 text-[11px] font-bold">
                    <BatteryCharging className="w-3.5 h-3.5" />
                    <span>{r.drain}</span>
                  </span>
                </div>
                <div className="text-[10.5px] text-slate-300">Gate: {r.gate}</div>
                <div className="text-[10px] text-slate-400">Utility: {r.utility}</div>
              </div>
            ))}
          </div>
        </div>

        {/* Decentralized Coordination & 3D Physics */}
        <div className="lg:col-span-5 bg-slate-900/80 backdrop-blur-xl border border-slate-800 rounded-2xl p-5 shadow-lg space-y-4">
          <div className="flex items-center space-x-2 pb-3 border-b border-slate-800">
            <Network className="w-4 h-4 text-purple-400" />
            <h3 className="text-sm font-bold text-slate-100 font-mono">
              Multi-Storey Mesh &amp; Auction Mechanics
            </h3>
          </div>

          <div className="space-y-3 text-xs font-mono">
            <div className="p-3.5 rounded-xl bg-slate-950/70 border border-slate-800 space-y-1.5">
              <div className="flex items-center space-x-1.5 text-cyan-300 font-bold">
                <Radio className="w-3.5 h-3.5" />
                <span>3D Stairwell Waveguide Bridging</span>
              </div>
              <p className="text-[11px] text-slate-400 font-sans leading-relaxed">
                Concrete floor slabs attenuate RF links by -20 dB across storeys. When a drone adapts to
                <strong> Communication relay</strong>, it anchors at the central stairwell duct (390, 310) to restore
                vertical line-of-sight links and boost NetworkX betweenness centrality.
              </p>
            </div>

            <div className="p-3.5 rounded-xl bg-slate-950/70 border border-slate-800 space-y-1.5">
              <div className="flex items-center space-x-1.5 text-emerald-300 font-bold">
                <Gavel className="w-3.5 h-3.5" />
                <span>Confidence-Weighted Peer Auction</span>
              </div>
              <p className="text-[11px] text-slate-400 font-sans leading-relaxed">
                When a UAV drops a search task due to sensor degradation, 1-hop peers bid using sensor match (35%),
                diagnostic confidence Γᵢ (25%), health multiplier (15%), proximity (15%), and battery reserve (10%).
              </p>
            </div>

            <div className="p-3.5 rounded-xl bg-slate-950/70 border border-slate-800 space-y-1.5">
              <div className="flex items-center space-x-1.5 text-amber-300 font-bold">
                <Activity className="w-3.5 h-3.5" />
                <span>Pheromone Stigmergy &amp; START Triage</span>
              </div>
              <p className="text-[11px] text-slate-400 font-sans leading-relaxed">
                A 16×12 virtual pheromone grid tracks explored sectors and survivor thermal cues, while discovered
                victims are classified via START triage (RED / YELLOW / GREEN) with automated RF beacon drops.
              </p>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
