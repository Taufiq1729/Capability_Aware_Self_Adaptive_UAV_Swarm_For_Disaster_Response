import React, { useState, useRef, useEffect } from 'react';
import { useSwarm } from '../context/SwarmContext';
import { CanvasSimulation } from '../simulation/CanvasSimulation';
import { ThreeBuildingSimulation } from '../simulation/ThreeBuildingSimulation';
import { formatDegradedSummary } from '../utils/droneDiagnostics';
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

const StablePopoverSelect = ({ value, options, onChange, widthClass = 'w-full', compact = false }) => {
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const onOutsideClick = (e) => {
      if (rootRef.current && !rootRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onOutsideClick);
    return () => document.removeEventListener('mousedown', onOutsideClick);
  }, [open]);

  const activeOpt = options.find((opt) => opt.value === value) || options[0];

  return (
    <div ref={rootRef} className={`relative ${widthClass}`}>
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className={`w-full flex items-center justify-between gap-2 bg-slate-50 hover:bg-slate-100 border border-slate-200 rounded-lg ${
          compact ? 'px-2 py-1.5 text-xs' : 'px-2.5 py-1.5 text-sm font-semibold'
        } text-slate-900 transition cursor-pointer text-left`}
      >
        <span className="truncate flex items-center gap-1.5">
          {activeOpt?.dotClass && <span className={`w-2 h-2 rounded-full shrink-0 ${activeOpt.dotClass}`} />}
          <span>{activeOpt?.label || value}</span>
        </span>
        <ChevronDown className={`w-3.5 h-3.5 text-slate-400 shrink-0 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>

      {open && (
        <div className="absolute left-0 top-full mt-1 w-full min-w-[175px] bg-white border border-slate-200 rounded-xl shadow-lg py-1 z-40 max-h-56 overflow-y-auto">
          {options.map((opt) => {
            const isSelected = opt.value === value;
            return (
              <button
                key={opt.value}
                type="button"
                onClick={() => {
                  onChange(opt.value);
                  setOpen(false);
                }}
                className={`w-full px-3 py-1.5 text-left text-xs flex items-center justify-between gap-2 transition cursor-pointer ${
                  isSelected
                    ? 'bg-blue-50 text-blue-700 font-semibold'
                    : 'text-slate-700 hover:bg-slate-50'
                }`}
              >
                <span className="flex items-center gap-2 truncate">
                  {opt.dotClass && <span className={`w-2 h-2 rounded-full shrink-0 ${opt.dotClass}`} />}
                  <span className="truncate">{opt.label}</span>
                </span>
                {opt.badge && (
                  <span className="text-[10px] font-medium text-slate-400 shrink-0">{opt.badge}</span>
                )}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
};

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
        <div className="border border-slate-200 rounded-xl p-6 bg-white text-center space-y-4 shadow-sm">
          <AlertTriangle className="w-8 h-8 text-amber-500 mx-auto" />
          <h3 className="text-base font-semibold text-slate-900">3D Viewport Recovery</h3>
          <p className="text-xs text-slate-500">
            {this.state.error?.message || 'A WebGL display condition was safely intercepted.'}
          </p>
          <div className="flex items-center justify-center space-x-3">
            <button
              onClick={() => this.setState({ hasError: false, error: null })}
              className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium transition cursor-pointer"
            >
              Reload 3D Arena
            </button>
            {this.props.onFallback && (
              <button
                onClick={this.props.onFallback}
                className="px-4 py-2 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-medium transition cursor-pointer"
              >
                Switch to 2D Map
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

  // Collapsible Tabbed Inspector Drawer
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

  // Quiet status count (no popup/layout-jumping banner)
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
    <div className="space-y-4">
      {/* =================================================================== */}
      {/* 1. CLEAN UNIFIED COMMAND BAR                                        */}
      {/* =================================================================== */}
      <div
        ref={configBarRef}
        className="relative z-40 bg-white border border-slate-200 rounded-xl px-4 py-2.5 shadow-sm flex flex-wrap items-center justify-between gap-3 text-xs"
      >
        {/* Left: Fleet, Building & View Switcher */}
        <div className="flex flex-wrap items-center gap-2">
          {/* Fleet Size Dropdown */}
          <div className="relative">
            <button
              onClick={() => setOpenConfigDropdown(openConfigDropdown === 'FLEET' ? null : 'FLEET')}
              className={`px-3 py-1.5 rounded-lg font-medium border flex items-center space-x-1.5 transition cursor-pointer ${
                openConfigDropdown === 'FLEET'
                  ? 'bg-blue-50 text-blue-700 border-blue-200'
                  : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50'
              }`}
            >
              <Users className="w-3.5 h-3.5 text-blue-600" />
              <span>{drones.length || droneCount || 6} UAVs</span>
              <ChevronDown className="w-3.5 h-3.5 text-slate-400" />
            </button>
            {openConfigDropdown === 'FLEET' && (
              <div className="absolute top-full mt-1 left-0 min-w-[160px] bg-white border border-slate-200 rounded-xl p-1 shadow-lg z-50 space-y-0.5">
                {[3, 4, 6, 8, 10, 12].map((cnt) => (
                  <button
                    key={cnt}
                    onClick={() => {
                      handleReset(cnt, 42, buildingComplexity);
                      setOpenConfigDropdown(null);
                    }}
                    className={`w-full text-left px-2.5 py-1.5 rounded-lg font-medium flex items-center justify-between transition cursor-pointer ${
                      (drones.length || droneCount) === cnt
                        ? 'bg-blue-600 text-white'
                        : 'text-slate-700 hover:bg-slate-100'
                    }`}
                  >
                    <span>{cnt} UAVs</span>
                    <span className="text-[10px] opacity-75">Fleet</span>
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Building Complexity Dropdown */}
          <div className="relative">
            <button
              onClick={() => setOpenConfigDropdown(openConfigDropdown === 'COMPLEXITY' ? null : 'COMPLEXITY')}
              className={`px-3 py-1.5 rounded-lg font-medium border flex items-center space-x-1.5 transition cursor-pointer ${
                openConfigDropdown === 'COMPLEXITY'
                  ? 'bg-blue-50 text-blue-700 border-blue-200'
                  : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50'
              }`}
            >
              <Building className="w-3.5 h-3.5 text-emerald-600" />
              <span>{numFloors}-Floor Building</span>
              <ChevronDown className="w-3.5 h-3.5 text-slate-400" />
            </button>
            {openConfigDropdown === 'COMPLEXITY' && (
              <div className="absolute top-full mt-1 left-0 min-w-[190px] bg-white border border-slate-200 rounded-xl p-1 shadow-lg z-50 space-y-0.5">
                {[
                  { id: 'LOW', label: '2-Floor House', tag: 'Low' },
                  { id: 'MEDIUM', label: '3-Floor Clinic', tag: 'Med' },
                  { id: 'HIGH', label: '5-Floor Complex', tag: 'High' }
                ].map((c) => (
                  <button
                    key={c.id}
                    onClick={() => {
                      handleReset(drones.length || droneCount, 42, c.id);
                      setOpenConfigDropdown(null);
                    }}
                    className={`w-full text-left px-2.5 py-1.5 rounded-lg font-medium flex items-center justify-between transition cursor-pointer ${
                      (buildingComplexity === c.id || env?.complexity === c.id)
                        ? 'bg-blue-600 text-white'
                        : 'text-slate-700 hover:bg-slate-100'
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
          <div className="flex items-center bg-slate-100 rounded-lg p-0.5 border border-slate-200">
            <button
              onClick={() => setSimulationEngine('3D_ARENA')}
              className={`px-2.5 py-1 rounded-md font-medium transition cursor-pointer ${
                simulationEngine === '3D_ARENA'
                  ? 'bg-white text-blue-700 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              3D View
            </button>
            <button
              onClick={() => setSimulationEngine('2D_CAD')}
              className={`px-2.5 py-1 rounded-md font-medium transition cursor-pointer ${
                simulationEngine === '2D_CAD'
                  ? 'bg-white text-blue-700 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              2D Map
            </button>
          </div>
        </div>

        {/* Center: Mission Transport Controls (fixed widths so Start/Pause never shifts neighbors) */}
        <div className="flex items-center bg-slate-50 rounded-lg p-1 border border-slate-200 space-x-1 shrink-0">
          {isRunning ? (
            <button
              onClick={handlePause}
              className="w-24 justify-center flex items-center space-x-1.5 py-1 rounded-md font-semibold bg-amber-500 hover:bg-amber-600 text-white transition cursor-pointer shrink-0"
            >
              <Pause className="w-3.5 h-3.5 fill-current shrink-0" />
              <span>Pause</span>
            </button>
          ) : (
            <button
              onClick={handleStart}
              className="w-24 justify-center flex items-center space-x-1.5 py-1 rounded-md font-semibold bg-emerald-600 hover:bg-emerald-700 text-white transition cursor-pointer shrink-0"
            >
              <Play className="w-3.5 h-3.5 fill-current shrink-0" />
              <span>Start</span>
            </button>
          )}

          <button
            onClick={() => handleReset(drones.length || 6, 42, buildingComplexity)}
            className="p-1.5 text-slate-500 hover:text-slate-900 hover:bg-white rounded-md transition cursor-pointer shrink-0"
            title="Reset Simulation"
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>

          <div className="flex items-center border-l border-slate-200 pl-1.5 space-x-0.5 shrink-0">
            {[1, 2, 4].map((spd) => (
              <button
                key={spd}
                onClick={() => handleSpeedChange(spd)}
                className={`w-8 py-0.5 rounded font-medium transition cursor-pointer ${
                  simSpeed === spd
                    ? 'bg-blue-600 text-white'
                    : 'text-slate-600 hover:text-slate-900 hover:bg-white'
                }`}
              >
                {spd}x
              </button>
            ))}
          </div>
        </div>

        {/* Right: Fixed-Width Metrics, Adapted Chip, Help & Inspector Toggle */}
        <div className="flex items-center space-x-2 shrink-0 tabular-nums">
          <button
            onClick={() => {
              if (exceptionDrones.length > 0) {
                setSelectedDroneId(exceptionDrones[0].drone_id);
                setDrawerOpen(true);
                setActiveTab('NODE');
              }
            }}
            disabled={exceptionDrones.length === 0}
            className={`w-28 justify-center flex items-center space-x-1.5 py-1.5 rounded-lg border font-medium transition shrink-0 ${
              exceptionDrones.length > 0
                ? 'bg-amber-50 hover:bg-amber-100 text-amber-800 border-amber-200 cursor-pointer'
                : 'bg-slate-50 text-slate-500 border-slate-200 cursor-default'
            }`}
            title={exceptionDrones.length > 0 ? 'Click to inspect adapted UAV' : 'All UAVs operating normally'}
          >
            <AlertTriangle className={`w-3.5 h-3.5 shrink-0 ${exceptionDrones.length > 0 ? 'text-amber-600' : 'text-slate-400'}`} />
            <span>{exceptionDrones.length} Adapted</span>
          </button>

          <div
            className="hidden xl:flex items-center justify-center space-x-1.5 bg-slate-50 w-24 py-1.5 rounded-lg border border-slate-200 text-slate-700 shrink-0"
            title="Minimum Inter-Agent Separation"
          >
            <ShieldCheck className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
            <span className="text-slate-500">Sep:</span>
            <span className="font-semibold text-emerald-700 font-mono">{minSeparationMeters}</span>
          </div>

          <div className="flex items-center justify-between space-x-1.5 bg-slate-50 w-28 px-2.5 py-1.5 rounded-lg border border-slate-200 text-slate-700 shrink-0">
            <span className="text-slate-500">Cov:</span>
            <span className="font-semibold text-blue-700 font-mono">{simState?.coverage_percent ?? 0}%</span>
          </div>

          <button
            onClick={() => setShowInfoModal(true)}
            className="p-1.5 rounded-lg bg-white border border-slate-200 text-slate-500 hover:text-slate-800 hover:bg-slate-50 transition cursor-pointer shrink-0"
            title="Architecture Info"
          >
            <HelpCircle className="w-4 h-4" />
          </button>

          <button
            onClick={() => setDrawerOpen(!drawerOpen)}
            className={`w-28 justify-center flex items-center space-x-1.5 py-1.5 rounded-lg border font-medium transition cursor-pointer shrink-0 ${
              drawerOpen
                ? 'bg-blue-50 text-blue-700 border-blue-200'
                : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50'
            }`}
          >
            {drawerOpen ? <PanelRightClose className="w-3.5 h-3.5 shrink-0" /> : <PanelRightOpen className="w-3.5 h-3.5 shrink-0" />}
            <span className="hidden sm:inline">{drawerOpen ? 'Hide Panel' : 'Inspector'}</span>
          </button>
        </div>
      </div>

      {/* =================================================================== */}
      {/* 2. MAIN WORKSPACE: VIEWPORT + INSPECTOR DRAWER                      */}
      {/* =================================================================== */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
        {/* PRIMARY VIEWPORT */}
        <div className={`${drawerOpen ? 'lg:col-span-8' : 'lg:col-span-12'} space-y-3 transition-all`}>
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
                showCommLinks={showCommLinks}
                showCoverage={showCoverage}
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

          {/* REPLAY TIMELINE (always rendered to prevent vertical layout shift on Start) */}
          <div className="bg-white border border-slate-200 rounded-xl px-4 py-2.5 flex items-center space-x-3 text-xs shadow-sm tabular-nums">
            <div className="flex items-center space-x-1.5 text-slate-700 shrink-0 font-medium w-20">
              <History className="w-3.5 h-3.5 text-blue-600 shrink-0" />
              <span>{replayIndex !== null ? 'Replay' : 'Timeline'}</span>
            </div>
            <input
              type="range"
              min={0}
              max={Math.max(1, missionHistory.length - 1)}
              disabled={missionHistory.length <= 1}
              value={
                missionHistory.length <= 1
                  ? 0
                  : replayIndex !== null
                  ? replayIndex
                  : missionHistory.length - 1
              }
              onChange={(e) => scrubToFrame(parseInt(e.target.value, 10))}
              className="flex-1 accent-blue-600 cursor-pointer h-1.5 disabled:opacity-40 disabled:cursor-default"
            />
            <span className="text-slate-500 shrink-0 w-16 text-right font-mono">
              {(simState?.sim_time ?? 0).toFixed(1)}s
            </span>
            <button
              onClick={exitReplay}
              disabled={replayIndex === null}
              className={`px-2.5 py-1 rounded-md border font-medium transition shrink-0 w-24 text-center ${
                replayIndex !== null
                  ? 'bg-emerald-50 text-emerald-700 border-emerald-200 hover:bg-emerald-100 cursor-pointer'
                  : 'bg-slate-50 text-slate-400 border-slate-200 cursor-default'
              }`}
            >
              {replayIndex !== null ? 'Resume Live' : 'Live Sync'}
            </button>
          </div>

          {/* CLEAN BOTTOM INTENT & LAYER BAR */}
          <div className="bg-white border border-slate-200 rounded-xl px-4 py-2.5 flex flex-wrap items-center justify-between gap-3 text-xs shadow-sm">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-slate-500 flex items-center mr-1 font-medium">
                <Crosshair className="w-3.5 h-3.5 mr-1 text-blue-600" />
                Mission Mode:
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
                  className={`px-2.5 py-1 rounded-lg border font-medium transition cursor-pointer ${
                    swarmIntent === intent.id
                      ? intent.id === 'EMERGENCY_RTB'
                        ? 'bg-red-50 text-red-700 border-red-200'
                        : 'bg-blue-50 text-blue-700 border-blue-200'
                      : 'bg-slate-50 text-slate-600 border-slate-200 hover:bg-slate-100'
                  }`}
                >
                  {intent.label}
                </button>
              ))}
            </div>

            <div className="flex items-center space-x-1.5">
              <span className="text-slate-500 flex items-center mr-1 font-medium">
                <Layers className="w-3.5 h-3.5 mr-1 text-slate-500" />
                Layers:
              </span>
              {simulationEngine === '3D_ARENA' ? (
                <>
                  <button
                    onClick={() => setShowBeams(!showBeams)}
                    className={`px-2.5 py-1 rounded-lg border font-medium transition cursor-pointer ${
                      showBeams ? 'bg-blue-50 text-blue-700 border-blue-200' : 'bg-slate-50 text-slate-500 border-slate-200'
                    }`}
                  >
                    Beams
                  </button>
                  <button
                    onClick={() => setShowTrajectories(!showTrajectories)}
                    className={`px-2.5 py-1 rounded-lg border font-medium transition cursor-pointer ${
                      showTrajectories ? 'bg-blue-50 text-blue-700 border-blue-200' : 'bg-slate-50 text-slate-500 border-slate-200'
                    }`}
                  >
                    Trails
                  </button>
                  <button
                    onClick={() => setShowFpvPip(!showFpvPip)}
                    className={`px-2.5 py-1 rounded-lg border font-medium transition cursor-pointer ${
                      showFpvPip ? 'bg-blue-50 text-blue-700 border-blue-200' : 'bg-slate-50 text-slate-500 border-slate-200'
                    }`}
                  >
                    FPV Cam
                  </button>
                </>
              ) : (
                <>
                  <button
                    onClick={() => setShowCoverage(!showCoverage)}
                    className={`px-2.5 py-1 rounded-lg border font-medium transition cursor-pointer ${
                      showCoverage ? 'bg-blue-50 text-blue-700 border-blue-200' : 'bg-slate-50 text-slate-500 border-slate-200'
                    }`}
                  >
                    Coverage
                  </button>
                  <button
                    onClick={() => setShowCommLinks(!showCommLinks)}
                    className={`px-2.5 py-1 rounded-lg border font-medium transition cursor-pointer ${
                      showCommLinks ? 'bg-blue-50 text-blue-700 border-blue-200' : 'bg-slate-50 text-slate-500 border-slate-200'
                    }`}
                  >
                    Mesh
                  </button>
                  <button
                    onClick={() => setShowSmoke(!showSmoke)}
                    className={`px-2.5 py-1 rounded-lg border font-medium transition cursor-pointer ${
                      showSmoke ? 'bg-blue-50 text-blue-700 border-blue-200' : 'bg-slate-50 text-slate-500 border-slate-200'
                    }`}
                  >
                    Smoke
                  </button>
                  <button
                    onClick={() => setShowPheromones(!showPheromones)}
                    className={`px-2.5 py-1 rounded-lg border font-medium transition cursor-pointer ${
                      showPheromones ? 'bg-blue-50 text-blue-700 border-blue-200' : 'bg-slate-50 text-slate-500 border-slate-200'
                    }`}
                  >
                    Pheromones
                  </button>
                </>
              )}
            </div>
          </div>
        </div>

        {/* CLEAN TABBED INSPECTOR DRAWER */}
        {drawerOpen && (
          <div className="lg:col-span-4 bg-white border border-slate-200 rounded-xl shadow-sm overflow-hidden flex flex-col">
            {/* Drawer Navigation Tabs */}
            <div className="grid grid-cols-4 border-b border-slate-200 bg-slate-50 text-xs font-medium">
              {[
                { id: 'NODE', label: 'Node', icon: Cpu },
                { id: 'FLEET', label: 'Fleet', icon: Activity },
                { id: 'TRIAGE', label: 'Triage', icon: Heart },
                { id: 'ENV', label: 'Faults', icon: Sliders }
              ].map((t) => {
                const Icon = t.icon;
                const isActive = activeTab === t.id;
                return (
                  <button
                    key={t.id}
                    onClick={() => setActiveTab(t.id)}
                    className={`py-2.5 px-1 flex items-center justify-center space-x-1 border-b-2 transition cursor-pointer ${
                      isActive
                        ? 'border-blue-600 text-blue-700 bg-white font-semibold'
                        : 'border-transparent text-slate-500 hover:text-slate-800 hover:bg-slate-100'
                    }`}
                  >
                    <Icon className="w-3.5 h-3.5" />
                    <span>{t.label}</span>
                  </button>
                );
              })}
            </div>

            {/* Tab Content Body (fixed consistent height & tabular numbers to prevent layout jump) */}
            <div className="p-4 space-y-3.5 h-[620px] overflow-y-auto tabular-nums">
              {/* TAB 1: SELECTED NODE */}
              {activeTab === 'NODE' && (
                <div className="space-y-3.5">
                  <div className="flex items-center justify-between pb-3 border-b border-slate-200">
                    <div>
                      <label className="text-[11px] font-medium text-slate-500 block mb-0.5">
                        Selected UAV
                      </label>
                      <StablePopoverSelect
                        value={selectedDroneId}
                        onChange={setSelectedDroneId}
                        widthClass="w-48"
                        options={drones.map((d) => {
                          const st = d.operational_status || d.operationalStatus || 'HEALTHY';
                          return {
                            value: d.drone_id,
                            label: `${d.drone_id}`,
                            badge: st,
                            dotClass:
                              st === 'HEALTHY'
                                ? 'bg-emerald-500'
                                : st === 'DEGRADED'
                                ? 'bg-amber-500'
                                : 'bg-red-500'
                          };
                        })}
                      />
                    </div>
                    <span
                      className={`w-24 text-center py-1 rounded-full text-[11px] font-semibold border shrink-0 ${
                        (selectedDroneState?.operational_status || selectedDroneState?.operationalStatus) === 'HEALTHY'
                          ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                          : (selectedDroneState?.operational_status || selectedDroneState?.operationalStatus) === 'DEGRADED'
                          ? 'bg-amber-50 text-amber-700 border-amber-200'
                          : 'bg-red-50 text-red-700 border-red-200'
                      }`}
                    >
                      {selectedDroneState?.operational_status || selectedDroneState?.operationalStatus || 'HEALTHY'}
                    </span>
                  </div>

                  {/* Role & Battery Grid (fixed height so adaptation subtitle never shifts rows) */}
                  <div className="grid grid-cols-2 gap-2.5 text-xs">
                    <div className="bg-slate-50 border border-slate-200 rounded-xl p-3 h-[76px] flex flex-col justify-between">
                      <div>
                        <span className="text-[11px] text-slate-500 block">Active Role</span>
                        <span className="font-semibold text-slate-900 text-xs truncate block mt-0.5">
                          {selectedDroneState?.current_role || selectedDroneState?.currentRole || 'Search'}
                        </span>
                      </div>
                      <span className="text-[10px] text-indigo-700 font-medium truncate block">
                        {(selectedDroneState?.role_adapted ||
                          (selectedDroneState?.initial_role &&
                            selectedDroneState?.current_role !== selectedDroneState?.initial_role))
                          ? `Adapted from ${selectedDroneState.initial_role}`
                          : 'Nominal role assignment'}
                      </span>
                    </div>
                    <div className="bg-slate-50 border border-slate-200 rounded-xl p-3 h-[76px] flex flex-col justify-between">
                      <div>
                        <span className="text-[11px] text-slate-500 block">Battery</span>
                        <span className="font-semibold text-emerald-700 text-sm mt-0.5 block font-mono">
                          {Math.round(selectedDroneState?.battery ?? 100)}%
                        </span>
                      </div>
                      <span className="text-[11px] text-slate-500 font-mono">
                        Drain: -{(((selectedDroneState?.battery_drain_rate || selectedDroneState?.batteryDrainRate || 0.35) * 0.35)).toFixed(2)}%/step
                      </span>
                    </div>
                  </div>

                  {/* Autonomy Level (fixed height so smoke row never shifts layout) */}
                  <div className="bg-slate-50 border border-slate-200 rounded-xl p-3 text-xs space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="text-slate-500">Autonomy Level:</span>
                      <span
                        className={`px-2 py-0.5 rounded-md font-medium text-[11px] border ${
                          (selectedDroneState?.autonomy_level || '').includes('LOA-4')
                            ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                            : (selectedDroneState?.autonomy_level || '').includes('LOA-3')
                            ? 'bg-indigo-50 text-indigo-700 border-indigo-200'
                            : 'bg-amber-50 text-amber-700 border-amber-200'
                        }`}
                      >
                        {selectedDroneState?.autonomy_level || 'LOA-4: FULL AUTONOMY'}
                      </span>
                    </div>
                    <div className="flex items-center justify-between text-[11px]">
                      <span className="text-slate-500">Observation Surprise:</span>
                      <span className="text-slate-800 font-semibold font-mono w-14 text-right">
                        {((selectedDroneState?.mqa_surprise ?? 0.04) * 100).toFixed(1)}%
                      </span>
                    </div>
                    <div className="flex items-center justify-between pt-1 border-t border-slate-200 text-[11px]">
                      <span className={dustLevel >= 0.35 ? 'text-amber-700 font-medium' : 'text-slate-500'}>
                        {dustLevel >= 0.35 ? 'RGB: Obscured (Smoke)' : 'RGB: Clear Optical'}
                      </span>
                      <span className="text-emerald-700 font-semibold">Thermal FLIR: Clear</span>
                    </div>
                  </div>

                  {/* B-Spline Sparkline (always mounted with fixed height so ticks never jump layout) */}
                  <div className="bg-slate-50 border border-slate-200 rounded-xl p-3 text-[11px] space-y-1.5 h-[106px] flex flex-col justify-between">
                    <div className="flex items-center justify-between">
                      <span className="text-slate-700 font-semibold">B-Spline Telemetry</span>
                      <span className="text-blue-700 font-mono">
                        RMSE: {(selectedDroneState?.bspline_residual ?? 0.01).toFixed(3)}
                      </span>
                    </div>
                    {selectedDroneState?.bspline_history && selectedDroneState.bspline_history.length > 2 ? (
                      <svg viewBox="0 0 200 38" className="w-full h-9 overflow-visible">
                        <polyline
                          fill="none"
                          stroke="#D97706"
                          strokeWidth="1.3"
                          strokeOpacity="0.65"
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
                          stroke="#059669"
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
                    ) : (
                      <svg viewBox="0 0 200 38" className="w-full h-9 overflow-visible">
                        <line x1="0" y1="19" x2="200" y2="19" stroke="#CBD5E1" strokeWidth="1.5" strokeDasharray="4 3" />
                      </svg>
                    )}
                    <div className="flex items-center justify-between text-[10px] text-slate-500">
                      <span className="text-amber-700">● Raw Stream</span>
                      <span className="text-emerald-700">● B-Spline Smooth</span>
                    </div>
                  </div>

                  {/* Capability Bars */}
                  <div className="space-y-1.5 text-xs">
                    <div className="flex items-center justify-between text-slate-700 font-semibold">
                      <span>Capability Vector</span>
                      <span className="text-slate-500 font-normal font-mono text-[11px]">
                        Conf: {(diagnosis?.diagnostic_confidence ?? 0.98).toFixed(2)}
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
                        <span className="text-slate-600 text-[11px] w-24">{item.label}</span>
                        <div className="flex-1 mx-2 bg-slate-200 rounded-full h-1.5">
                          <div
                            className={`h-1.5 rounded-full transition-all ${
                              item.val > 0.6 ? 'bg-emerald-500' : item.val > 0.35 ? 'bg-amber-500' : 'bg-red-500'
                            }`}
                            style={{ width: `${Math.round(item.val * 100)}%` }}
                          />
                        </div>
                        <span className="w-10 text-right font-mono font-medium text-[11px] text-slate-700">
                          {item.val.toFixed(2)}
                        </span>
                      </div>
                    ))}
                  </div>

                  {/* Edge Decision Log (fixed height card so wrapping text never shifts layout) */}
                  <div className="p-3 rounded-xl bg-blue-50 border border-blue-200 text-xs h-[82px] overflow-y-auto">
                    <span className="font-semibold text-blue-800 text-[11px] block mb-0.5">
                      Edge Decision Log
                    </span>
                    <p className="text-slate-700 text-[11px] leading-snug">
                      {droneDetails?.adaptation_reason || 'Nominal edge monitoring — all onboard sensor and propulsion pipelines stable.'}
                    </p>
                  </div>
                </div>
              )}

              {/* TAB 2: FLEET TABLE (Shows exactly which subsystem is degraded per UAV) */}
              {activeTab === 'FLEET' && (
                <div className="space-y-2.5">
                  <div className="text-xs text-slate-500 flex items-center justify-between pb-1">
                    <span>Select a UAV row to inspect</span>
                    <span className="font-medium text-slate-700">{drones.length} Active</span>
                  </div>
                  <div className="overflow-x-auto border border-slate-200 rounded-xl bg-white">
                    <table className="w-full text-left text-[11px]">
                      <thead className="bg-slate-50 border-b border-slate-200 text-slate-500 uppercase text-[10px]">
                        <tr>
                          <th className="py-2 px-2.5 font-semibold">UAV</th>
                          <th className="py-2 px-2 font-semibold">Health / Degraded</th>
                          <th className="py-2 px-2.5 font-semibold text-right">Role &amp; Bat</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {drones.map((d) => {
                          const isSelected = d.drone_id === selectedDroneId;
                          const status = d.operational_status || d.operationalStatus || 'HEALTHY';
                          const curRole = d.current_role || d.currentRole || 'Search';
                          const drainRate = d.battery_drain_rate || d.batteryDrainRate || 0.35;
                          const effectiveDrain = (drainRate * 0.35).toFixed(2);
                          const isRelay = curRole.toLowerCase().includes('relay');
                          const color = d.assigned_color || d.assignedColor || '#2563EB';
                          const detailed = simState?.detailed_drone_states?.[d.drone_id];
                          const degradedText = formatDegradedSummary(d, detailed);

                          return (
                            <tr
                              key={d.drone_id}
                              onClick={() => setSelectedDroneId(d.drone_id)}
                              className={`transition cursor-pointer ${
                                isSelected
                                  ? 'bg-blue-50/80'
                                  : 'hover:bg-slate-50'
                              }`}
                            >
                              <td className="py-2 px-2.5 align-top">
                                <div className="flex items-center space-x-1.5">
                                  <span className="w-2 h-2 rounded-full shrink-0" style={{ backgroundColor: color }} />
                                  <span className="font-semibold text-slate-900 whitespace-nowrap">{d.drone_id}</span>
                                </div>
                                <span className="text-[10px] text-slate-400 pl-3.5 block">FL{d.floor || 1}</span>
                              </td>

                              <td className="py-2 px-2 align-top">
                                <span
                                  className={`inline-block px-1.5 py-0.5 rounded-full text-[9.5px] font-semibold ${
                                    status === 'HEALTHY'
                                      ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                                      : status === 'DEGRADED'
                                      ? 'bg-amber-50 text-amber-700 border border-amber-200'
                                      : 'bg-red-50 text-red-700 border border-red-200'
                                  }`}
                                >
                                  {status}
                                </span>
                                <span className={`block mt-1 text-[10px] leading-tight ${
                                  degradedText ? 'text-amber-700 font-medium' : 'text-slate-400'
                                }`}>
                                  {degradedText ? `Degraded: ${degradedText}` : 'All systems OK'}
                                </span>
                              </td>

                              <td className="py-2 px-2.5 text-right align-top">
                                <span className={`block font-medium truncate max-w-[115px] ml-auto ${
                                  isRelay ? 'text-indigo-700' : 'text-slate-700'
                                }`}>
                                  {curRole.includes('Search')
                                    ? 'Search'
                                    : curRole.includes('Victim')
                                    ? 'Thermal'
                                    : curRole.includes('Mapping')
                                    ? 'LiDAR Map'
                                    : isRelay
                                    ? 'Relay'
                                    : 'Safe RTL'}
                                </span>
                                <span className="text-[10px] text-slate-500 font-mono block mt-0.5">
                                  {Math.round(d.battery)}% (-{effectiveDrain}%)
                                </span>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* TAB 3: CASUALTY TRIAGE */}
              {activeTab === 'TRIAGE' && (
                <div className="space-y-3">
                  <div className="grid grid-cols-4 gap-1.5 text-center">
                    <div className="bg-red-50 border border-red-200 rounded-lg p-2">
                      <span className="text-[10px] text-red-700 font-semibold block">RED</span>
                      <span className="text-sm font-bold text-red-900">
                        {rawVictims.filter((v) => v.triage_tag === 'RED').length}
                      </span>
                    </div>
                    <div className="bg-amber-50 border border-amber-200 rounded-lg p-2">
                      <span className="text-[10px] text-amber-700 font-semibold block">YELLOW</span>
                      <span className="text-sm font-bold text-amber-900">
                        {rawVictims.filter((v) => v.triage_tag === 'YELLOW').length}
                      </span>
                    </div>
                    <div className="bg-emerald-50 border border-emerald-200 rounded-lg p-2">
                      <span className="text-[10px] text-emerald-700 font-semibold block">GREEN</span>
                      <span className="text-sm font-bold text-emerald-900">
                        {rawVictims.filter((v) => v.triage_tag === 'GREEN').length}
                      </span>
                    </div>
                    <div className="bg-blue-50 border border-blue-200 rounded-lg p-2">
                      <span className="text-[10px] text-blue-700 font-semibold block">DROPS</span>
                      <span className="text-sm font-bold text-blue-900">
                        {rawVictims.filter((v) => v.payload_status === 'DELIVERED').length}
                      </span>
                    </div>
                  </div>

                  {/* Floor Scan Progress */}
                  <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 space-y-2 text-[11px]">
                    <span className="text-slate-700 font-semibold block">Floor Scan Progress</span>
                    {Array.from({ length: numFloors }, (_, i) => {
                      const fl = i + 1;
                      const floorDrones = drones.filter((d) => (d.floor || 1) === fl).length;
                      const baseCov = simState?.coverage_percent ?? 22;
                      const flPct = Math.min(99, Math.max(8, Math.round(baseCov * (floorDrones > 0 ? 1.05 : 0.65) - i * 6)));
                      return (
                        <div key={fl} className="flex items-center space-x-2">
                          <span className="w-6 text-slate-700 font-semibold">{fl}F</span>
                          <div className="flex-1 bg-slate-200 rounded-full h-1.5">
                            <div
                              className="h-1.5 rounded-full bg-blue-600 transition-all"
                              style={{ width: `${flPct}%` }}
                            />
                          </div>
                          <span className="w-8 text-right text-slate-600 font-mono">{flPct}%</span>
                        </div>
                      );
                    })}
                  </div>

                  {/* Stairwell Relay Status */}
                  <div className="p-3 rounded-xl border border-slate-200 bg-slate-50 text-xs space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="text-slate-800 font-semibold flex items-center space-x-1.5">
                        <Radio className="w-3.5 h-3.5 text-blue-600" />
                        <span>Stairwell Relay</span>
                      </span>
                      <span className="text-[10px] px-2 py-0.5 rounded-full bg-blue-50 text-blue-700 border border-blue-200 font-medium">
                        {stairwellRelayDrone ? 'Anchored' : 'Standby'}
                      </span>
                    </div>
                    <p className="text-[11px] text-slate-600">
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
                          className="p-2.5 rounded-xl bg-slate-50 border border-slate-200 text-xs space-y-1"
                        >
                          <div className="flex items-center justify-between">
                            <span className="font-semibold text-slate-800 truncate pr-2">
                              {v.name || `Casualty #${v.id}`}
                            </span>
                            <span
                              className={`px-2 py-0.5 rounded-full text-[10px] font-semibold shrink-0 ${
                                isRed
                                  ? 'bg-red-50 text-red-700 border border-red-200'
                                  : isYellow
                                  ? 'bg-amber-50 text-amber-700 border border-amber-200'
                                  : 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                              }`}
                            >
                              {v.triage_tag || 'DELAYED'}
                            </span>
                          </div>
                          <div className="text-[11px] text-slate-500">
                            Floor {v.floor || 1} • {v.vital_temp_c || 37.0}°C • {v.pulse_bpm || 80} BPM
                          </div>
                          {isDelivered && (
                            <div className="text-[11px] text-emerald-700 font-medium flex items-center space-x-1">
                              <CheckCircle2 className="w-3.5 h-3.5" />
                              <span>Beacon Dropped ({v.payload_delivered_by || 'UAV'})</span>
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {/* TAB 4: ENVIRONMENT & FAULT INJECTOR */}
              {activeTab === 'ENV' && (
                <div className="space-y-4 text-xs">
                  <div className="space-y-3 pb-3 border-b border-slate-200">
                    <div>
                      <div className="flex items-center justify-between mb-1">
                        <span className="flex items-center text-slate-700 font-medium">
                          <Wind className="w-3.5 h-3.5 mr-1.5 text-amber-600" /> Smoke / Dust:
                        </span>
                        <span className="font-semibold text-slate-900 font-mono">{Math.round(dustLevel * 100)}%</span>
                      </div>
                      <input
                        type="range"
                        min="0.0"
                        max="1.0"
                        step="0.05"
                        value={dustLevel}
                        onChange={onDustChange}
                        className="w-full accent-blue-600 cursor-pointer"
                      />
                    </div>

                    <div>
                      <div className="flex items-center justify-between mb-1">
                        <span className="flex items-center text-slate-700 font-medium">
                          <Radio className="w-3.5 h-3.5 mr-1.5 text-blue-600" /> P2P Comm Range:
                        </span>
                        <span className="font-semibold text-slate-900 font-mono">{commRange}m</span>
                      </div>
                      <input
                        type="range"
                        min="80"
                        max="450"
                        step="10"
                        value={commRange}
                        onChange={onCommRangeChange}
                        className="w-full accent-blue-600 cursor-pointer"
                      />
                    </div>
                  </div>

                  {/* Custom Fault Injector */}
                  <div className="space-y-2.5 pb-3 border-b border-slate-200">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-800">Fault Simulation</span>
                      {injectStatus && <span className="text-blue-600 font-medium">{injectStatus}</span>}
                    </div>

                    <div>
                      <label className="text-[11px] text-slate-500 block mb-1">Target Drone</label>
                      <StablePopoverSelect
                        value={selectedDroneId}
                        onChange={setSelectedDroneId}
                        compact
                        options={drones.map((d) => {
                          const st = d.operational_status || d.operationalStatus || 'HEALTHY';
                          return {
                            value: d.drone_id,
                            label: d.drone_id,
                            badge: st,
                            dotClass:
                              st === 'HEALTHY'
                                ? 'bg-emerald-500'
                                : st === 'DEGRADED'
                                ? 'bg-amber-500'
                                : 'bg-red-500'
                          };
                        })}
                      />
                    </div>

                    <div className="grid grid-cols-2 gap-2">
                      <div>
                        <label className="text-[11px] text-slate-500 block mb-1">Component</label>
                        <StablePopoverSelect
                          value={selectedComponent}
                          onChange={setSelectedComponent}
                          compact
                          options={[
                            { value: 'rgb_camera', label: 'RGB Camera' },
                            { value: 'thermal_camera', label: 'Thermal FLIR' },
                            { value: 'lidar', label: 'LiDAR' },
                            { value: 'motor', label: 'Motor' },
                            { value: 'battery', label: 'Battery' },
                            { value: 'gps', label: 'GPS / GNSS' },
                            { value: 'comm_radio', label: 'Comm Radio' }
                          ]}
                        />
                      </div>
                      <div>
                        <label className="text-[11px] text-slate-500 block mb-1">Fault Type</label>
                        <StablePopoverSelect
                          value={faultType}
                          onChange={setFaultType}
                          compact
                          options={[
                            { value: 'hardware_failure', label: 'Hardware Fail' },
                            { value: 'sensor_degradation', label: 'Sensor Drift' },
                            { value: 'rapid_discharge', label: 'Rapid Drain' },
                            { value: 'vibration_seizure', label: 'High Vibration' },
                            { value: 'packet_corruption', label: 'RF Jamming' }
                          ]}
                        />
                      </div>
                    </div>

                    <div className="flex items-center space-x-2 pt-1">
                      <button
                        onClick={triggerFault}
                        className="flex-1 py-2 rounded-lg font-medium bg-red-600 hover:bg-red-700 text-white transition cursor-pointer"
                      >
                        Inject Failure
                      </button>
                      <button
                        onClick={clearCurrentFault}
                        className="px-3 py-2 rounded-lg bg-slate-100 text-slate-700 hover:bg-slate-200 transition cursor-pointer font-medium"
                      >
                        Clear
                      </button>
                    </div>
                  </div>

                  {/* Quick Fault Scenarios (moved here from viewport footer to declutter map) */}
                  <div className="space-y-2">
                    <span className="text-[11px] font-semibold text-slate-500 block">Quick Scenarios</span>
                    <div className="grid grid-cols-2 gap-2">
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
                        className="px-2.5 py-2 rounded-lg bg-orange-50 hover:bg-orange-100 text-orange-800 border border-orange-200 font-medium transition cursor-pointer flex items-center justify-center space-x-1"
                      >
                        <Zap className="w-3 h-3" />
                        <span>Fail Alpha Cam</span>
                      </button>
                      <button
                        onClick={() => handleIsolateComm('UAV-Alpha')}
                        className="px-2.5 py-2 rounded-lg bg-indigo-50 hover:bg-indigo-100 text-indigo-800 border border-indigo-200 font-medium transition cursor-pointer flex items-center justify-center space-x-1"
                      >
                        <Radio className="w-3 h-3" />
                        <span>Isolate Alpha</span>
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
                        className="px-2.5 py-2 rounded-lg bg-amber-50 hover:bg-amber-100 text-amber-800 border border-amber-200 font-medium transition cursor-pointer flex items-center justify-center space-x-1"
                      >
                        <Zap className="w-3 h-3" />
                        <span>Fail Beta Thermal</span>
                      </button>
                      <button
                        onClick={clearAllFaults}
                        className="px-2.5 py-2 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 border border-slate-200 font-medium transition cursor-pointer"
                      >
                        Reset All Faults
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
      {/* 3. ARCHITECTURE INFO MODAL                                          */}
      {/* =================================================================== */}
      {showInfoModal && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white border border-slate-200 rounded-2xl max-w-lg w-full p-6 space-y-3 shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 pb-3">
              <div className="flex items-center space-x-2">
                <Award className="w-5 h-5 text-blue-600" />
                <h3 className="text-sm font-semibold text-slate-900">
                  Autonomous Role Adaptation &amp; Power Dynamics
                </h3>
              </div>
              <button
                onClick={() => setShowInfoModal(false)}
                className="p-1 text-slate-400 hover:text-slate-700 rounded-lg cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="text-xs text-slate-600 space-y-2.5 leading-relaxed">
              <p>
                <strong className="text-slate-900">At Mission Start:</strong> All {drones.length} UAVs deploy in{' '}
                <em>Search and exploration</em> mode with identical sensor payloads, drawing battery at a uniform{' '}
                <strong>0.35%/s</strong>.
              </p>
              <p>
                <strong className="text-slate-900">Post-Diagnosis Role Switch:</strong> When a drone suffers a
                hardware failure (e.g., RGB camera or thermal drift), Stage 3 PyTorch isolates the fault and Stage 5
                transitions it to <em>Communication relay</em>.
              </p>
              <p>
                <strong className="text-slate-900">Eco-Hover &amp; Task Auction:</strong> The relay node powers down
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
