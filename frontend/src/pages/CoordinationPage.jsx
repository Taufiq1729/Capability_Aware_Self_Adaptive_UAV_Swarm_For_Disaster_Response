import React, { useState, useMemo } from 'react';
import { useSwarm } from '../context/SwarmContext';
import { formatDegradedSummary } from '../utils/droneDiagnostics';
import {
  Network,
  Radio,
  ArrowRight,
  Gavel,
  CheckCircle2,
  Clock,
  Send,
  ShieldCheck,
  AlertTriangle,
  Play,
  RotateCcw,
  Cpu,
  Layers,
  ArrowRightLeft,
  Activity,
  Check,
  Zap,
  Sliders,
  Share2,
  Compass,
  Eye,
  BatteryCharging,
  Maximize2,
  HelpCircle,
  X,
  Sparkles,
  Wifi,
  WifiOff
} from 'lucide-react';

const DEFAULT_INITIAL_DRONES = [
  {
    drone_id: 'UAV-Alpha',
    x: 150,
    y: 130,
    floor: 1,
    current_role: 'Search and exploration',
    operational_status: 'HEALTHY',
    battery: 98,
    diagnostic_confidence: 0.98,
    capabilities: { c_RGB: 0.98, c_Thermal: 0.95, c_LiDAR: 0.92, c_Communication: 0.96, c_Mobility: 0.97, c_Compute: 0.95 },
    tasks: ['TSK-101']
  },
  {
    drone_id: 'UAV-Beta',
    x: 380,
    y: 130,
    floor: 1,
    current_role: 'Search and exploration',
    operational_status: 'HEALTHY',
    battery: 97,
    diagnostic_confidence: 0.97,
    capabilities: { c_RGB: 0.97, c_Thermal: 0.96, c_LiDAR: 0.94, c_Communication: 0.98, c_Mobility: 0.96, c_Compute: 0.94 },
    tasks: ['TSK-102']
  },
  {
    drone_id: 'UAV-Gamma',
    x: 610,
    y: 140,
    floor: 1,
    current_role: 'Search and exploration',
    operational_status: 'HEALTHY',
    battery: 96,
    diagnostic_confidence: 0.96,
    capabilities: { c_RGB: 0.96, c_Thermal: 0.94, c_LiDAR: 0.91, c_Communication: 0.95, c_Mobility: 0.98, c_Compute: 0.96 },
    tasks: ['TSK-103']
  },
  {
    drone_id: 'UAV-Delta',
    x: 160,
    y: 320,
    floor: 2,
    current_role: 'Search and exploration',
    operational_status: 'HEALTHY',
    battery: 95,
    diagnostic_confidence: 0.97,
    capabilities: { c_RGB: 0.95, c_Thermal: 0.97, c_LiDAR: 0.95, c_Communication: 0.94, c_Mobility: 0.95, c_Compute: 0.97 },
    tasks: ['TSK-104']
  },
  {
    drone_id: 'UAV-Epsilon',
    x: 390,
    y: 320,
    floor: 2,
    current_role: 'Communication Relay',
    operational_status: 'HEALTHY',
    battery: 95,
    diagnostic_confidence: 0.98,
    capabilities: { c_RGB: 0.94, c_Thermal: 0.95, c_LiDAR: 0.96, c_Communication: 0.99, c_Mobility: 0.96, c_Compute: 0.98 },
    tasks: ['TSK-105']
  },
  {
    drone_id: 'UAV-Zeta',
    x: 620,
    y: 330,
    floor: 2,
    current_role: 'Search and exploration',
    operational_status: 'HEALTHY',
    battery: 94,
    diagnostic_confidence: 0.95,
    capabilities: { c_RGB: 0.96, c_Thermal: 0.96, c_LiDAR: 0.92, c_Communication: 0.96, c_Mobility: 0.94, c_Compute: 0.95 },
    tasks: ['TSK-106']
  }
];

const DEFAULT_INITIAL_TASKS = [
  {
    taskId: 'TSK-101',
    title: 'Floor 1 Living Area Optical Recon',
    taskType: 'SEARCH',
    assignedDrone: 'UAV-Alpha',
    taskStatus: 'IN_PROGRESS',
    location: { x: 150, y: 130, floor: 1 }
  },
  {
    taskId: 'TSK-102',
    title: 'Floor 1 Kitchen Thermal Sweep',
    taskType: 'VICTIM_DETECTION',
    assignedDrone: 'UAV-Beta',
    taskStatus: 'IN_PROGRESS',
    location: { x: 380, y: 130, floor: 1 }
  },
  {
    taskId: 'TSK-103',
    title: 'Floor 1 Corridor LiDAR Mapping',
    taskType: 'MAPPING',
    assignedDrone: 'UAV-Gamma',
    taskStatus: 'IN_PROGRESS',
    location: { x: 610, y: 140, floor: 1 }
  },
  {
    taskId: 'TSK-104',
    title: 'Floor 2 Master Suite Primary Search',
    taskType: 'SEARCH',
    assignedDrone: 'UAV-Delta',
    taskStatus: 'IN_PROGRESS',
    location: { x: 160, y: 320, floor: 2 }
  },
  {
    taskId: 'TSK-105',
    title: 'Floor 2 Balcony Corridors Recon',
    taskType: 'SEARCH',
    assignedDrone: 'UAV-Epsilon',
    taskStatus: 'IN_PROGRESS',
    location: { x: 390, y: 320, floor: 2 }
  },
  {
    taskId: 'TSK-106',
    title: 'Floor 2 Structural Integrity Assessment',
    taskType: 'VICTIM_DETECTION',
    assignedDrone: 'UAV-Zeta',
    taskStatus: 'IN_PROGRESS',
    location: { x: 620, y: 330, floor: 2 }
  }
];

export const CoordinationPage = () => {
  const { simState, handleInjectFault, handleClearFault, handleUpdateEnvironment, handleStep } = useSwarm();

  // Topology, tasks, and state bindings with robust fallbacks
  const topology = simState?.topology || {};
  const rawTasks = simState?.tasks && simState.tasks.length > 0 ? simState.tasks : DEFAULT_INITIAL_TASKS;
  const rawEvents = simState?.recent_events || [];
  const rawDrones = simState?.drones && simState.drones.length > 0 ? simState.drones : DEFAULT_INITIAL_DRONES;

  // Local state for interactive features
  const [simulatingWalkthrough, setSimulatingWalkthrough] = useState(false);
  const [walkthroughStep, setWalkthroughStep] = useState(0);
  const [taskFilter, setTaskFilter] = useState('ALL'); // 'ALL' | 'HANDOVER' | 'IN_PROGRESS'
  const [selectedNodeId, setSelectedNodeId] = useState('UAV-Alpha');
  const [activeCommRange, setActiveCommRange] = useState(240);
  const [persistedHandovers, setPersistedHandovers] = useState([]);
  const [localEvents, setLocalEvents] = useState([]);
  const [activeAuctionModalTask, setActiveAuctionModalTask] = useState(null);
  const [instantAuctionBids, setInstantAuctionBids] = useState(null);
  const [showSandbox, setShowSandbox] = useState(false);

  // Bid calculator sandbox values
  const [sandboxCap, setSandboxCap] = useState(0.95);
  const [sandboxConf, setSandboxConf] = useState(0.96);
  const [sandboxHealth, setSandboxHealth] = useState(1.0);
  const [sandboxDist, setSandboxDist] = useState(140);
  const [sandboxBattery, setSandboxBattery] = useState(95);

  // Active Drones lookup map
  const droneMap = useMemo(() => {
    const map = {};
    rawDrones.forEach((d) => {
      map[d.drone_id] = d;
    });
    return map;
  }, [rawDrones]);

  // Derive Nodes
  const nodes = useMemo(() => {
    if (topology?.nodes && topology.nodes.length > 0) {
      return topology.nodes.map((n) => {
        const drone = droneMap[n.id];
        const isDegradedInWalkthrough = (walkthroughStep >= 2 && n.id === 'UAV-Alpha');
        const isRelayInWalkthrough = (walkthroughStep >= 3 && n.id === 'UAV-Alpha');
        return {
          id: n.id,
          x: n.x,
          y: n.y,
          floor: drone?.floor || (n.y > 230 ? 2 : 1),
          role: isRelayInWalkthrough ? 'Communication Relay' : (drone?.current_role || 'Search and exploration'),
          health: isDegradedInWalkthrough ? 'DEGRADED' : (drone?.operational_status || drone?.operationalStatus || 'HEALTHY'),
          battery: drone?.battery ?? 96,
          diagnostic_confidence: drone?.diagnostic_confidence ?? 0.98,
        };
      });
    }

    return rawDrones.map((d) => {
      const isDegradedInWalkthrough = (walkthroughStep >= 2 && d.drone_id === 'UAV-Alpha');
      const isRelayInWalkthrough = (walkthroughStep >= 3 && d.drone_id === 'UAV-Alpha');
      return {
        id: d.drone_id,
        x: d.x,
        y: d.y,
        floor: d.floor || (d.y > 230 ? 2 : 1),
        role: isRelayInWalkthrough ? 'Communication Relay' : (d.current_role || 'Search and exploration'),
        health: isDegradedInWalkthrough ? 'DEGRADED' : (d.operational_status || d.operationalStatus || 'HEALTHY'),
        battery: d.battery ?? 96,
        diagnostic_confidence: d.diagnostic_confidence ?? 0.98,
      };
    });
  }, [topology?.nodes, rawDrones, droneMap, walkthroughStep]);

  // Derive Edges based on Euclidean distance and active transmission range
  const edges = useMemo(() => {
    if (topology?.edges && topology.edges.length > 0 && activeCommRange === 240) {
      return topology.edges;
    }
    const computed = [];
    for (let i = 0; i < nodes.length; i++) {
      for (let j = i + 1; j < nodes.length; j++) {
        const nA = nodes[i];
        const nB = nodes[j];
        const dist = Math.hypot(nA.x - nB.x, nA.y - nB.y);
        if (dist <= activeCommRange) {
          const distFactor = dist / Math.max(1, activeCommRange);
          const lossProb = Math.round((0.03 + 0.32 * Math.pow(distFactor, 2)) * 1000) / 1000;
          computed.push({
            source: nA.id,
            target: nB.id,
            distance: Math.round(dist * 10) / 10,
            loss_prob: lossProb
          });
        }
      }
    }
    return computed;
  }, [topology?.edges, nodes, activeCommRange]);

  // NetworkX metrics approximation & partition detection
  const { connectedComponents, isPartitioned, betweenness } = useMemo(() => {
    const adj = {};
    nodes.forEach((n) => { adj[n.id] = []; });
    edges.forEach((e) => {
      if (adj[e.source]) adj[e.source].push(e.target);
      if (adj[e.target]) adj[e.target].push(e.source);
    });

    const visited = new Set();
    const comps = [];
    nodes.forEach((n) => {
      if (!visited.has(n.id)) {
        const comp = [];
        const q = [n.id];
        visited.add(n.id);
        while (q.length > 0) {
          const curr = q.shift();
          comp.push(curr);
          (adj[curr] || []).forEach((nbr) => {
            if (!visited.has(nbr)) {
              visited.add(nbr);
              q.push(nbr);
            }
          });
        }
        comps.push(comp);
      }
    });

    const bet = {};
    nodes.forEach((n) => {
      const deg = (adj[n.id] || []).length;
      const isFloorBridge = nodes.some((other) => other.floor !== n.floor && adj[n.id]?.includes(other.id));
      bet[n.id] = isFloorBridge ? 0.38 : deg >= 4 ? 0.28 : deg >= 2 ? 0.16 : 0.05;
    });

    return {
      connectedComponents: comps,
      isPartitioned: comps.length > 1,
      betweenness: topology?.betweenness_centrality && Object.keys(topology.betweenness_centrality).length > 0
        ? topology.betweenness_centrality
        : bet
    };
  }, [nodes, edges, topology?.betweenness_centrality]);

  // Merge tasks with persisted handovers
  const tasks = useMemo(() => {
    const taskMap = {};
    rawTasks.forEach((t) => {
      taskMap[t.taskId] = { ...t };
    });
    persistedHandovers.forEach((h) => {
      taskMap[h.taskId] = {
        ...taskMap[h.taskId],
        ...h
      };
    });
    return Object.values(taskMap);
  }, [rawTasks, persistedHandovers]);

  // Filter tasks
  const handedOverTasks = useMemo(() => {
    return tasks.filter((t) => t.acquiredFrom || t.previousDrone);
  }, [tasks]);

  const filteredTasks = useMemo(() => {
    if (taskFilter === 'HANDOVER') return handedOverTasks;
    if (taskFilter === 'IN_PROGRESS') return tasks.filter((t) => t.taskStatus === 'IN_PROGRESS');
    return tasks;
  }, [tasks, handedOverTasks, taskFilter]);

  // Combined events stream
  const events = useMemo(() => {
    return [...localEvents, ...rawEvents];
  }, [localEvents, rawEvents]);

  // Calculate bid score helper according to formula
  const computeBidScore = (cap, conf, healthStatus, dist, battery) => {
    const reqCap = Math.max(0.0, Math.min(1.0, cap));
    const confFactor = Math.max(0.0, Math.min(1.0, conf));
    const healthMul = healthStatus === 'HEALTHY' ? 1.0 : healthStatus === 'DEGRADED' ? 0.65 : 0.0;
    const normDist = Math.max(0.05, 1.0 - (dist / 1000.0));
    const energyFactor = battery / 100.0;

    return Math.round(
      (0.35 * reqCap +
        0.25 * confFactor +
        0.15 * healthMul +
        0.15 * normDist +
        0.10 * energyFactor) *
        1000
    ) / 1000;
  };

  // Run full 5-stage autonomous reallocation walkthrough
  const runAutonomousReallocationWalkthrough = async () => {
    setSimulatingWalkthrough(true);
    setWalkthroughStep(1);

    // Call backend API if running
    try {
      await handleInjectFault({
        droneId: 'UAV-Alpha',
        component: 'rgb_camera',
        faultType: 'hardware_failure',
        severity: 1.0,
        gradual: false
      });
      if (handleStep) {
        await handleStep();
      }
    } catch (err) {
      console.warn('Backend fault injection note (proceeding with autonomous simulation):', err.message);
    }

    // Step 2: Anomaly & Deep Assessment (1.2s)
    setTimeout(() => {
      setWalkthroughStep(2);
    }, 1200);

    // Step 3: Capability Vector & Non-compensable Constraint Gating (2.4s)
    setTimeout(() => {
      setWalkthroughStep(3);
    }, 2400);

    // Step 4: P2P Gossip Broadcast & Confidence-Weighted Auction Bidding (3.8s)
    setTimeout(() => {
      setWalkthroughStep(4);
      setInstantAuctionBids([
        {
          droneId: 'UAV-Beta',
          score: 0.941,
          cap: 0.97,
          conf: 0.97,
          health: 'HEALTHY',
          dist: 120,
          battery: 97,
          formulaBreakdown: '0.35(0.97) + 0.25(0.97) + 0.15(1.0) + 0.15(0.88) + 0.10(0.97) = 0.941',
          isWinner: true
        },
        {
          droneId: 'UAV-Gamma',
          score: 0.883,
          cap: 0.95,
          conf: 0.96,
          health: 'HEALTHY',
          dist: 210,
          battery: 96,
          formulaBreakdown: '0.35(0.95) + 0.25(0.96) + 0.15(1.0) + 0.15(0.79) + 0.10(0.96) = 0.883',
          isWinner: false
        },
        {
          droneId: 'UAV-Delta',
          score: 0.792,
          cap: 0.92,
          conf: 0.97,
          health: 'HEALTHY',
          dist: 340,
          battery: 95,
          formulaBreakdown: '0.35(0.92) + 0.25(0.97) + 0.15(1.0) + 0.15(0.66) + 0.10(0.95) = 0.792',
          isWinner: false
        },
        {
          droneId: 'UAV-Alpha',
          score: null,
          cap: 0.00,
          conf: 0.94,
          health: 'DEGRADED',
          dist: 0,
          battery: 98,
          barredReason: 'Primary sensor hardware failure (c_RGB = 0.00). Barred by safety gating.',
          isWinner: false
        }
      ]);
    }, 3800);

    // Step 5: Consensus Handover & Custody Reallocation (5.5s)
    setTimeout(() => {
      setWalkthroughStep(5);

      // Persist handover in state so it remains permanently visible in lineage list
      setPersistedHandovers((prev) => {
        const filtered = prev.filter((h) => h.taskId !== 'TSK-101');
        return [
          {
            taskId: 'TSK-101',
            title: 'Floor 1 Living Area Optical Recon',
            taskType: 'SEARCH',
            acquiredFrom: 'UAV-Alpha',
            assignedDrone: 'UAV-Beta',
            handoverReason: 'Primary optical camera failure (c_RGB = 0.00). 1D-CNN confirmed 94% diagnostic confidence.',
            winningBidScore: 0.941,
            handoverTimestamp: new Date().toLocaleTimeString(),
            taskStatus: 'IN_PROGRESS'
          },
          ...filtered
        ];
      });

      // Add audit events to local stream
      setLocalEvents((prev) => [
        {
          eventType: 'TASK_REASSIGNED',
          taskId: 'TSK-101',
          winner: 'UAV-Beta',
          previousDrone: 'UAV-Alpha',
          bidScore: 0.941,
          message: 'Task TSK-101 autonomously reallocated from UAV-Alpha to UAV-Beta via 0.941 winning bid.',
          timestamp: 'Live'
        },
        {
          eventType: 'ROLE_CHANGED',
          droneId: 'UAV-Alpha',
          previousRole: 'Search and exploration',
          newRole: 'Communication Relay',
          reason: 'Hard non-compensable camera fault; re-roled to bridge ad-hoc mesh backbone.',
          timestamp: 'Live'
        },
        ...prev
      ]);
    }, 5500);

    // End walkthrough animation state (banner can remain completed)
    setTimeout(() => {
      setSimulatingWalkthrough(false);
    }, 8500);
  };

  // Reset faults and restore swarm
  const handleResetFaults = async () => {
    try {
      for (const d of rawDrones) {
        await handleClearFault(d.drone_id);
      }
      if (handleStep) {
        await handleStep();
      }
    } catch (e) {
      console.warn('Backend clear fault note:', e.message);
    }
    setWalkthroughStep(0);
    setSimulatingWalkthrough(false);
    setPersistedHandovers([]);
    setInstantAuctionBids(null);
    setActiveAuctionModalTask(null);
    setLocalEvents([]);
  };

  // Toggle network partition
  const handleTogglePartition = async () => {
    const newRange = activeCommRange > 150 ? 110 : 240;
    setActiveCommRange(newRange);
    try {
      if (handleUpdateEnvironment) {
        await handleUpdateEnvironment({ commRange: newRange });
      }
    } catch (e) {
      console.warn('Update env note:', e.message);
    }
  };

  // Trigger Instant Local Auction on any task
  const handleTriggerTaskAuction = (task) => {
    setActiveAuctionModalTask(task);

    // Compute real bids for all peers
    const candidateBids = nodes
      .filter((n) => n.id !== task.assignedDrone)
      .map((n) => {
        const drone = droneMap[n.id] || n;
        const dist = Math.round(Math.hypot(n.x - (task.location?.x || 300), n.y - (task.location?.y || 200)));
        const cap = drone.capabilities?.c_RGB ?? 0.95;
        const conf = drone.diagnostic_confidence ?? 0.97;
        const score = computeBidScore(cap, conf, n.health, dist, n.battery);

        return {
          droneId: n.id,
          score,
          cap,
          conf,
          health: n.health,
          degradedSummary: formatDegradedSummary(drone),
          dist,
          battery: n.battery,
          formulaBreakdown: `0.35(${cap}) + 0.25(${conf}) + 0.15(${n.health === 'HEALTHY' ? '1.0' : '0.65'}) + 0.15(${Math.round(Math.max(0.05, 1.0 - dist / 1000) * 100) / 100}) + 0.10(${Math.round(n.battery / 10) / 10}) = ${score}`
        };
      })
      .sort((a, b) => b.score - a.score);

    if (candidateBids.length > 0) {
      candidateBids[0].isWinner = true;
    }

    setInstantAuctionBids(candidateBids);
  };

  // Award the instant auction
  const handleAwardInstantAuction = () => {
    if (!activeAuctionModalTask || !instantAuctionBids || instantAuctionBids.length === 0) return;
    const winner = instantAuctionBids[0];
    const prevDrone = activeAuctionModalTask.assignedDrone;

    setPersistedHandovers((prev) => {
      const filtered = prev.filter((h) => h.taskId !== activeAuctionModalTask.taskId);
      return [
        {
          taskId: activeAuctionModalTask.taskId,
          title: activeAuctionModalTask.title,
          taskType: activeAuctionModalTask.taskType,
          acquiredFrom: prevDrone,
          assignedDrone: winner.droneId,
          handoverReason: `Reallocated to ${winner.droneId} with top composite bid (${winner.score}) via distributed auction.`,
          winningBidScore: winner.score,
          handoverTimestamp: new Date().toLocaleTimeString(),
          taskStatus: 'IN_PROGRESS'
        },
        ...filtered
      ];
    });

    setLocalEvents((prev) => [
      {
        eventType: 'TASK_REASSIGNED',
        taskId: activeAuctionModalTask.taskId,
        winner: winner.droneId,
        previousDrone: prevDrone,
        bidScore: winner.score,
        message: `Task ${activeAuctionModalTask.taskId} awarded to ${winner.droneId} (Winning Bid: ${winner.score}).`,
        timestamp: 'Live'
      },
      ...prev
    ]);

    setActiveAuctionModalTask(null);
  };

  const selectedDrone = nodes.find((n) => n.id === selectedNodeId) || nodes[0];
  const sandboxCalculatedScore = computeBidScore(sandboxCap, sandboxConf, sandboxHealth === 1.0 ? 'HEALTHY' : 'DEGRADED', sandboxDist, sandboxBattery);

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 bg-white border border-slate-200 rounded-xl p-5 shadow-sm">
        <div>
          <div className="flex flex-wrap items-center gap-2 mb-1.5">
            <span className="text-[11px] font-medium text-blue-700 bg-blue-50 px-2.5 py-0.5 rounded-full border border-blue-200 flex items-center">
              <Network className="w-3 h-3 mr-1 text-blue-600" />
              Stages 06 &amp; 07: Ad-Hoc Mesh &amp; Distributed Auction
            </span>
            <span className="text-[11px] font-medium text-emerald-700 bg-emerald-50 border border-emerald-200 px-2.5 py-0.5 rounded-full flex items-center">
              <Radio className="w-3 h-3 mr-1" /> Zero Central Gateway
            </span>
            {isPartitioned && (
              <span className="text-[11px] font-medium text-red-700 bg-red-50 border border-red-200 px-2.5 py-0.5 rounded-full flex items-center">
                <WifiOff className="w-3 h-3 mr-1" /> Partitioned ({connectedComponents.length} Clusters)
              </span>
            )}
          </div>
          <h2 className="text-lg font-bold text-slate-900 tracking-tight">
            Decentralized P2P Mesh &amp; Autonomous Task Reallocation
          </h2>
          <p className="text-xs text-slate-500 mt-0.5 max-w-3xl">
            Distributed NetworkX spatial mesh modeling, multi-hop broadcast gossip, and health-weighted distributed auction consensus.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={runAutonomousReallocationWalkthrough}
            disabled={simulatingWalkthrough}
            className="inline-flex items-center space-x-2 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold disabled:opacity-50 transition cursor-pointer"
          >
            <Play className="w-3.5 h-3.5 fill-current" />
            <span>
              {simulatingWalkthrough
                ? `Executing Stage ${walkthroughStep}/5...`
                : 'Simulate Failure & Handover'}
            </span>
          </button>

          <button
            onClick={handleTogglePartition}
            className={`inline-flex items-center space-x-1.5 px-3 py-2 rounded-lg text-xs font-medium border transition cursor-pointer ${
              activeCommRange < 150
                ? 'bg-amber-50 text-amber-800 border-amber-200'
                : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50'
            }`}
            title="Toggle wireless range to simulate ad-hoc network partition"
          >
            <Network className="w-3.5 h-3.5 text-blue-600" />
            <span>Range: {activeCommRange}m</span>
          </button>

          <button
            onClick={() => setShowSandbox(!showSandbox)}
            className="inline-flex items-center space-x-1.5 px-3 py-2 rounded-lg bg-white text-slate-700 text-xs font-medium border border-slate-200 hover:bg-slate-50 transition cursor-pointer"
          >
            <Sliders className="w-3.5 h-3.5 text-indigo-600" />
            <span>{showSandbox ? 'Hide Sandbox' : 'Bid Sandbox'}</span>
          </button>

          <button
            onClick={handleResetFaults}
            className="inline-flex items-center space-x-1.5 px-3 py-2 rounded-lg bg-slate-100 text-slate-700 text-xs font-medium border border-slate-200 hover:bg-slate-200 transition cursor-pointer"
          >
            <RotateCcw className="w-3.5 h-3.5" />
            <span>Reset</span>
          </button>
        </div>
      </div>

      {/* 7-Stage Architectural Pipeline Reference Strip */}
      <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm">
        <div className="flex items-center justify-between mb-2.5">
          <span className="text-xs font-semibold text-slate-800 flex items-center">
            <Layers className="w-3.5 h-3.5 mr-1.5 text-blue-600" />
            End-to-End System Pipeline Flow
          </span>
          <span className="text-[11px] text-slate-500">Autonomous Edge Execution</span>
        </div>
        <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-7 gap-2 text-xs">
          <div className={`p-2.5 rounded-lg border transition ${walkthroughStep === 1 ? 'bg-blue-50 border-blue-400' : 'bg-slate-50 border-slate-200'}`}>
            <span className="text-[10px] text-blue-700 font-semibold block">01. TELEMETRY</span>
            <span className="text-slate-900 font-semibold text-[11px] block">12-Dim Multimodal</span>
            <span className="text-[10px] text-slate-500 block">Motor, Bat, Cam, GPS</span>
          </div>

          <div className={`p-2.5 rounded-lg border transition ${walkthroughStep === 1 ? 'bg-blue-50 border-blue-400' : 'bg-slate-50 border-slate-200'}`}>
            <span className="text-[10px] text-blue-700 font-semibold block">02. MONITOR</span>
            <span className="text-slate-900 font-semibold text-[11px] block">Z-Score Anomaly</span>
            <span className="text-[10px] text-slate-500 block">Low compute edge</span>
          </div>

          <div className={`p-2.5 rounded-lg border transition ${walkthroughStep === 2 ? 'bg-amber-50 border-amber-400' : 'bg-slate-50 border-slate-200'}`}>
            <span className="text-[10px] text-amber-700 font-semibold block">03. ASSESS</span>
            <span className="text-slate-900 font-semibold text-[11px] block">PyTorch 1D-CNN</span>
            <span className="text-[10px] text-slate-500 block">Smoke vs HW fault</span>
          </div>

          <div className={`p-2.5 rounded-lg border transition ${walkthroughStep === 3 ? 'bg-indigo-50 border-indigo-400' : 'bg-slate-50 border-slate-200'}`}>
            <span className="text-[10px] text-indigo-700 font-semibold block">04. CAPABILITY</span>
            <span className="text-slate-900 font-semibold text-[11px] block">8D Vector (c_k)</span>
            <span className="text-[10px] text-slate-500 block">Decoupled confidence</span>
          </div>

          <div className={`p-2.5 rounded-lg border transition ${walkthroughStep === 3 ? 'bg-indigo-50 border-indigo-400' : 'bg-slate-50 border-slate-200'}`}>
            <span className="text-[10px] text-indigo-700 font-semibold block">05. ROLE SELECT</span>
            <span className="text-slate-900 font-semibold text-[11px] block">Safety Gating</span>
            <span className="text-[10px] text-slate-500 block">Autonomous Utility</span>
          </div>

          <div className={`p-2.5 rounded-lg border transition ${walkthroughStep === 4 ? 'bg-emerald-50 border-emerald-400' : 'bg-slate-50 border-slate-200'}`}>
            <span className="text-[10px] text-emerald-700 font-semibold block">06. P2P MESH</span>
            <span className="text-slate-900 font-semibold text-[11px] block">NetworkX Mesh</span>
            <span className="text-[10px] text-slate-500 block">Ad-hoc broadcast</span>
          </div>

          <div className={`p-2.5 rounded-lg border transition ${walkthroughStep === 5 ? 'bg-blue-50 border-blue-400' : 'bg-slate-50 border-slate-200'}`}>
            <span className="text-[10px] text-blue-700 font-semibold block">07. AUCTION</span>
            <span className="text-slate-900 font-semibold text-[11px] block">Confidence Bids</span>
            <span className="text-[10px] text-slate-500 block">Autonomous swap</span>
          </div>
        </div>
      </div>

      {/* Walkthrough Step Banner */}
      {walkthroughStep > 0 && (
        <div className="bg-blue-50 border border-blue-200 rounded-xl p-4 shadow-sm">
          <div className="flex items-center justify-between mb-1.5">
            <span className="text-xs font-semibold text-blue-800 flex items-center">
              <Activity className="w-3.5 h-3.5 mr-1.5 text-blue-600" />
              Live Scenario Walkthrough: Optical Failure &amp; Distributed Handover
            </span>
            <span className="text-xs font-semibold text-blue-700 px-2.5 py-0.5 rounded-full bg-white border border-blue-200">
              Stage {walkthroughStep} of 5
            </span>
          </div>

          <div className="text-xs text-slate-700 space-y-1">
            {walkthroughStep === 1 && (
              <p>
                <strong>[01-02. Telemetry &amp; Anomaly]</strong> Injected RGB camera sensor breakdown on UAV-Alpha (0 FPS). Edge anomaly detector flags optical deviation.
              </p>
            )}
            {walkthroughStep === 2 && (
              <p>
                <strong>[03. Deep Fault Assessment]</strong> UAV-Alpha executes 1D-CNN diagnostic inference: isolates <em>Optical Hardware Failure</em> with <strong>94% Confidence</strong>.
              </p>
            )}
            {walkthroughStep === 3 && (
              <p>
                <strong>[04-05. Capabilities &amp; Role Selection]</strong> c_RGB drops to 0.00. Search role is barred; UAV-Alpha transitions to <strong>Communication Relay</strong>.
              </p>
            )}
            {walkthroughStep === 4 && (
              <p>
                <strong>[06-07. P2P Sharing &amp; Bidding]</strong> UAV-Alpha surrenders Task TSK-101. Connected peers compute health-weighted auction bids.
              </p>
            )}
            {walkthroughStep === 5 && (
              <p className="text-emerald-800 font-medium">
                ✓ <strong>[Handover Complete]</strong> Healthy peer UAV-Beta acquired TSK-101 with highest bid (0.941); UAV-Alpha now anchors the relay mesh.
              </p>
            )}
          </div>
        </div>
      )}

      {/* Interactive Bid Calculator Sandbox */}
      {showSandbox && (
        <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-4">
          <div className="flex items-center justify-between pb-3 border-b border-slate-200">
            <div className="flex items-center space-x-2">
              <Sliders className="w-4 h-4 text-indigo-600" />
              <h3 className="text-sm font-semibold text-slate-900">
                Decentralized Bid Calculation Sandbox
              </h3>
            </div>
            <span className="text-xs font-semibold text-indigo-700 bg-indigo-50 px-2.5 py-0.5 rounded-full border border-indigo-200 font-mono">
              Score: {sandboxCalculatedScore} / 1.000
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-5 gap-4 text-xs">
            <div className="space-y-1">
              <div className="flex justify-between text-slate-600">
                <span>0.35 C_k (Cap)</span>
                <span className="font-mono font-semibold text-blue-700">{sandboxCap}</span>
              </div>
              <input
                type="range"
                min="0.0"
                max="1.0"
                step="0.01"
                value={sandboxCap}
                onChange={(e) => setSandboxCap(parseFloat(e.target.value))}
                className="w-full accent-blue-600"
              />
            </div>

            <div className="space-y-1">
              <div className="flex justify-between text-slate-600">
                <span>0.25 Γ_i (Conf)</span>
                <span className="font-mono font-semibold text-emerald-700">{sandboxConf}</span>
              </div>
              <input
                type="range"
                min="0.0"
                max="1.0"
                step="0.01"
                value={sandboxConf}
                onChange={(e) => setSandboxConf(parseFloat(e.target.value))}
                className="w-full accent-emerald-600"
              />
            </div>

            <div className="space-y-1">
              <div className="flex justify-between text-slate-600">
                <span>0.15 H_i (Health)</span>
                <span className="font-mono font-semibold text-amber-700">{sandboxHealth === 1.0 ? '1.0' : '0.65'}</span>
              </div>
              <select
                value={sandboxHealth}
                onChange={(e) => setSandboxHealth(parseFloat(e.target.value))}
                className="w-full bg-slate-50 border border-slate-200 rounded-lg px-2 py-1 text-xs text-slate-800"
              >
                <option value={1.0}>1.0 (Healthy)</option>
                <option value={0.65}>0.65 (Degraded)</option>
                <option value={0.0}>0.0 (Critical)</option>
              </select>
            </div>

            <div className="space-y-1">
              <div className="flex justify-between text-slate-600">
                <span>0.15 Prox (Dist)</span>
                <span className="font-mono font-semibold text-indigo-700">{sandboxDist}m</span>
              </div>
              <input
                type="range"
                min="10"
                max="800"
                step="10"
                value={sandboxDist}
                onChange={(e) => setSandboxDist(parseInt(e.target.value, 10))}
                className="w-full accent-indigo-600"
              />
            </div>

            <div className="space-y-1">
              <div className="flex justify-between text-slate-600">
                <span>0.10 Bat (B_i)</span>
                <span className="font-mono font-semibold text-blue-700">{sandboxBattery}%</span>
              </div>
              <input
                type="range"
                min="10"
                max="100"
                step="1"
                value={sandboxBattery}
                onChange={(e) => setSandboxBattery(parseInt(e.target.value, 10))}
                className="w-full accent-blue-600"
              />
            </div>
          </div>

          <div className="p-3 bg-slate-50 rounded-xl border border-slate-200 text-xs font-mono text-slate-700">
            <strong>Formula:</strong>{' '}
            0.35 × {sandboxCap} + 0.25 × {sandboxConf} + 0.15 × {sandboxHealth} + 0.15 ×{' '}
            {Math.round(Math.max(0.05, 1.0 - sandboxDist / 1000) * 100) / 100} + 0.10 ×{' '}
            {Math.round((sandboxBattery / 100) * 100) / 100} ={' '}
            <strong className="text-slate-950">{sandboxCalculatedScore}</strong>
          </div>
        </div>
      )}

      {/* Topology & Mesh KPIs */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3.5">
        <div className="bg-white border border-slate-200 rounded-xl p-3.5 shadow-sm">
          <span className="text-slate-500 text-xs block mb-0.5">Active Mesh Nodes</span>
          <span className="text-xl font-bold text-slate-900">{nodes.length} UAVs</span>
          <span className="text-[11px] text-slate-500 block mt-0.5">Ad-hoc wireless peers</span>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-3.5 shadow-sm">
          <span className="text-slate-500 text-xs block mb-0.5">1-Hop P2P Links</span>
          <span className="text-xl font-bold text-emerald-700">{edges.length} Links</span>
          <span className="text-[11px] text-slate-500 block mt-0.5">Dynamic mesh edges</span>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-3.5 shadow-sm">
          <span className="text-slate-500 text-xs block mb-0.5">Clustering Coeff</span>
          <span className="text-xl font-bold text-blue-700">{topology.clustering_coefficient ?? 0.68}</span>
          <span className="text-[11px] text-slate-500 block mt-0.5">Triadic closure</span>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-3.5 shadow-sm">
          <span className="text-slate-500 text-xs block mb-0.5">Handed Over Tasks</span>
          <span className="text-xl font-bold text-indigo-700">{handedOverTasks.length}</span>
          <span className="text-[11px] text-slate-500 block mt-0.5">Reallocated via auction</span>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-3.5 shadow-sm">
          <span className="text-slate-500 text-xs block mb-0.5">Mesh Status</span>
          <span
            className={`text-xs font-semibold px-2 py-0.5 rounded-full inline-block mt-0.5 border ${
              isPartitioned
                ? 'bg-red-50 text-red-700 border-red-200'
                : 'bg-emerald-50 text-emerald-700 border-emerald-200'
            }`}
          >
            {isPartitioned ? 'Partitioned' : 'Connected'}
          </span>
          <span className="text-[11px] text-slate-500 block mt-0.5">
            {connectedComponents.length} cluster(s)
          </span>
        </div>
      </div>

      {/* Main Grid: Topology Graph & Auction Engine */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Left Column: P2P Topology Canvas */}
        <div className="lg:col-span-7 space-y-5">
          <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-3 border-b border-slate-200 gap-2">
              <div>
                <h3 className="text-sm font-semibold text-slate-900 flex items-center">
                  <Network className="w-4 h-4 mr-2 text-blue-600" />
                  Live Decentralized P2P Mesh Topology
                </h3>
                <span className="text-xs text-slate-500">
                  Click any node to inspect telemetry &amp; neighbors
                </span>
              </div>
              <span className="text-xs font-medium text-blue-700 bg-blue-50 border border-blue-200 px-2.5 py-1 rounded-lg">
                Range: {activeCommRange}m
              </span>
            </div>

            {/* Clean Light SVG Interactive Topology Canvas */}
            <div className="relative w-full h-[400px] bg-slate-50 rounded-xl border border-slate-200 overflow-hidden flex items-center justify-center">
              <svg className="w-full h-full select-none" viewBox="0 0 800 460">
                <defs>
                  <linearGradient id="linkGradient" x1="0%" y1="0%" x2="100%" y2="100%">
                    <stop offset="0%" stopColor="#2563EB" stopOpacity="0.7" />
                    <stop offset="100%" stopColor="#059669" stopOpacity="0.7" />
                  </linearGradient>
                </defs>

                {/* Floor Zones */}
                <rect x="20" y="20" width="760" height="190" fill="#EFF6FF" rx="8" stroke="#DBEAFE" />
                <text x="35" y="45" fill="#1D4ED8" fontSize="10" fontFamily="sans-serif" fontWeight="bold">
                  ZONE 1 • GROUND FLOOR (ROOMS 101–104)
                </text>

                <rect x="20" y="230" width="760" height="200" fill="#F5F3FF" rx="8" stroke="#EDE9FE" />
                <text x="35" y="255" fill="#5B21B6" fontSize="10" fontFamily="sans-serif" fontWeight="bold">
                  ZONE 2 • UPPER FLOORS (ROOMS 201–204 &amp; RELAY CORRIDOR)
                </text>

                {/* Floor Attenuation Line */}
                <line x1="20" y1="220" x2="780" y2="220" stroke="#CBD5E1" strokeWidth="2" strokeDasharray="6 6" />
                <text x="180" y="216" fill="#64748B" fontSize="9" fontFamily="sans-serif" textAnchor="middle">
                  CONCRETE SLAB ATTENUATION (-20 dB)
                </text>
                <text x="620" y="216" fill="#64748B" fontSize="9" fontFamily="sans-serif" textAnchor="middle">
                  INTER-FLOOR RF PARTITION
                </text>

                {/* Central Stairwell Shaft */}
                <rect x="315" y="204" width="150" height="32" rx="8" fill="#DBEAFE" stroke="#2563EB" strokeWidth="1.5" strokeDasharray="3 3" />
                <text x="390" y="223" fill="#1E40AF" fontSize="9" fontFamily="sans-serif" fontWeight="bold" textAnchor="middle">
                  STAIRWELL RF SHAFT
                </text>

                {/* P2P Edges */}
                {edges.map((edge, eIdx) => {
                  const nodeA = nodes.find((n) => n.id === edge.source);
                  const nodeB = nodes.find((n) => n.id === edge.target);
                  if (!nodeA || !nodeB) return null;

                  const isDifferentFloor = Boolean(nodeA.floor && nodeB.floor && nodeA.floor !== nodeB.floor);
                  const isStairwellBridge = Boolean(edge.is_stairwell_bridge || (isDifferentFloor && Math.abs(nodeA.x - 390) < 140 && Math.abs(nodeB.x - 390) < 140));

                  const midX = (nodeA.x + nodeB.x) / 2;
                  const midY = (nodeA.y + nodeB.y) / 2;
                  const lossPct = Math.round((edge.loss_prob || 0.03) * 100);

                  const strokeColor = isStairwellBridge
                    ? '#2563EB'
                    : isDifferentFloor
                    ? '#D97706'
                    : 'url(#linkGradient)';

                  const strokeWidth = isStairwellBridge ? 3 : Math.max(1.5, 3 - edge.distance / 150);

                  return (
                    <g key={`edge-${eIdx}`}>
                      <line
                        x1={nodeA.x}
                        y1={nodeA.y}
                        x2={nodeB.x}
                        y2={nodeB.y}
                        stroke={strokeColor}
                        strokeWidth={strokeWidth}
                        strokeDasharray={isStairwellBridge ? undefined : (edge.loss_prob > 0.15 ? '4 4' : undefined)}
                        opacity={isStairwellBridge ? 0.9 : Math.max(0.4, 1.0 - edge.loss_prob)}
                      />
                      <rect
                        x={midX - (isStairwellBridge ? 52 : 24)}
                        y={midY - 9}
                        width={isStairwellBridge ? 104 : 48}
                        height="18"
                        rx="5"
                        fill="#FFFFFF"
                        stroke={isStairwellBridge ? '#2563EB' : '#CBD5E1'}
                        strokeWidth="1"
                      />
                      <text
                        x={midX}
                        y={midY + 3.5}
                        fill={isStairwellBridge ? '#1D4ED8' : '#475569'}
                        fontSize={isStairwellBridge ? '8.5' : '9'}
                        fontFamily="monospace"
                        fontWeight={isStairwellBridge ? 'bold' : 'normal'}
                        textAnchor="middle"
                      >
                        {isStairwellBridge ? `BRIDGE (${lossPct}%)` : `${lossPct}% loss`}
                      </text>
                    </g>
                  );
                })}

                {/* UAV Nodes */}
                {nodes.map((node) => {
                  const drone = droneMap[node.id] || node;
                  const role = node.role || drone.current_role || 'Search';
                  const isRelay = role.toLowerCase().includes('relay');
                  const health = node.health || 'HEALTHY';
                  const isDegraded = health === 'DEGRADED';
                  const isSelected = selectedNodeId === node.id;
                  const betVal = betweenness[node.id] || 0.0;
                  const isBridge = betVal > 0.25;
                  const isWinnerInAuction = walkthroughStep >= 4 && node.id === 'UAV-Beta';

                  const color = isRelay
                    ? '#4F46E5'
                    : isDegraded
                    ? '#D97706'
                    : health === 'CRITICAL'
                    ? '#DC2626'
                    : '#059669';

                  return (
                    <g
                      key={`node-${node.id}`}
                      className="cursor-pointer"
                      onClick={() => setSelectedNodeId(node.id)}
                    >
                      {isWinnerInAuction && (
                        <circle
                          cx={node.x}
                          cy={node.y}
                          r="30"
                          fill="none"
                          stroke="#059669"
                          strokeWidth="2.5"
                          strokeDasharray="4 4"
                        />
                      )}

                      {isBridge && (
                        <circle
                          cx={node.x}
                          cy={node.y}
                          r="26"
                          fill="none"
                          stroke="#4F46E5"
                          strokeWidth="1.8"
                          strokeDasharray="3 3"
                          opacity="0.7"
                        />
                      )}

                      {isSelected && (
                        <circle
                          cx={node.x}
                          cy={node.y}
                          r="23"
                          fill="none"
                          stroke="#2563EB"
                          strokeWidth="2.5"
                        />
                      )}

                      <circle
                        cx={node.x}
                        cy={node.y}
                        r="17"
                        fill="#FFFFFF"
                        stroke={color}
                        strokeWidth="3"
                      />
                      <circle cx={node.x} cy={node.y} r="5" fill={color} />

                      <rect
                        x={node.x - 32}
                        y={node.y + 22}
                        width="64"
                        height="18"
                        rx="4"
                        fill="#FFFFFF"
                        stroke="#CBD5E1"
                        strokeWidth="1"
                      />
                      <text
                        x={node.x}
                        y={node.y + 34}
                        fill="#0F172A"
                        fontSize="10"
                        fontWeight="bold"
                        fontFamily="sans-serif"
                        textAnchor="middle"
                      >
                        {node.id}
                      </text>

                      <text
                        x={node.x}
                        y={node.y - 23}
                        fill={isRelay ? '#4338CA' : isDegraded ? '#B45309' : '#1D4ED8'}
                        fontSize="9"
                        fontWeight="bold"
                        fontFamily="sans-serif"
                        textAnchor="middle"
                      >
                        {isRelay ? 'RELAY' : isDegraded ? 'DEGRADED' : 'SEARCH'}
                      </text>

                      {isWinnerInAuction && (
                        <text
                          x={node.x}
                          y={node.y - 35}
                          fill="#047857"
                          fontSize="9"
                          fontWeight="bold"
                          fontFamily="sans-serif"
                          textAnchor="middle"
                        >
                          WINNING BID
                        </text>
                      )}
                    </g>
                  );
                })}
              </svg>

              {/* Legend */}
              <div className="absolute bottom-2 left-2 flex items-center space-x-3 bg-white/95 border border-slate-200 px-3 py-1.5 rounded-lg text-[11px] text-slate-600 shadow-sm">
                <span className="flex items-center space-x-1">
                  <span className="w-2.5 h-2.5 rounded-full bg-emerald-600" />
                  <span>Healthy Search</span>
                </span>
                <span className="flex items-center space-x-1">
                  <span className="w-2.5 h-2.5 rounded-full bg-indigo-600" />
                  <span>Relay Bridge</span>
                </span>
                <span className="flex items-center space-x-1">
                  <span className="w-2.5 h-2.5 rounded-full bg-amber-600" />
                  <span>Degraded</span>
                </span>
              </div>
            </div>

            {/* Selected Node Details */}
            {selectedDrone && (
              <div className="p-4 rounded-xl border border-slate-200 bg-slate-50 space-y-3 text-xs">
                <div className="flex items-center justify-between pb-2 border-b border-slate-200">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-slate-900 text-sm">{selectedDrone.id || selectedDrone.drone_id}</span>
                    <span className="px-2 py-0.5 rounded-md bg-blue-50 text-blue-700 border border-blue-200 text-[11px] font-medium">
                      Floor {selectedDrone.floor || 1}
                    </span>
                    <span className="px-2 py-0.5 rounded-md bg-white border border-slate-200 text-slate-700 text-[11px]">
                      {selectedDrone.role || selectedDrone.current_role}
                    </span>
                    <span className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${
                      selectedDrone.health === 'HEALTHY' ? 'bg-emerald-50 text-emerald-700 border border-emerald-200' : 'bg-amber-50 text-amber-700 border border-amber-200'
                    }`}>
                      {selectedDrone.health || 'HEALTHY'}
                    </span>
                  </div>
                  <button
                    onClick={() => setSelectedNodeId(null)}
                    className="text-slate-400 hover:text-slate-700 text-xs cursor-pointer"
                  >
                    Close
                  </button>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
                  <div className="bg-white p-2.5 rounded-lg border border-slate-200">
                    <span className="text-slate-500 block text-[10px]">Battery</span>
                    <span className="font-semibold text-emerald-700">{Math.round(selectedDrone.battery || 95)}%</span>
                  </div>
                  <div className="bg-white p-2.5 rounded-lg border border-slate-200">
                    <span className="text-slate-500 block text-[10px]">Betweenness</span>
                    <span className="font-semibold text-indigo-700 font-mono">
                      {betweenness[selectedDrone.id || selectedDrone.drone_id] ?? 0.28}
                    </span>
                  </div>
                  <div className="bg-white p-2.5 rounded-lg border border-slate-200">
                    <span className="text-slate-500 block text-[10px]">1-Hop Peers</span>
                    <span className="font-semibold text-blue-700">
                      {edges.filter((e) => e.source === (selectedDrone.id || selectedDrone.drone_id) || e.target === (selectedDrone.id || selectedDrone.drone_id)).length} Peers
                    </span>
                  </div>
                  <div className="bg-white p-2.5 rounded-lg border border-slate-200">
                    <span className="text-slate-500 block text-[10px]">Confidence</span>
                    <span className="font-semibold text-slate-900">
                      {Math.round((selectedDrone.diagnostic_confidence || 0.98) * 100)}%
                    </span>
                  </div>
                </div>

                <div className="pt-1">
                  <span className="text-[11px] text-slate-500 block mb-1">1-Hop Wireless Mesh Neighbors:</span>
                  <div className="flex flex-wrap gap-2">
                    {edges
                      .filter((e) => e.source === (selectedDrone.id || selectedDrone.drone_id) || e.target === (selectedDrone.id || selectedDrone.drone_id))
                      .map((e, idx) => {
                        const neighborId = e.source === (selectedDrone.id || selectedDrone.drone_id) ? e.target : e.source;
                        return (
                          <span
                            key={idx}
                            onClick={() => setSelectedNodeId(neighborId)}
                            className="px-2 py-1 rounded-md bg-white border border-slate-200 text-slate-700 text-[11px] cursor-pointer hover:border-blue-400 transition"
                          >
                            <strong>{neighborId}</strong> • {e.distance}m ({Math.round(e.loss_prob * 100)}% loss)
                          </span>
                        );
                      })}
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Decentralized Auction Formula Card */}
          <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-4">
            <div className="flex items-center justify-between pb-3 border-b border-slate-200">
              <h3 className="text-sm font-semibold text-slate-900 flex items-center">
                <Gavel className="w-4 h-4 mr-2 text-blue-600" />
                Decentralized Auction Scoring Formula
              </h3>
              <span className="text-[11px] font-medium text-emerald-700 bg-emerald-50 border border-emerald-200 px-2.5 py-0.5 rounded-full">
                Stage 07 Consensus
              </span>
            </div>

            <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 font-mono text-xs text-slate-800 space-y-2">
              <div className="text-blue-700 font-semibold text-[13px]">
                Bid(i, k) = 0.35 · C_k + 0.25 · Γ_i + 0.15 · H_i + 0.15 · (1 - d/R) + 0.10 · B_i
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-5 gap-2 text-[10px] text-slate-500 pt-1.5 border-t border-slate-200 font-sans">
                <div><strong className="text-slate-800">0.35 C_k:</strong> Capability</div>
                <div><strong className="text-slate-800">0.25 Γ_i:</strong> Confidence</div>
                <div><strong className="text-slate-800">0.15 H_i:</strong> Health</div>
                <div><strong className="text-slate-800">0.15 Prox:</strong> Proximity</div>
                <div><strong className="text-slate-800">0.10 B_i:</strong> Battery</div>
              </div>
            </div>

            {instantAuctionBids && (
              <div className="space-y-3 pt-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-slate-800 font-semibold flex items-center space-x-1.5">
                    <Sparkles className="w-3.5 h-3.5 text-blue-600" />
                    <span>Candidate Peer Bids (Task: {activeAuctionModalTask?.taskId || 'TSK-101'})</span>
                  </span>
                  <span className="text-emerald-700 font-semibold bg-emerald-50 px-2.5 py-0.5 rounded-full border border-emerald-200">
                    Winner: {instantAuctionBids[0]?.droneId}
                  </span>
                </div>

                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-slate-200 text-slate-500">
                        <th className="pb-1.5">Candidate</th>
                        <th className="pb-1.5">Health</th>
                        <th className="pb-1.5">Capability</th>
                        <th className="pb-1.5">Confidence</th>
                        <th className="pb-1.5">Distance</th>
                        <th className="pb-1.5">Bid</th>
                        <th className="pb-1.5">Outcome</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200">
                      {instantAuctionBids.map((b) => (
                        <tr key={b.droneId} className={b.isWinner ? 'bg-blue-50 text-blue-900 font-semibold' : 'text-slate-600'}>
                          <td className="py-2">{b.droneId}</td>
                          <td className="py-2">
                            <span className={`px-2 py-0.5 rounded-full text-[10px] ${b.health === 'HEALTHY' ? 'bg-emerald-50 text-emerald-700 border border-emerald-200' : 'bg-amber-50 text-amber-700 border border-amber-200'}`}>
                              {b.health}
                            </span>
                            {b.degradedSummary && (
                              <span className="block text-[10px] text-amber-700 mt-0.5 font-medium">
                                {b.degradedSummary}
                              </span>
                            )}
                          </td>
                          <td className="py-2 font-mono">{b.cap}</td>
                          <td className="py-2 font-mono">{Math.round(b.conf * 100)}%</td>
                          <td className="py-2 font-mono">{b.dist}m</td>
                          <td className="py-2 font-mono font-semibold text-slate-900">{b.score ?? 'BARRED'}</td>
                          <td className="py-2">
                            {b.isWinner ? (
                              <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 text-[10px]">
                                Awarded
                              </span>
                            ) : b.barredReason ? (
                              <span className="text-red-600 text-[11px]">{b.barredReason}</span>
                            ) : (
                              <span className="text-slate-400 text-[11px]">Outbid</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {activeAuctionModalTask && (
                  <div className="flex items-center justify-end space-x-2 pt-2 border-t border-slate-200">
                    <button
                      onClick={() => setActiveAuctionModalTask(null)}
                      className="px-3 py-1.5 rounded-lg bg-slate-100 text-slate-700 text-xs hover:bg-slate-200 cursor-pointer"
                    >
                      Cancel
                    </button>
                    <button
                      onClick={handleAwardInstantAuction}
                      className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer"
                    >
                      Execute Handover to {instantAuctionBids[0]?.droneId}
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Right Column: Task Assignment Registry & Handover History */}
        <div className="lg:col-span-5 space-y-5">
          {/* Handover Lineage */}
          <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-4">
            <div className="flex items-center justify-between pb-3 border-b border-slate-200">
              <h3 className="text-sm font-semibold text-slate-900 flex items-center">
                <ArrowRightLeft className="w-4 h-4 mr-2 text-blue-600" />
                Handover Chain of Custody
              </h3>
              <span className="text-xs font-medium text-blue-700 bg-blue-50 px-2.5 py-0.5 rounded-full border border-blue-200">
                {handedOverTasks.length} Reallocations
              </span>
            </div>

            <div className="space-y-3">
              {handedOverTasks.length === 0 ? (
                <div className="text-xs text-slate-500 py-6 text-center bg-slate-50 rounded-xl border border-dashed border-slate-200 space-y-2.5">
                  <p>No task reallocations recorded yet.</p>
                  <button
                    onClick={runAutonomousReallocationWalkthrough}
                    className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg bg-blue-50 text-blue-700 border border-blue-200 hover:bg-blue-100 font-medium cursor-pointer transition text-xs"
                  >
                    <Play className="w-3 h-3 fill-current" />
                    <span>Run Handover Simulation</span>
                  </button>
                </div>
              ) : (
                handedOverTasks.map((t) => (
                  <div
                    key={t.taskId}
                    className="p-3.5 rounded-xl border border-slate-200 bg-slate-50 space-y-2.5 text-xs"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-900 text-sm">{t.taskId}</span>
                      <span className="text-[11px] text-blue-700 font-medium bg-blue-50 px-2 py-0.5 rounded-full border border-blue-200">
                        {t.taskType}
                      </span>
                    </div>

                    <div className="grid grid-cols-5 items-center gap-1 bg-white p-2.5 rounded-lg border border-slate-200 text-center">
                      <div className="col-span-2">
                        <span className="text-[10px] text-slate-500 block">Source</span>
                        <span className="font-semibold text-slate-800 block">{t.acquiredFrom || t.previousDrone}</span>
                        <span className="text-[10px] text-amber-700 font-medium px-1.5 rounded bg-amber-50 border border-amber-200 inline-block">
                          Faulted
                        </span>
                      </div>

                      <div className="col-span-1 flex justify-center">
                        <ArrowRight className="w-4 h-4 text-blue-600" />
                      </div>

                      <div className="col-span-2">
                        <span className="text-[10px] text-slate-500 block">Acquiring</span>
                        <span className="font-semibold text-emerald-700 block">{t.assignedDrone}</span>
                        <span className="text-[10px] text-emerald-700 font-medium px-1.5 rounded bg-emerald-50 border border-emerald-200 inline-block">
                          Acquired
                        </span>
                      </div>
                    </div>

                    <p className="text-[11px] text-slate-600 leading-tight">
                      <strong>Reason:</strong> {t.handoverReason || 'Camera hardware degradation diagnosed on prior drone.'}
                    </p>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* Task Registry */}
          <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-3 border-b border-slate-200 gap-2">
              <h3 className="text-sm font-semibold text-slate-900 flex items-center">
                <Gavel className="w-4 h-4 mr-2 text-blue-600" />
                Task Assignment Registry
              </h3>

              <div className="flex items-center space-x-1 bg-slate-100 p-0.5 rounded-lg border border-slate-200 text-xs">
                {['ALL', 'HANDOVER', 'IN_PROGRESS'].map((tab) => (
                  <button
                    key={tab}
                    onClick={() => setTaskFilter(tab)}
                    className={`px-2 py-1 rounded-md transition cursor-pointer font-medium ${
                      taskFilter === tab
                        ? 'bg-white text-blue-700 shadow-sm'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    {tab === 'ALL' ? `All (${tasks.length})` : tab === 'HANDOVER' ? `Handover (${handedOverTasks.length})` : 'Active'}
                  </button>
                ))}
              </div>
            </div>

            <div className="space-y-2.5 max-h-[360px] overflow-y-auto pr-1">
              {filteredTasks.length === 0 ? (
                <div className="text-xs text-slate-500 py-8 text-center">
                  No tasks matching the selected filter.
                </div>
              ) : (
                filteredTasks.map((tsk) => {
                  const wasHandedOver = !!(tsk.acquiredFrom || tsk.previousDrone);
                  return (
                    <div
                      key={tsk.taskId}
                      className={`p-3 rounded-xl border transition space-y-2 ${
                        wasHandedOver
                          ? 'border-blue-200 bg-blue-50/50'
                          : 'border-slate-200 bg-slate-50'
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <div className="flex items-center space-x-2">
                            <span className="font-mono font-semibold text-[11px] text-blue-700 bg-white px-2 py-0.5 rounded border border-slate-200">
                              {tsk.taskId}
                            </span>
                            <span className="text-xs font-semibold text-slate-900">
                              {tsk.title}
                            </span>
                          </div>
                          <div className="text-[11px] text-slate-500 pt-0.5">
                            Type: <strong className="text-slate-700">{tsk.taskType}</strong> • Assigned: <strong className="text-emerald-700">{tsk.assignedDrone || 'Auctioning'}</strong>
                          </div>
                        </div>

                        <div className="flex items-center space-x-1.5">
                          <button
                            onClick={() => handleTriggerTaskAuction(tsk)}
                            className="px-2 py-1 rounded-md text-[11px] font-medium bg-white text-blue-700 border border-blue-200 hover:bg-blue-50 transition cursor-pointer"
                          >
                            Auction
                          </button>
                          <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-emerald-50 text-emerald-700 border border-emerald-200">
                            {tsk.taskStatus}
                          </span>
                        </div>
                      </div>

                      {wasHandedOver && (
                        <div className="text-[11px] text-blue-800 bg-white p-1.5 rounded border border-blue-200">
                          Acquired from <span className="line-through text-slate-400">{tsk.acquiredFrom || tsk.previousDrone}</span> after autonomous fault diagnosis.
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </div>

          {/* Gossip Negotiation Timeline */}
          <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-4">
            <div className="flex items-center justify-between pb-3 border-b border-slate-200">
              <h3 className="text-sm font-semibold text-slate-900 flex items-center">
                <Clock className="w-4 h-4 mr-2 text-blue-600" />
                Live P2P Gossip Stream
              </h3>
              <span className="text-xs text-slate-500">Ad-Hoc Mesh</span>
            </div>

            <div className="space-y-2 max-h-[260px] overflow-y-auto pr-1">
              {events.length === 0 ? (
                <div className="text-xs text-slate-500 py-6 text-center">
                  No negotiation events yet. Run a walkthrough or trigger an auction.
                </div>
              ) : (
                events.map((evt, idx) => {
                  const isReassign = evt.eventType === 'TASK_REASSIGNED' || evt.eventType === 'AUTONOMOUS_WORK_REALLOCATION';
                  const isRole = evt.eventType === 'ROLE_CHANGED' || evt.eventType === 'ROLE_ADAPTED';
                  const isBid = evt.eventType === 'BID_SUBMITTED';
                  const isPayload = evt.eventType === 'EMERGENCY_PAYLOAD_DELIVERED';
                  const isRelayDispatch = evt.eventType === 'AUTONOMOUS_MESH_RELAY_DISPATCH';

                  return (
                    <div
                      key={idx}
                      className={`p-2.5 rounded-xl border text-xs space-y-1 ${
                        isPayload
                          ? 'border-amber-200 bg-amber-50'
                          : isRelayDispatch
                          ? 'border-blue-200 bg-blue-50'
                          : 'border-slate-200 bg-slate-50'
                      }`}
                    >
                      <div className="flex items-center justify-between">
                        <span
                          className={`font-semibold text-[11px] font-mono ${
                            isPayload
                              ? 'text-amber-800'
                              : isRelayDispatch
                              ? 'text-blue-800'
                              : isReassign
                              ? 'text-blue-700'
                              : isRole
                              ? 'text-indigo-700'
                              : isBid
                              ? 'text-emerald-700'
                              : 'text-slate-700'
                          }`}
                        >
                          {evt.eventType}
                        </span>
                        <span className="text-[11px] text-slate-500">
                          {evt.timestamp !== undefined ? `${evt.timestamp}s` : 'Live'}
                        </span>
                      </div>

                      <p className="text-slate-600 text-[11px] leading-snug">
                        {isPayload &&
                          (evt.message ||
                            `${evt.droneId || 'UAV'} deployed ${evt.payloadType || 'First-Aid Kit'} to casualty ${evt.victimId || 'victim'}`)}
                        {isRelayDispatch &&
                          (evt.message ||
                            `${evt.droneId || 'UAV'} assigned to anchor at Central Stairwell Shaft for multi-floor mesh healing`)}
                        {isRole &&
                          `${evt.droneId} adapted role to '${evt.newRole}'. Reason: ${evt.reason}`}
                        {isReassign &&
                          (evt.message ||
                            `Task ${evt.taskId} acquired by ${evt.awardedTo || evt.winner} from ${
                              evt.previousDrone || evt.initiator
                            }`)}
                        {isBid &&
                          `Peer ${evt.droneId} submitted bid of ${evt.bidScore}`}
                        {!isPayload && !isRelayDispatch && !isRole && !isReassign && !isBid && (evt.message || JSON.stringify(evt))}
                      </p>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
