import React, { useState, useRef, useEffect } from 'react';
import { useSwarm } from '../context/SwarmContext';
import { CanvasSimulation } from '../simulation/CanvasSimulation';
import { ThreeBuildingSimulation } from '../simulation/ThreeBuildingSimulation';
import {
  Play,
  Pause,
  RotateCcw,
  Wind,
  Radio,
  Activity,
  AlertTriangle,
  CheckCircle2,
  Building,
  Users,
  Award,
  ChevronDown,
  Heart,
  PanelRightClose,
  PanelRightOpen,
  HelpCircle,
  X,
  Cpu,
  Sliders,
  Zap,
  Layers,
  ShieldCheck,
  History,
  Crosshair
} from 'lucide-react';

class SimErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false, error: null };
  }
  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }
  componentDidCatch(error, info) {
    console.error('[SimErrorBoundary] Caught render error:', error, info);
  }
  render() {
    if (this.state.hasError) {
      return (
        <div className="border border-cyan-500/30 rounded-2xl p-6 bg-slate-950 text-center space-y-4">
          <AlertTriangle className="w-8 h-8 text-amber-400 mx-auto" />
          <h3 className="text-base font-bold text-white font-mono">3D Viewport Safe Recovery Mode</h3>
          <p className="text-xs text-slate-400 font-mono">
            {this.state.error?.message || 'A WebGL display condition was safely intercepted.'}
          </p>
          <div className="flex items-center justify-center space-x-3">
            <button
              onClick={() => this.setState({ hasError: false, error: null })}
              className="px-4 py-2 rounded-xl bg-cyan-600 hover:bg-cyan-500 text-white text-xs font-bold font-mono transition"
            >
              Reload 3D Arena
            </button>
            {this.props.onFallback && (
              <button
                onClick={this.props.onFallback}
                className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs font-mono transition"
              >
                Switch to 2D Blueprint
              </button>
            )}
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

export const LiveSimulationPage = () => {
  const {
    simState,
    isRunning,
    simSpeed,
    selectedDroneId,
    setSelectedDroneId,
    selectedDroneState,
    droneCount,
    buildingComplexity,
    swarmIntent,
    setSwarmIntent,
    missionHistory,
    replayIndex,
    scrubToFrame,
    exitReplay,
    minSeparationMeters,
    handleStart,
    handlePause,
    handleReset,
    handleSpeedChange,
    handleUpdateEnvironment,
    handleInjectFault,
    handleClearFault,
    handleIsolateComm
  } = useSwarm();

  // Viewport & Layer State
  const [simulationEngine, setSimulationEngine] = useState('3D_ARENA');
  const [showCoverage, setShowCoverage] = useState(true);
  const [showCommLinks, setShowCommLinks] = useState(true);
  const [showSmoke, setShowSmoke] = useState(true);
  const [showPheromones, setShowPheromones] = useState(true);
  const [showFpvPip, setShowFpvPip] = useState(true);
  const [showTrajectories, setShowTrajectories] = useState(true);
  const [showBeams, setShowBeams] = useState(true);

  // Foxglove-style Collapsible Tabbed Inspector Drawer
  const [drawerOpen, setDrawerOpen] = useState(true);
  const [activeTab, setActiveTab] = useState('NODE'); // 'NODE' | 'FLEET' | 'TRIAGE' | 'ENV'
  const [showInfoModal, setShowInfoModal] = useState(false);

  // Environment & Fault Controls
  const [dustLevel, setDustLevel] = useState(0.15);
  const [commRange, setCommRange] = useState(240);
  const [selectedComponent, setSelectedComponent] = useState('rgb_camera');
  const [faultType, setFaultType] = useState('hardware_failure');
  const [severity] = useState(0.85);
  const [isGradual] = useState(false);
  const [injectStatus, setInjectStatus] = useState(null);

  // Top Bar Dropdowns
  const [openConfigDropdown, setOpenConfigDropdown] = useState(null);
  const configBarRef = useRef(null);

  useEffect(() => {
    const handleClickOutside = (e) => {
      if (configBarRef.current && !configBarRef.current.contains(e.target)) {
        setOpenConfigDropdown(null);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  const drones = simState?.drones || [];
  const env = simState?.environment;
  const numFloors = env?.num_floors || 3;

  const rawVictims = simState?.environment?.victims || [
    { id: 'victim_1', name: 'Trapped Resident in Living Room', floor: 1, triage_tag: 'RED', vital_temp_c: 37.6, pulse_bpm: 98, urgency: 0.94, payload_status: 'DELIVERED', payload_delivered_by: 'UAV-Beta' },
    { id: 'victim_2', name: 'Resident behind Kitchen Cabinets', floor: 1, triage_tag: 'YELLOW', vital_temp_c: 37.0, pulse_bpm: 82, urgency: 0.84, payload_status: 'PENDING' },
    { id: 'victim_3', name: 'Resident in Garage Rubble', floor: 1, triage_tag: 'GREEN', vital_temp_c: 36.8, pulse_bpm: 76, urgency: 0.72, payload_status: 'PENDING' },
    { id: 'victim_4', name: 'Resident in 2F Master Bed Rubble', floor: 2, triage_tag: 'RED', vital_temp_c: 38.1, pulse_bpm: 104, urgency: 0.96, payload_status: 'DELIVERED', payload_delivered_by: 'UAV-Gamma' }
  ];

  const stairwellRelayDrone = drones.find(
    (d) => d.current_role === 'Communication relay' || d.currentRole === 'Communication relay'
  );

  // Management-by-Exception: Find active anomalies/adaptations for the slim alert banner
  const exceptionDrones = drones.filter(
    (d) =>
      (d.operational_status || d.operationalStatus) !== 'HEALTHY' ||
      d.role_adapted ||
      (d.initial_role && d.current_role !== d.initial_role)
  );

  const onDustChange = async (e) => {
    const val = parseFloat(e.target.value);
    setDustLevel(val);
    await handleUpdateEnvironment({ dustLevel: val });
  };

  const onCommRangeChange = async (e) => {
    const val = parseFloat(e.target.value);
    setCommRange(val);
    await handleUpdateEnvironment({ commRange: val });
  };

  const triggerFault = async () => {
    try {
      setInjectStatus('Injecting...');
      await handleInjectFault({
        droneId: selectedDroneId,
        component: selectedComponent,
        faultType,
        severity,
        gradual: isGradual
      });
      setInjectStatus('Fault Injected');
      setTimeout(() => setInjectStatus(null), 2500);
    } catch (err) {
      setInjectStatus('Error: ' + err.message);
      setTimeout(() => setInjectStatus(null), 3000);
    }
  };

  const clearCurrentFault = async () => {
    try {
      await handleClearFault(selectedDroneId, selectedComponent);
      setInjectStatus('Cleared');
      setTimeout(() => setInjectStatus(null), 2000);
    } catch (err) {
      setInjectStatus('Error: ' + err.message);
    }
  };

  const clearAllFaults = async () => {
    for (const d of drones) {
      await handleClearFault(d.drone_id);
    }
  };

  const droneDetails = simState?.detailed_drone_states?.[selectedDroneId] || selectedDroneState;
  const cap = droneDetails?.capabilities || {};
  const diagnosis = droneDetails?.diagnosis;

  return (
    <div className="space-y-3">
      {/* =================================================================== */}
      {/* 1. UNIFIED SLIM TACTICAL COMMAND STRIP (Auterion / FlightHub Style) */}
      {/* =================================================================== */}
      <div
        ref={configBarRef}
        className="relative z-40 bg-slate-900/90 backdrop-blur-xl border border-slate-800 rounded-xl px-3.5 py-2.5 shadow-lg flex flex-wrap items-center justify-between gap-2.5 text-xs font-mono"
      >
        {/* Left: Scenario Config (Fleet & Building Complexity) */}
        <div className="flex flex-wrap items-center gap-2">
          {/* Fleet Size Dropdown */}
          <div className="relative">
            <button
              onClick={() => setOpenConfigDropdown(openConfigDropdown === 'FLEET' ? null : 'FLEET')}
              className={`px-2.5 py-1.5 rounded-lg font-bold border flex items-center space-x-1.5 transition cursor-pointer ${
                openConfigDropdown === 'FLEET'
                  ? 'bg-cyan-950 text-cyan-300 border-cyan-500/50'
                  : 'bg-slate-950 text-slate-300 border-slate-800 hover:border-slate-700'
              }`}
            >
              <Users className="w-3.5 h-3.5 text-cyan-400" />
              <span>{drones.length || droneCount || 6} UAVs</span>
              <ChevronDown className="w-3 h-3 text-slate-500" />
            </button>
            {openConfigDropdown === 'FLEET' && (
              <div className="absolute top-full mt-1.5 left-0 min-w-[180px] bg-slate-950 border border-cyan-500/50 rounded-xl p-1 shadow-2xl z-50 space-y-0.5">
                {[3, 4, 6, 8, 10, 12].map((cnt) => (
                  <button
                    key={cnt}
                    onClick={() => {
                      handleReset(cnt, 42, buildingComplexity);
                      setOpenConfigDropdown(null);
                    }}
                    className={`w-full text-left px-2.5 py-1.5 rounded-lg font-bold flex items-center justify-between transition cursor-pointer ${
                      (drones.length || droneCount) === cnt
                        ? 'bg-cyan-500 text-slate-950'
                        : 'text-slate-300 hover:bg-slate-800'
                    }`}
                  >
                    <span>{cnt} UAVs</span>
                    <span className="text-[10px] opacity-75">Swarm</span>
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Building Complexity Dropdown */}
          <div className="relative">
            <button
              onClick={() => setOpenConfigDropdown(openConfigDropdown === 'COMPLEXITY' ? null : 'COMPLEXITY')}
              className={`px-2.5 py-1.5 rounded-lg font-bold border flex items-center space-x-1.5 transition cursor-pointer ${
                openConfigDropdown === 'COMPLEXITY'
                  ? 'bg-emerald-950 text-emerald-300 border-emerald-500/50'
                  : 'bg-slate-950 text-slate-300 border-slate-800 hover:border-slate-700'
              }`}
            >
              <Building className="w-3.5 h-3.5 text-emerald-400" />
              <span>{numFloors}-Floor Arena</span>
              <ChevronDown className="w-3 h-3 text-slate-500" />
            </button>
            {openConfigDropdown === 'COMPLEXITY' && (
              <div className="absolute top-full mt-1.5 left-0 min-w-[200px] bg-slate-950 border border-emerald-500/50 rounded-xl p-1 shadow-2xl z-50 space-y-0.5">
                {[
                  { id: 'LOW', label: '2-Floor House', tag: 'LOW' },
                  { id: 'MEDIUM', label: '3-Floor Annex', tag: 'MED' },
                  { id: 'HIGH', label: '5-Floor Complex', tag: 'HIGH' }
                ].map((c) => (
                  <button
                    key={c.id}
                    onClick={() => {
                      handleReset(drones.length || droneCount, 42, c.id);
                      setOpenConfigDropdown(null);
                    }}
                    className={`w-full text-left px-2.5 py-1.5 rounded-lg font-bold flex items-center justify-between transition cursor-pointer ${
                      (buildingComplexity === c.id || env?.complexity === c.id)
                        ? 'bg-emerald-500 text-slate-950'
                        : 'text-slate-300 hover:bg-slate-800'
                    }`}
                  >
                    <span>{c.label}</span>
                    <span className="text-[10px] opacity-75">{c.tag}</span>
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* 3D / 2D Switcher */}
          <div className="flex items-center bg-slate-950 rounded-lg p-0.5 border border-slate-800">
            <button
              onClick={() => setSimulationEngine('3D_ARENA')}
              className={`px-2.5 py-1 rounded-md font-bold transition cursor-pointer ${
                simulationEngine === '3D_ARENA'
                  ? 'bg-cyan-600 text-white'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              3D Arena
            </button>
            <button
              onClick={() => setSimulationEngine('2D_CAD')}
              className={`px-2.5 py-1 rounded-md font-bold transition cursor-pointer ${
                simulationEngine === '2D_CAD'
                  ? 'bg-slate-800 text-cyan-300'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              2D Map
            </button>
          </div>
        </div>

        {/* Center: Mission Transport Controls */}
        <div className="flex items-center bg-slate-950 rounded-lg p-1 border border-slate-800 space-x-1">
          {isRunning ? (
            <button
              onClick={handlePause}
              className="flex items-center space-x-1.5 px-3 py-1 rounded-md font-bold bg-amber-500 hover:bg-amber-400 text-slate-950 transition cursor-pointer"
            >
              <Pause className="w-3.5 h-3.5 fill-current" />
              <span>PAUSE</span>
            </button>
          ) : (
            <button
              onClick={handleStart}
              className="flex items-center space-x-1.5 px-3 py-1 rounded-md font-bold bg-emerald-500 hover:bg-emerald-400 text-slate-950 transition cursor-pointer"
            >
              <Play className="w-3.5 h-3.5 fill-current" />
              <span>RUN SWARM</span>
            </button>
          )}

          <button
            onClick={() => handleReset(drones.length || 6, 42, buildingComplexity)}
            className="p-1.5 text-slate-400 hover:text-white hover:bg-slate-800 rounded-md transition cursor-pointer"
            title="Reset Simulation"
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>

          <div className="flex items-center border-l border-slate-800 pl-1.5 space-x-0.5">
            {[1, 2, 4].map((spd) => (
              <button
                key={spd}
                onClick={() => handleSpeedChange(spd)}
                className={`px-1.5 py-0.5 rounded font-bold transition cursor-pointer ${
                  simSpeed === spd
                    ? 'bg-cyan-500 text-slate-950'
                    : 'text-slate-400 hover:text-white hover:bg-slate-800'
                }`}
              >
                {spd}x
              </button>
            ))}
          </div>
        </div>

        {/* Right: Coverage, Separation Safety Shield, Info Modal, & Drawer Toggle */}
        <div className="flex items-center space-x-2">
          <div
            className="hidden xl:flex items-center space-x-1.5 bg-slate-950 px-2.5 py-1.5 rounded-lg border border-slate-800"
            title="Auterion-Style Inter-Agent Collision Avoidance & Geofence"
          >
            <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
            <span className="text-slate-400">Sep:</span>
            <span className="font-bold text-emerald-400">{minSeparationMeters}</span>
          </div>

          <div className="flex items-center space-x-1.5 bg-slate-950 px-2.5 py-1.5 rounded-lg border border-slate-800">
            <span className="w-2 h-2 rounded-full bg-cyan-400 animate-pulse" />
            <span className="text-slate-400">Coverage:</span>
            <span className="font-bold text-cyan-400">{simState?.coverage_percent ?? 0}%</span>
          </div>

          <button
            onClick={() => setShowInfoModal(true)}
            className="p-1.5 rounded-lg bg-slate-950 border border-slate-800 text-slate-400 hover:text-cyan-400 hover:border-cyan-500/40 transition cursor-pointer"
            title="Role Adaptation & Battery Architecture Info"
          >
            <HelpCircle className="w-4 h-4" />
          </button>

          <button
            onClick={() => setDrawerOpen(!drawerOpen)}
            className={`flex items-center space-x-1.5 px-2.5 py-1.5 rounded-lg border font-bold transition cursor-pointer ${
              drawerOpen
                ? 'bg-cyan-950/70 text-cyan-300 border-cyan-500/40'
                : 'bg-slate-950 text-slate-300 border-slate-800 hover:border-slate-700'
            }`}
            title={drawerOpen ? 'Collapse Inspector for Fullscreen Map' : 'Open Tactical Inspector'}
          >
            {drawerOpen ? <PanelRightClose className="w-3.5 h-3.5" /> : <PanelRightOpen className="w-3.5 h-3.5" />}
            <span className="hidden sm:inline">{drawerOpen ? 'Hide Panel' : 'Inspector'}</span>
          </button>
        </div>
      </div>

      {/* =================================================================== */}
      {/* 2. MANAGEMENT-BY-EXCEPTION ALERT STRIP (Anduril Lattice Pattern)    */}
      {/* =================================================================== */}
      {exceptionDrones.length > 0 && (
        <div className="bg-amber-950/40 border border-amber-500/40 rounded-xl px-3.5 py-2 flex flex-wrap items-center justify-between gap-2 text-xs font-mono">
          <div className="flex items-center space-x-2 text-amber-300">
            <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 animate-pulse" />
            <span className="font-bold">ACTIVE SWARM ADAPTATION:</span>
            <span className="text-slate-200">
              {exceptionDrones.map((d) => `${d.drone_id} → ${d.current_role || d.currentRole}`).join('  |  ')}
            </span>
          </div>
          <button
            onClick={() => {
              setSelectedDroneId(exceptionDrones[0].drone_id);
              setDrawerOpen(true);
              setActiveTab('NODE');
            }}
            className="px-2.5 py-0.5 rounded bg-amber-500/20 hover:bg-amber-500/30 text-amber-300 border border-amber-500/40 font-bold transition cursor-pointer"
          >
            Inspect {exceptionDrones[0].drone_id}
          </button>
        </div>
      )}

      {/* =================================================================== */}
      {/* 3. SPATIAL DOMINANCE VIEWPORT + COLLAPSIBLE TABBED INSPECTOR        */}
      {/* =================================================================== */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
        {/* PRIMARY SPATIAL COP VIEWPORT */}
        <div className={`${drawerOpen ? 'lg:col-span-8' : 'lg:col-span-12'} space-y-2.5 transition-all`}>
          <SimErrorBoundary onFallback={() => setSimulationEngine('2D_CAD')}>
            {simulationEngine === '3D_ARENA' ? (
              <ThreeBuildingSimulation
                simState={simState}
                selectedDroneId={selectedDroneId}
                onSelectDrone={(id) => {
                  setSelectedDroneId(id);
                  if (!drawerOpen) setDrawerOpen(true);
                }}
                showFpvPip={showFpvPip}
                showTrajectories={showTrajectories}
                showBeams={showBeams}
                buildingComplexity={buildingComplexity}
              />
            ) : (
              <CanvasSimulation
                simState={simState}
                selectedDroneId={selectedDroneId}
                onSelectDrone={(id) => {
                  setSelectedDroneId(id);
                  if (!drawerOpen) setDrawerOpen(true);
                }}
                showCoverage={showCoverage}
                showCommLinks={showCommLinks}
                showSmoke={showSmoke}
                showPheromones={showPheromones}
              />
            )}
          </SimErrorBoundary>

          {/* SWARM STUDIO 3D MISSION REPLAY TIMELINE SCRUBBER */}
          {missionHistory.length > 1 && (
            <div className="bg-slate-900/90 backdrop-blur-md border border-slate-800 rounded-xl px-3.5 py-2 flex items-center space-x-3 text-[11px] font-mono">
              <div className="flex items-center space-x-1.5 text-cyan-300 shrink-0">
                <History className="w-3.5 h-3.5 text-cyan-400" />
                <span className="font-bold">{replayIndex !== null ? 'REPLAY' : 'TIMELINE'}</span>
              </div>
              <input
                type="range"
                min={0}
                max={missionHistory.length - 1}
                value={replayIndex !== null ? replayIndex : missionHistory.length - 1}
                onChange={(e) => scrubToFrame(parseInt(e.target.value, 10))}
                className="flex-1 accent-cyan-400 cursor-pointer h-1.5"
              />
              <span className="text-slate-400 shrink-0 w-16 text-right">
                {simState?.sim_time ?? 0}s
              </span>
              {replayIndex !== null && (
                <button
                  onClick={exitReplay}
                  className="px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 font-bold hover:bg-emerald-500/30 transition cursor-pointer shrink-0"
                >
                  Resume Live
                </button>
              )}
            </div>
          )}

          {/* BOTTOM SWARM INTENT & LAYER MACRO BAR (Hivemind / Palladyne SwarmOS Pattern) */}
          <div className="bg-slate-900/80 backdrop-blur-md border border-slate-800 rounded-xl px-3.5 py-2 flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono">
            {/* Shield AI Hivemind / Palladyne Intent Modes */}
            <div className="flex flex-wrap items-center gap-1">
              <span className="text-slate-500 flex items-center mr-1">
                <Crosshair className="w-3.5 h-3.5 mr-1 text-emerald-400" />
                Intent:
              </span>
              {[
                { id: 'DISPERSED_SEARCH', label: 'Dispersed Search' },
                { id: 'VICTIM_CONVERGE', label: 'Victim Converge' },
                { id: 'MESH_HEAL', label: 'Mesh Heal' },
                { id: 'EMERGENCY_RTB', label: 'Emergency RTB' }
              ].map((intent) => (
                <button
                  key={intent.id}
                  onClick={() => setSwarmIntent(intent.id)}
                  className={`px-2 py-1 rounded-md border transition cursor-pointer ${
                    swarmIntent === intent.id
                      ? intent.id === 'EMERGENCY_RTB'
                        ? 'bg-red-950 text-red-300 border-red-500/50 font-bold'
                        : 'bg-emerald-950 text-emerald-300 border-emerald-500/50 font-bold'
                      : 'bg-slate-950 text-slate-400 border-slate-800 hover:text-slate-200'
                  }`}
                >
                  {intent.label}
                </button>
              ))}
            </div>

            {/* Layer Visibility */}
            <div className="flex items-center space-x-1.5">
              <span className="text-slate-500 flex items-center mr-1">
                <Layers className="w-3.5 h-3.5 mr-1 text-cyan-400" />
                Layers:
              </span>
              {simulationEngine === '3D_ARENA' ? (
                <>
                  <button
                    onClick={() => setShowBeams(!showBeams)}
                    className={`px-2 py-1 rounded-md border transition cursor-pointer ${
                      showBeams ? 'bg-cyan-950 text-cyan-300 border-cyan-500/40 font-bold' : 'bg-slate-950 text-slate-500 border-slate-800'
                    }`}
                  >
                    Beams
                  </button>
                  <button
                    onClick={() => setShowTrajectories(!showTrajectories)}
                    className={`px-2 py-1 rounded-md border transition cursor-pointer ${
                      showTrajectories ? 'bg-cyan-950 text-cyan-300 border-cyan-500/40 font-bold' : 'bg-slate-950 text-slate-500 border-slate-800'
                    }`}
                  >
                    Trails
                  </button>
                  <button
                    onClick={() => setShowFpvPip(!showFpvPip)}
                    className={`px-2 py-1 rounded-md border transition cursor-pointer ${
                      showFpvPip ? 'bg-cyan-950 text-cyan-300 border-cyan-500/40 font-bold' : 'bg-slate-950 text-slate-500 border-slate-800'
                    }`}
                  >
                    FPV Cam
                  </button>
                </>
              ) : (
                <>
                  <button
                    onClick={() => setShowCoverage(!showCoverage)}
                    className={`px-2 py-1 rounded-md border transition cursor-pointer ${
                      showCoverage ? 'bg-cyan-950 text-cyan-300 border-cyan-500/40 font-bold' : 'bg-slate-950 text-slate-500 border-slate-800'
                    }`}
                  >
                    Coverage
                  </button>
                  <button
                    onClick={() => setShowCommLinks(!showCommLinks)}
                    className={`px-2 py-1 rounded-md border transition cursor-pointer ${
                      showCommLinks ? 'bg-cyan-950 text-cyan-300 border-cyan-500/40 font-bold' : 'bg-slate-950 text-slate-500 border-slate-800'
                    }`}
                  >
                    Mesh
                  </button>
                  <button
                    onClick={() => setShowSmoke(!showSmoke)}
                    className={`px-2 py-1 rounded-md border transition cursor-pointer ${
                      showSmoke ? 'bg-cyan-950 text-cyan-300 border-cyan-500/40 font-bold' : 'bg-slate-950 text-slate-500 border-slate-800'
                    }`}
                  >
                    Smoke
                  </button>
                  <button
                    onClick={() => setShowPheromones(!showPheromones)}
                    className={`px-2 py-1 rounded-md border transition cursor-pointer ${
                      showPheromones ? 'bg-cyan-950 text-cyan-300 border-cyan-500/40 font-bold' : 'bg-slate-950 text-slate-500 border-slate-800'
                    }`}
                    title="Shalash (2026) Virtual Pheromone Gradient Layer"
                  >
                    Pheromones
                  </button>
                </>
              )}
            </div>

            {/* Quick Swarm Fault / Self-Healing Macros */}
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-slate-500 mr-1 hidden sm:inline">Quick Test:</span>
              <button
                onClick={() =>
                  handleInjectFault({
                    droneId: 'UAV-Alpha',
                    component: 'rgb_camera',
                    faultType: 'hardware_failure',
                    severity: 1.0,
                    gradual: false
                  })
                }
                className="px-2 py-1 rounded-md bg-orange-950/70 hover:bg-orange-900/80 text-orange-300 border border-orange-500/40 font-bold transition cursor-pointer flex items-center space-x-1"
              >
                <Zap className="w-3 h-3" />
                <span>Fail Alpha Cam</span>
              </button>
              <button
                onClick={() => handleIsolateComm('UAV-Alpha')}
                className="px-2 py-1 rounded-md bg-purple-950/70 hover:bg-purple-900/80 text-purple-300 border border-purple-500/40 font-bold transition cursor-pointer flex items-center space-x-1"
                title="Slide 6: Isolate UAV from P2P mesh to verify LOA-2 Local Safe Fallback"
              >
                <Radio className="w-3 h-3" />
                <span>Isolate Alpha (Comm Loss)</span>
              </button>
              <button
                onClick={() =>
                  handleInjectFault({
                    droneId: 'UAV-Beta',
                    component: 'thermal_camera',
                    faultType: 'sensor_drift',
                    severity: 0.95,
                    gradual: false
                  })
                }
                className="px-2 py-1 rounded-md bg-amber-950/70 hover:bg-amber-900/80 text-amber-300 border border-amber-500/40 font-bold transition cursor-pointer flex items-center space-x-1"
              >
                <Zap className="w-3 h-3" />
                <span>Fail Beta Thermal</span>
              </button>
              <button
                onClick={clearAllFaults}
                className="px-2 py-1 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 transition cursor-pointer"
              >
                Clear Faults
              </button>
            </div>
          </div>
        </div>

        {/* FOXGLOVE-STYLE COLLAPSIBLE TABBED INSPECTOR DRAWER */}
        {drawerOpen && (
          <div className="lg:col-span-4 bg-slate-900/90 backdrop-blur-xl border border-slate-800 rounded-2xl shadow-xl overflow-hidden flex flex-col">
            {/* Drawer Navigation Tabs */}
            <div className="grid grid-cols-4 border-b border-slate-800 bg-slate-950/60 text-[11px] font-mono font-bold">
              {[
                { id: 'NODE', label: 'Node', icon: Cpu },
                { id: 'FLEET', label: 'Fleet', icon: Activity },
                { id: 'TRIAGE', label: 'Triage', icon: Heart },
                { id: 'ENV', label: 'Env/Fault', icon: Sliders }
              ].map((t) => {
                const Icon = t.icon;
                const isActive = activeTab === t.id;
                return (
                  <button
                    key={t.id}
                    onClick={() => setActiveTab(t.id)}
                    className={`py-2.5 px-1 flex items-center justify-center space-x-1 border-b-2 transition cursor-pointer ${
                      isActive
                        ? 'border-cyan-400 text-cyan-300 bg-cyan-950/30'
                        : 'border-transparent text-slate-500 hover:text-slate-300 hover:bg-slate-900/50'
                    }`}
                  >
                    <Icon className="w-3.5 h-3.5" />
                    <span>{t.label}</span>
                  </button>
                );
              })}
            </div>

            {/* Tab Content Body */}
            <div className="p-4 space-y-4 max-h-[600px] overflow-y-auto">
              {/* TAB 1: SELECTED NODE TELEMETRY & CAPABILITIES */}
              {activeTab === 'NODE' && (
                <div className="space-y-4">
                  <div className="flex items-center justify-between pb-2.5 border-b border-slate-800">
                    <div>
                      <label className="text-[10px] font-mono text-cyan-400 uppercase block">
                        Selected UAV
                      </label>
                      <select
                        value={selectedDroneId}
                        onChange={(e) => setSelectedDroneId(e.target.value)}
                        className="text-sm font-bold text-slate-100 bg-slate-950 border border-slate-800 rounded-lg px-2 py-1 font-mono cursor-pointer mt-0.5"
                      >
                        {drones.map((d) => (
                          <option key={d.drone_id} value={d.drone_id}>
                            {d.drone_id} ({d.operational_status || d.operationalStatus})
                          </option>
                        ))}
                      </select>
                    </div>
                    <span
                      className={`px-2 py-0.5 rounded text-[11px] font-mono font-bold ${
                        (selectedDroneState?.operational_status || selectedDroneState?.operationalStatus) === 'HEALTHY'
                          ? 'bg-emerald-950/80 text-emerald-400 border border-emerald-500/30'
                          : (selectedDroneState?.operational_status || selectedDroneState?.operationalStatus) === 'DEGRADED'
                          ? 'bg-amber-950/80 text-amber-400 border border-amber-500/30'
                          : 'bg-red-950/80 text-red-400 border border-red-500/30'
                      }`}
                    >
                      {selectedDroneState?.operational_status || selectedDroneState?.operationalStatus || 'HEALTHY'}
                    </span>
                  </div>

                  {/* Role & Battery Grid */}
                  <div className="grid grid-cols-2 gap-2 text-xs font-mono">
                    <div className="bg-slate-950/60 border border-slate-800 rounded-xl p-2.5">
                      <span className="text-[10px] text-slate-400 block">Active Role</span>
                      <span className="font-bold text-cyan-300 text-[11px] line-clamp-1">
                        {selectedDroneState?.current_role || selectedDroneState?.currentRole || 'Search'}
                      </span>
                      {(selectedDroneState?.role_adapted ||
                        (selectedDroneState?.initial_role &&
                          selectedDroneState?.current_role !== selectedDroneState?.initial_role)) && (
                        <span className="text-[9px] text-purple-300 font-bold block mt-0.5">
                          Adapted from {selectedDroneState.initial_role}
                        </span>
                      )}
                    </div>
                    <div className="bg-slate-950/60 border border-slate-800 rounded-xl p-2.5">
                      <span className="text-[10px] text-slate-400 block">Battery / Drain</span>
                      <span className="font-bold text-emerald-400">
                        {Math.round(selectedDroneState?.battery ?? 100)}%
                      </span>
                      <span className="text-[10px] text-cyan-300 block">
                        -{selectedDroneState?.battery_drain_rate || selectedDroneState?.batteryDrainRate || 0.35}%/s
                      </span>
                    </div>
                  </div>

                  {/* Conlon et al. (2024) ET-GOA Autonomy Level & MQA Surprise */}
                  <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-2.5 text-[10.5px] font-mono space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="text-slate-400">Autonomy (ET-GOA):</span>
                      <span
                        className={`px-1.5 py-0.5 rounded font-bold ${
                          (selectedDroneState?.autonomy_level || '').includes('LOA-4')
                            ? 'bg-emerald-950 text-emerald-300 border border-emerald-500/30'
                            : (selectedDroneState?.autonomy_level || '').includes('LOA-3')
                            ? 'bg-purple-950 text-purple-300 border border-purple-500/30'
                            : 'bg-amber-950 text-amber-300 border border-amber-500/30'
                        }`}
                      >
                        {selectedDroneState?.autonomy_level || 'LOA-4: FULL AUTONOMY'}
                      </span>
                    </div>
                    <div className="flex items-center justify-between text-[10px]">
                      <span className="text-slate-500">MQA Observation Surprise:</span>
                      <span className="text-cyan-300 font-bold">
                        {((selectedDroneState?.mqa_surprise ?? 0.04) * 100).toFixed(1)}%
                      </span>
                    </div>
                    {dustLevel >= 0.35 && (
                      <div className="flex items-center justify-between pt-1 border-t border-slate-800/80 text-[10px]">
                        <span className="text-amber-400">RGB: OBSCURED (Smoke)</span>
                        <span className="text-emerald-400 font-bold">THERMAL FLIR: CLEAR</span>
                      </div>
                    )}
                  </div>

                  {/* Reis & Reis (2025) B-Spline Signal Reconstruction Sparkline */}
                  {selectedDroneState?.bspline_history && selectedDroneState.bspline_history.length > 2 && (
                    <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-2.5 text-[10px] font-mono space-y-1.5">
                      <div className="flex items-center justify-between">
                        <span className="text-slate-300 font-bold">B-Spline Telemetry Reconstruction</span>
                        <span className="text-cyan-400">
                          RMSE: {(selectedDroneState.bspline_residual ?? 0.01).toFixed(3)}
                        </span>
                      </div>
                      <svg viewBox="0 0 200 38" className="w-full h-9 overflow-visible">
                        <polyline
                          fill="none"
                          stroke="#F59E0B"
                          strokeWidth="1.3"
                          strokeOpacity="0.6"
                          points={selectedDroneState.bspline_history
                            .map((pt, i, arr) => {
                              const x = (i / Math.max(1, arr.length - 1)) * 200;
                              const y = 34 - Math.max(0, Math.min(1, pt.raw)) * 30;
                              return `${x},${y}`;
                            })
                            .join(' ')}
                        />
                        <polyline
                          fill="none"
                          stroke="#10B981"
                          strokeWidth="1.8"
                          points={selectedDroneState.bspline_history
                            .map((pt, i, arr) => {
                              const x = (i / Math.max(1, arr.length - 1)) * 200;
                              const y = 34 - Math.max(0, Math.min(1, pt.smooth)) * 30;
                              return `${x},${y}`;
                            })
                            .join(' ')}
                        />
                      </svg>
                      <div className="flex items-center justify-between text-[9px] text-slate-500">
                        <span>● Raw Sensor Stream</span>
                        <span className="text-emerald-400">● B-Spline Baseline</span>
                      </div>
                    </div>
                  )}

                  {/* Capability Bars */}
                  <div className="space-y-1.5 text-xs font-mono">
                    <div className="flex items-center justify-between text-[11px] text-slate-300 font-bold mb-1">
                      <span>Capability Vector</span>
                      <span className="text-cyan-400 font-normal">
                        Conf: {diagnosis?.diagnostic_confidence ?? 0.98}
                      </span>
                    </div>
                    {[
                      { key: 'c_RGB', label: 'RGB Vision', val: cap.c_RGB ?? 1.0 },
                      { key: 'c_Thermal', label: 'Thermal FLIR', val: cap.c_Thermal ?? 1.0 },
                      { key: 'c_LiDAR', label: 'LiDAR Range', val: cap.c_LiDAR ?? 1.0 },
                      { key: 'c_Communication', label: 'P2P Comm', val: cap.c_Communication ?? 1.0 },
                      { key: 'c_Mobility', label: 'Mobility', val: cap.c_Mobility ?? 1.0 },
                      { key: 'c_Localization', label: 'Localization', val: cap.c_Localization ?? 1.0 },
                      { key: 'c_Energy', label: 'Energy', val: cap.c_Energy ?? 1.0 },
                      { key: 'c_Compute', label: 'Compute', val: cap.c_Compute ?? 1.0 }
                    ].map((item) => (
                      <div key={item.key} className="flex items-center justify-between">
                        <span className="text-slate-400 text-[11px] w-24">{item.label}</span>
                        <div className="flex-1 mx-2 bg-slate-800 rounded-full h-1.5">
                          <div
                            className={`h-1.5 rounded-full transition-all ${
                              item.val > 0.6 ? 'bg-emerald-400' : item.val > 0.35 ? 'bg-amber-400' : 'bg-red-400'
                            }`}
                            style={{ width: `${Math.round(item.val * 100)}%` }}
                          />
                        </div>
                        <span className="w-8 text-right font-bold text-[11px] text-slate-200">
                          {item.val.toFixed(2)}
                        </span>
                      </div>
                    ))}
                  </div>

                  {/* Adaptation Reason */}
                  {droneDetails?.adaptation_reason && (
                    <div className="p-2.5 rounded-xl bg-cyan-950/40 border border-cyan-500/30 text-xs">
                      <span className="font-bold text-cyan-400 font-mono text-[10px] uppercase block mb-0.5">
                        Edge Decision Log
                      </span>
                      <p className="text-slate-300 text-[11px] leading-snug">{droneDetails.adaptation_reason}</p>
                    </div>
                  )}
                </div>
              )}

              {/* TAB 2: GLANCEABLE FLEET LIST (Auterion Suite Pattern) */}
              {activeTab === 'FLEET' && (
                <div className="space-y-2">
                  <div className="text-[11px] font-mono text-slate-400 flex items-center justify-between pb-1">
                    <span>Click any node to inspect</span>
                    <span>{drones.length} Active</span>
                  </div>
                  {drones.map((d) => {
                    const isSelected = d.drone_id === selectedDroneId;
                    const status = d.operational_status || d.operationalStatus || 'HEALTHY';
                    const curRole = d.current_role || d.currentRole || 'Search';
                    const drainRate = d.battery_drain_rate || d.batteryDrainRate || 0.35;
                    const isRelay = curRole === 'Communication relay';
                    const color = d.assigned_color || d.assignedColor || '#06B6D4';

                    return (
                      <div
                        key={d.drone_id}
                        onClick={() => setSelectedDroneId(d.drone_id)}
                        className={`p-2.5 rounded-xl border transition cursor-pointer space-y-1.5 ${
                          isSelected
                            ? 'border-cyan-500 bg-cyan-950/30'
                            : 'border-slate-800 bg-slate-950/60 hover:bg-slate-800/40'
                        }`}
                      >
                        <div className="flex items-center justify-between text-xs font-mono">
                          <div className="flex items-center space-x-2">
                            <span className="w-2 h-2 rounded-full" style={{ backgroundColor: color }} />
                            <span className="font-bold text-slate-200">{d.drone_id}</span>
                            <span className="text-[10px] text-slate-500">FL{d.floor || 1}</span>
                          </div>
                          <span
                            className={`px-1.5 py-0.5 rounded text-[9px] font-bold ${
                              status === 'HEALTHY'
                                ? 'bg-emerald-950 text-emerald-400'
                                : status === 'DEGRADED'
                                ? 'bg-amber-950 text-amber-400'
                                : 'bg-red-950 text-red-400'
                            }`}
                          >
                            {status}
                          </span>
                        </div>

                        <div className="flex items-center justify-between text-[10.5px] font-mono">
                          <span className={isRelay ? 'text-purple-300 font-bold' : 'text-cyan-300'}>
                            {curRole}
                          </span>
                          <span className="text-slate-400">
                            {Math.round(d.battery)}% (-{drainRate}%/s)
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              {/* TAB 3: START CASUALTY TRIAGE & STAIRWELL RELAY */}
              {activeTab === 'TRIAGE' && (
                <div className="space-y-3">
                  <div className="grid grid-cols-4 gap-1.5 text-center font-mono">
                    <div className="bg-red-950/40 border border-red-500/30 rounded-lg p-1.5">
                      <span className="text-[9px] text-red-400 font-bold block">RED</span>
                      <span className="text-sm font-extrabold text-red-200">
                        {rawVictims.filter((v) => v.triage_tag === 'RED').length}
                      </span>
                    </div>
                    <div className="bg-amber-950/40 border border-amber-500/30 rounded-lg p-1.5">
                      <span className="text-[9px] text-amber-400 font-bold block">YELLOW</span>
                      <span className="text-sm font-extrabold text-amber-200">
                        {rawVictims.filter((v) => v.triage_tag === 'YELLOW').length}
                      </span>
                    </div>
                    <div className="bg-emerald-950/40 border border-emerald-500/30 rounded-lg p-1.5">
                      <span className="text-[9px] text-emerald-400 font-bold block">GREEN</span>
                      <span className="text-sm font-extrabold text-emerald-200">
                        {rawVictims.filter((v) => v.triage_tag === 'GREEN').length}
                      </span>
                    </div>
                    <div className="bg-cyan-950/40 border border-cyan-500/30 rounded-lg p-1.5">
                      <span className="text-[9px] text-cyan-400 font-bold block">DROPS</span>
                      <span className="text-sm font-extrabold text-cyan-200">
                        {rawVictims.filter((v) => v.payload_status === 'DELIVERED').length}
                      </span>
                    </div>
                  </div>

                  {/* Skydio 3D Scan: Floor-by-Floor Coverage Progress */}
                  <div className="p-2.5 rounded-xl bg-slate-950/60 border border-slate-800 space-y-1.5 text-[10px] font-mono">
                    <span className="text-slate-400 font-bold uppercase block">Floor-by-Floor Scan Progress</span>
                    {Array.from({ length: numFloors }, (_, i) => {
                      const fl = i + 1;
                      const floorDrones = drones.filter((d) => (d.floor || 1) === fl).length;
                      const baseCov = simState?.coverage_percent ?? 22;
                      const flPct = Math.min(99, Math.max(8, Math.round(baseCov * (floorDrones > 0 ? 1.05 : 0.65) - i * 6)));
                      return (
                        <div key={fl} className="flex items-center space-x-2">
                          <span className="w-6 text-cyan-300 font-bold">{fl}F</span>
                          <div className="flex-1 bg-slate-800 rounded-full h-1.5">
                            <div
                              className="h-1.5 rounded-full bg-gradient-to-r from-cyan-500 to-emerald-400 transition-all"
                              style={{ width: `${flPct}%` }}
                            />
                          </div>
                          <span className="w-8 text-right text-slate-300">{flPct}%</span>
                        </div>
                      );
                    })}
                  </div>

                  {/* Stairwell Relay Status */}
                  <div className="p-2.5 rounded-xl border border-cyan-500/30 bg-cyan-950/30 text-xs font-mono space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="text-cyan-300 font-bold flex items-center space-x-1">
                        <Radio className="w-3.5 h-3.5 text-cyan-400 animate-pulse" />
                        <span>Stairwell Relay</span>
                      </span>
                      <span className="text-[9px] px-1.5 py-0.5 rounded bg-cyan-900/60 text-cyan-200 font-bold">
                        {stairwellRelayDrone ? 'ANCHORED' : 'STANDBY'}
                      </span>
                    </div>
                    <p className="text-[10.5px] text-slate-300 font-sans">
                      {stairwellRelayDrone
                        ? `${stairwellRelayDrone.drone_id} bridging inter-floor RF link (FL ${stairwellRelayDrone.floor || 2}).`
                        : 'Monitoring inter-floor RF links for partition.'}
                    </p>
                  </div>

                  {/* Victims List */}
                  <div className="space-y-2">
                    {rawVictims.map((v, idx) => {
                      const isRed = v.triage_tag === 'RED';
                      const isYellow = v.triage_tag === 'YELLOW';
                      const isDelivered = v.payload_status === 'DELIVERED';
                      return (
                        <div
                          key={v.id || idx}
                          className="p-2.5 rounded-xl bg-slate-950/60 border border-slate-800 text-xs font-mono space-y-1"
                        >
                          <div className="flex items-center justify-between">
                            <span className="font-bold text-slate-200 text-[11px] truncate pr-2">
                              {v.name || `Casualty #${v.id}`}
                            </span>
                            <span
                              className={`px-1.5 py-0.5 rounded text-[9px] font-bold shrink-0 ${
                                isRed
                                  ? 'bg-red-950 text-red-300'
                                  : isYellow
                                  ? 'bg-amber-950 text-amber-300'
                                  : 'bg-emerald-950 text-emerald-300'
                              }`}
                            >
                              {v.triage_tag || 'DELAYED'}
                            </span>
                          </div>
                          <div className="text-[10px] text-slate-400">
                            Floor {v.floor || 1} • {v.vital_temp_c || 37.0}°C • {v.pulse_bpm || 80} BPM
                          </div>
                          {isDelivered && (
                            <div className="text-[10px] text-emerald-400 font-bold flex items-center space-x-1">
                              <CheckCircle2 className="w-3 h-3" />
                              <span>Beacon Dropped ({v.payload_delivered_by || 'UAV'})</span>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* TAB 4: ENVIRONMENT & EDGE FAULT INJECTOR */}
              {activeTab === 'ENV' && (
                <div className="space-y-4 text-xs font-mono">
                  <div className="space-y-3 pb-3 border-b border-slate-800">
                    <div>
                      <div className="flex items-center justify-between mb-1">
                        <span className="flex items-center text-slate-300">
                          <Wind className="w-3.5 h-3.5 mr-1 text-amber-400" /> Smoke / Dust:
                        </span>
                        <span className="font-bold text-amber-400">{Math.round(dustLevel * 100)}%</span>
                      </div>
                      <input
                        type="range"
                        min="0.0"
                        max="1.0"
                        step="0.05"
                        value={dustLevel}
                        onChange={onDustChange}
                        className="w-full accent-amber-500 cursor-pointer"
                      />
                    </div>

                    <div>
                      <div className="flex items-center justify-between mb-1">
                        <span className="flex items-center text-slate-300">
                          <Radio className="w-3.5 h-3.5 mr-1 text-cyan-400" /> P2P Comm Range:
                        </span>
                        <span className="font-bold text-cyan-400">{commRange}m</span>
                      </div>
                      <input
                        type="range"
                        min="80"
                        max="450"
                        step="10"
                        value={commRange}
                        onChange={onCommRangeChange}
                        className="w-full accent-cyan-500 cursor-pointer"
                      />
                    </div>
                  </div>

                  {/* Fault Injector */}
                  <div className="space-y-2.5">
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-slate-200 uppercase">Edge Fault Injector</span>
                      {injectStatus && <span className="text-cyan-400 animate-pulse">{injectStatus}</span>}
                    </div>

                    <div>
                      <label className="text-[10px] text-slate-400 block mb-0.5">Target Drone</label>
                      <select
                        value={selectedDroneId}
                        onChange={(e) => setSelectedDroneId(e.target.value)}
                        className="w-full bg-slate-950 border border-slate-800 rounded-lg p-1.5 text-slate-200"
                      >
                        {drones.map((d) => (
                          <option key={d.drone_id} value={d.drone_id}>
                            {d.drone_id}
                          </option>
                        ))}
                      </select>
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="text-[10px] text-slate-400 block mb-0.5">Component</label>
                        <select
                          value={selectedComponent}
                          onChange={(e) => setSelectedComponent(e.target.value)}
                          className="w-full bg-slate-950 border border-slate-800 rounded-lg p-1.5 text-slate-200"
                        >
                          <option value="rgb_camera">RGB Camera</option>
                          <option value="thermal_camera">Thermal FLIR</option>
                          <option value="lidar">LiDAR</option>
                          <option value="motor">Motor</option>
                          <option value="battery">Battery</option>
                          <option value="gps">GPS / GNSS</option>
                          <option value="comm_radio">Comm Radio</option>
                        </select>
                      </div>
                      <div>
                        <label className="text-[10px] text-slate-400 block mb-0.5">Fault Type</label>
                        <select
                          value={faultType}
                          onChange={(e) => setFaultType(e.target.value)}
                          className="w-full bg-slate-950 border border-slate-800 rounded-lg p-1.5 text-slate-200"
                        >
                          <option value="hardware_failure">Hardware Fail</option>
                          <option value="sensor_degradation">Sensor Drift</option>
                          <option value="rapid_discharge">Rapid Drain</option>
                          <option value="vibration_seizure">High Vibration</option>
                          <option value="packet_corruption">RF Jamming</option>
                        </select>
                      </div>
                    </div>

                    <div className="flex items-center space-x-2 pt-1">
                      <button
                        onClick={triggerFault}
                        className="flex-1 py-2 rounded-lg font-bold bg-gradient-to-r from-red-600 to-orange-600 hover:from-red-500 hover:to-orange-500 text-white transition cursor-pointer"
                      >
                        Inject Failure
                      </button>
                      <button
                        onClick={clearCurrentFault}
                        className="px-3 py-2 rounded-lg bg-slate-800 text-slate-300 hover:text-white transition cursor-pointer"
                      >
                        Clear
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      {/* =================================================================== */}
      {/* 4. ARCHITECTURE INFO MODAL (Hidden by default to prevent clutter)   */}
      {/* =================================================================== */}
      {showInfoModal && (
        <div className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-cyan-500/40 rounded-2xl max-w-lg w-full p-5 space-y-3 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <div className="flex items-center space-x-2">
                <Award className="w-5 h-5 text-cyan-400" />
                <h3 className="text-sm font-bold text-white font-mono">
                  Autonomous Role Adaptation & Power Dynamics
                </h3>
              </div>
              <button
                onClick={() => setShowInfoModal(false)}
                className="p-1 text-slate-400 hover:text-white rounded-lg cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="text-xs text-slate-300 space-y-2.5 leading-relaxed">
              <p>
                <strong className="text-cyan-300">At Mission Start:</strong> All {drones.length} UAVs deploy in{' '}
                <em>Search and exploration</em> mode with identical sensor payloads, drawing battery at a uniform{' '}
                <strong>0.35%/s</strong>.
              </p>
              <p>
                <strong className="text-emerald-300">Post-Diagnosis Role Switch:</strong> When a drone suffers a
                hardware failure (e.g., RGB camera or thermal drift), Stage 3 PyTorch isolates the fault and Stage 5
                transitions it to <em>Communication relay</em>.
              </p>
              <p>
                <strong className="text-purple-300">Eco-Hover & Task Auction:</strong> The relay node powers down
                camera gimbals and enters eco-hover at the central stairwell, cutting battery drain to{' '}
                <strong>~0.10%/s (3.5× slower)</strong> while peers bid to acquire its surrendered search tasks.
              </p>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
