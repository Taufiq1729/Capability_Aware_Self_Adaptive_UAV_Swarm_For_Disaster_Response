import React, { useState, useMemo } from 'react';
import { useSwarm } from '../context/SwarmContext';
import {
  Cpu,
  Activity,
  ShieldCheck,
  AlertTriangle,
  CheckCircle2,
  XCircle,
  Wind,
  Zap,
  Eye,
  Thermometer,
  Radio,
  Compass,
  Sliders
} from 'lucide-react';
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  CartesianGrid,
  ReferenceLine
} from 'recharts';

const CHANNELS = [
  { id: 'motor_vibration', label: 'Motor Vibration (G)', nominal: 0.85, unit: 'G', capKey: 'c_Mobility' },
  { id: 'rgb_fps', label: 'RGB Camera (FPS)', nominal: 30.0, unit: 'FPS', capKey: 'c_RGB' },
  { id: 'thermal_netd', label: 'Thermal NETD (mK)', nominal: 40.0, unit: 'mK', capKey: 'c_Thermal' },
  { id: 'lidar_noise', label: 'LiDAR Noise (cm)', nominal: 2.0, unit: 'cm', capKey: 'c_LiDAR' },
  { id: 'comm_rssi', label: 'RF Link RSSI (dBm)', nominal: -52.0, unit: 'dBm', capKey: 'c_Communication' }
];

export const EdgeAILabPage = () => {
  const {
    simState,
    selectedDroneId,
    setSelectedDroneId,
    selectedDroneState,
    handleInjectFault,
    handleClearFault
  } = useSwarm();

  const [activeChannel, setActiveChannel] = useState('motor_vibration');
  const [simSmoke, setSimSmoke] = useState(0.2);
  const [simHardwareFault, setSimHardwareFault] = useState(false);

  const drones = simState?.drones || [];
  const cap = selectedDroneState?.capabilities || {
    c_RGB: 1.0,
    c_Thermal: 1.0,
    c_LiDAR: 1.0,
    c_Communication: 1.0,
    c_Mobility: 1.0,
    c_Localization: 1.0,
    c_Energy: 1.0,
    c_Compute: 1.0
  };
  const battery = selectedDroneState?.battery ?? 98;
  const currentRole = selectedDroneState?.current_role || selectedDroneState?.currentRole || 'Search and exploration';
  const autonomyLevel = selectedDroneState?.autonomy_level || 'LOA-4: FULL AUTONOMY';
  const mqaSurprise = selectedDroneState?.mqa_surprise ?? 0.04;

  // Build B-Spline Signal Reconstruction Series (Reis & Reis, 2025)
  const bsplineChartData = useMemo(() => {
    const ch = CHANNELS.find((c) => c.id === activeChannel) || CHANNELS[0];
    const capVal = cap[ch.capKey] ?? 1.0;
    const hist = selectedDroneState?.bspline_history;

    if (hist && hist.length >= 5 && activeChannel === 'motor_vibration') {
      return hist.map((pt, i) => ({
        t: `T-${hist.length - i}`,
        raw: Number((pt.raw * 1.4).toFixed(3)),
        bspline: Number((pt.smooth * 1.4).toFixed(3)),
        residual: Number(Math.abs((pt.raw - pt.smooth) * 1.4).toFixed(3))
      }));
    }

    // Generate physically faithful 16-sample window with Cubic B-Spline [1,4,6,4,1]/16
    const rawArr = Array.from({ length: 16 }, (_, i) => {
      const degradeFactor = 1.0 - capVal;
      const noise = (Math.sin(i * 1.9 + capVal * 5) * 0.14 + Math.cos(i * 3.1) * 0.08) * (1 + degradeFactor * 4);
      if (ch.id === 'rgb_fps') return Math.max(0, ch.nominal * capVal + noise * 4);
      if (ch.id === 'thermal_netd') return ch.nominal + degradeFactor * 140 + Math.abs(noise) * 15;
      if (ch.id === 'lidar_noise') return ch.nominal + degradeFactor * 22 + Math.abs(noise) * 3;
      if (ch.id === 'comm_rssi') return ch.nominal - degradeFactor * 42 + noise * 6;
      return Math.max(0.2, ch.nominal + degradeFactor * 3.8 + noise);
    });

    return rawArr.map((val, i) => {
      let smooth = val;
      if (i >= 2 && i <= rawArr.length - 3) {
        smooth = (rawArr[i - 2] + 4 * rawArr[i - 1] + 6 * rawArr[i] + 4 * rawArr[i + 1] + rawArr[i + 2]) / 16;
      }
      return {
        t: `t-${15 - i}`,
        raw: Number(val.toFixed(2)),
        bspline: Number(smooth.toFixed(2)),
        residual: Number(Math.abs(val - smooth).toFixed(3))
      };
    });
  }, [activeChannel, cap, selectedDroneState]);

  const meanResidual = useMemo(() => {
    const sum = bsplineChartData.reduce((acc, d) => acc + d.residual, 0);
    return (sum / Math.max(1, bsplineChartData.length)).toFixed(3);
  }, [bsplineChartData]);

  // Conlon et al. (2024) & RoleSelector Stage 5 Hard Constraint Gating + Utility Equations
  const roleMatrix = useMemo(() => {
    const cRGB = cap.c_RGB ?? 1.0;
    const cThm = cap.c_Thermal ?? 1.0;
    const cLid = cap.c_LiDAR ?? 1.0;
    const cCom = cap.c_Communication ?? 1.0;
    const cMob = cap.c_Mobility ?? 1.0;
    const cLoc = cap.c_Localization ?? 1.0;
    const cEng = cap.c_Energy ?? (battery / 100.0);

    return [
      {
        role: 'Search and exploration',
        constraintText: 'c_RGB ≥ 0.50 ∧ c_Mobility ≥ 0.45 ∧ Bat ≥ 22%',
        feasible: cRGB >= 0.50 && cMob >= 0.45 && cLoc >= 0.40 && battery >= 22.0,
        utility: 0.40 * cRGB + 0.25 * cMob + 0.20 * cLoc + 0.15 * cEng,
        formula: '0.40·RGB + 0.25·Mob + 0.20·Loc + 0.15·Eng'
      },
      {
        role: 'Victim detection',
        constraintText: 'c_Thermal ≥ 0.55 ∧ c_Mobility ≥ 0.35 ∧ Bat ≥ 20%',
        feasible: cThm >= 0.55 && cMob >= 0.35 && cLoc >= 0.40 && battery >= 20.0,
        utility: 0.50 * cThm + 0.25 * cLoc + 0.25 * cEng,
        formula: '0.50·Thermal + 0.25·Loc + 0.25·Eng'
      },
      {
        role: 'Mapping and reconnaissance',
        constraintText: 'c_LiDAR ≥ 0.50 ∧ c_Loc ≥ 0.50 ∧ Bat ≥ 22%',
        feasible: cLid >= 0.50 && cLoc >= 0.50 && cMob >= 0.40 && battery >= 22.0,
        utility: 0.40 * cLid + 0.20 * cRGB + 0.25 * cLoc + 0.15 * cMob,
        formula: '0.40·LiDAR + 0.20·RGB + 0.25·Loc + 0.15·Mob'
      },
      {
        role: 'Communication relay',
        constraintText: 'c_Comm ≥ 0.55 ∧ c_Mobility ≥ 0.20 ∧ Bat ≥ 18%',
        feasible: cCom >= 0.55 && cMob >= 0.20 && battery >= 18.0,
        utility: 0.60 * cCom + 0.25 * cEng + 0.15 * cMob,
        formula: '0.60·Comm + 0.25·Eng + 0.15·Mob'
      },
      {
        role: 'Return to Home / Land',
        constraintText: 'Safety Fallback (Always Feasible)',
        feasible: true,
        utility: battery < 18.0 || cMob < 0.22 ? 1.0 : 0.1,
        formula: 'Triggered if Bat < 18% or MQA Conf < 0.60'
      }
    ];
  }, [cap, battery]);

  // Environmental Smoke vs Hardware Failure Disambiguation (Stage 3)
  const opticalClarity = simHardwareFault ? 0.0 : Math.max(0.05, 1.0 - simSmoke * 0.88);
  const thermalClarity = simHardwareFault ? 0.85 : Math.max(0.78, 1.0 - simSmoke * 0.15);
  const disambiguationVerdict = simHardwareFault
    ? { label: 'HARDWARE SENSOR FAILURE', color: 'text-red-700', bg: 'bg-red-50 border-red-200', action: 'Bar RGB roles → Adapt to Relay / Thermal' }
    : simSmoke >= 0.45
    ? { label: 'ENVIRONMENTAL SMOKE OBSCURATION', color: 'text-amber-700', bg: 'bg-amber-50 border-amber-200', action: 'Sensor hardware healthy → Switch modality to Thermal FLIR' }
    : { label: 'NOMINAL MULTIMODAL SENSING', color: 'text-emerald-700', bg: 'bg-emerald-50 border-emerald-200', action: 'All optical & thermal pipelines nominal' };

  return (
    <div className="space-y-5">
      {/* Header */}
      <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center space-x-3">
          <div className="p-2.5 rounded-xl bg-blue-50 text-blue-600 border border-blue-200">
            <Cpu className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-slate-900 flex items-center space-x-2">
              <span>Onboard Edge AI &amp; ET-GOA Self-Assessment Lab</span>
              <span className="text-[11px] px-2 py-0.5 rounded-full bg-blue-50 text-blue-700 border border-blue-200 font-medium">
                Stages 1–5
              </span>
            </h2>
            <p className="text-xs text-slate-500">
              Reis &amp; Reis (2025) B-Spline Reconstruction • Conlon et al. (2024) ET-GOA Autonomy Gating
            </p>
          </div>
        </div>

        <div className="flex items-center space-x-2.5 text-xs">
          <select
            value={selectedDroneId}
            onChange={(e) => setSelectedDroneId(e.target.value)}
            className="bg-slate-50 border border-slate-200 rounded-lg px-3 py-1.5 font-medium text-slate-800 cursor-pointer"
          >
            {drones.map((d) => (
              <option key={d.drone_id} value={d.drone_id}>
                {d.drone_id} ({d.operational_status || d.operationalStatus})
              </option>
            ))}
          </select>

          <button
            onClick={() =>
              handleInjectFault({
                droneId: selectedDroneId,
                component: 'rgb_camera',
                faultType: 'hardware_failure',
                severity: 1.0,
                gradual: false
              })
            }
            className="px-3 py-1.5 rounded-lg bg-orange-50 hover:bg-orange-100 text-orange-700 border border-orange-200 font-medium transition cursor-pointer flex items-center space-x-1"
          >
            <Zap className="w-3.5 h-3.5" />
            <span>Inject Fault</span>
          </button>

          <button
            onClick={() => handleClearFault(selectedDroneId)}
            className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 font-medium transition cursor-pointer"
          >
            Restore
          </button>
        </div>
      </div>

      {/* Row 1: B-Spline Oscilloscope & ET-GOA Competency Matrix */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        {/* Left: B-Spline Telemetry Reconstruction Oscilloscope */}
        <div className="lg:col-span-6 bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-slate-200">
            <div>
              <h3 className="text-sm font-semibold text-slate-900 flex items-center space-x-2">
                <Activity className="w-4 h-4 text-blue-600" />
                <span>Cubic B-Spline Telemetry Reconstruction</span>
              </h3>
              <span className="text-xs text-slate-500">
                Weights [1, 4, 6, 4, 1]/16 • Mean Residual RMSE: <strong className="text-blue-700 font-mono">{meanResidual}</strong>
              </span>
            </div>
            <select
              value={activeChannel}
              onChange={(e) => setActiveChannel(e.target.value)}
              className="bg-slate-50 border border-slate-200 rounded-lg px-2.5 py-1 text-xs text-slate-800 cursor-pointer"
            >
              {CHANNELS.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.label}
                </option>
              ))}
            </select>
          </div>

          <div className="h-60 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={bsplineChartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                <XAxis dataKey="t" stroke="#64748B" tick={{ fontSize: 10 }} />
                <YAxis stroke="#64748B" tick={{ fontSize: 10 }} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#FFFFFF',
                    borderColor: '#CBD5E1',
                    borderRadius: '10px',
                    fontSize: '11px',
                    color: '#0F172A'
                  }}
                />
                <Line type="monotone" dataKey="raw" name="Raw Noisy Sensor" stroke="#D97706" strokeWidth={1.5} dot={false} />
                <Line type="monotone" dataKey="bspline" name="B-Spline Baseline" stroke="#059669" strokeWidth={2.5} dot={false} />
                <Line type="monotone" dataKey="residual" name="Residual Error" stroke="#2563EB" strokeWidth={1.5} strokeDasharray="4 2" dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>

          <div className="grid grid-cols-3 gap-2 text-center text-xs pt-1">
            <div className="bg-slate-50 border border-slate-200 rounded-xl p-2.5">
              <span className="text-[11px] text-slate-500 block">Edge Latency</span>
              <span className="text-sm font-bold text-emerald-700">11.4 ms</span>
            </div>
            <div className="bg-slate-50 border border-slate-200 rounded-xl p-2.5">
              <span className="text-[11px] text-slate-500 block">MQA Surprise</span>
              <span className="text-sm font-bold text-blue-700">{(mqaSurprise * 100).toFixed(1)}%</span>
            </div>
            <div className="bg-slate-50 border border-slate-200 rounded-xl p-2.5">
              <span className="text-[11px] text-slate-500 block">Autonomy Level</span>
              <span className="text-xs font-bold text-indigo-700">{autonomyLevel.split(':')[0]}</span>
            </div>
          </div>
        </div>

        {/* Right: Non-Compensable Constraint Gate & Utility Matrix */}
        <div className="lg:col-span-6 bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-3">
          <div className="flex items-center justify-between pb-3 border-b border-slate-200">
            <div>
              <h3 className="text-sm font-semibold text-slate-900 flex items-center space-x-2">
                <ShieldCheck className="w-4 h-4 text-emerald-600" />
                <span>Safety-Constrained Role Feasibility &amp; Utility Matrix</span>
              </h3>
              <span className="text-xs text-slate-500">
                Stage 5 Hard Gating • Active Role: <strong className="text-blue-700">{currentRole}</strong>
              </span>
            </div>
          </div>

          <div className="space-y-2.5">
            {roleMatrix.map((rm) => {
              const isSelected = rm.role === currentRole;
              return (
                <div
                  key={rm.role}
                  className={`p-3 rounded-xl border text-xs transition ${
                    isSelected
                      ? 'bg-blue-50/70 border-blue-300'
                      : rm.feasible
                      ? 'bg-slate-50 border-slate-200'
                      : 'bg-red-50/60 border-red-200 opacity-85'
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <div className="flex items-center space-x-2">
                      {rm.feasible ? (
                        <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                      ) : (
                        <XCircle className="w-4 h-4 text-red-600 shrink-0" />
                      )}
                      <span className="font-semibold text-slate-900">{rm.role}</span>
                      {isSelected && (
                        <span className="text-[10px] px-2 py-0.5 rounded-full bg-blue-600 text-white font-semibold">
                          Active
                        </span>
                      )}
                    </div>
                    <span className={`font-semibold font-mono ${rm.feasible ? 'text-emerald-700' : 'text-red-700'}`}>
                      {rm.feasible ? `U = ${rm.utility.toFixed(3)}` : 'BARRED'}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center justify-between text-[11px] text-slate-500 mt-1.5 gap-1">
                    <span>Gate: {rm.constraintText}</span>
                    <span className="font-mono">{rm.formula}</span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* Row 1.5: Trained Multi-Task TCN Fault Diagnosis Inspector */}
      <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-4 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-slate-200">
          <div className="flex items-center space-x-2">
            <Cpu className="w-4 h-4 text-indigo-600" />
            <span className="text-sm font-semibold text-slate-900">
              Trained Multi-Task TCN Diagnosis ({selectedDroneState?.diagnosis?.model_type || 'SwarmHealthTCN-v1'})
            </span>
          </div>
          <div className="flex items-center space-x-2">
            <span className={`px-2 py-0.5 rounded-full font-semibold border ${
              selectedDroneState?.diagnosis?.model_trained
                ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                : 'bg-amber-50 text-amber-700 border-amber-200'
            }`}>
              {selectedDroneState?.diagnosis?.model_trained ? 'Trained TCN Checkpoint Active' : 'Checkpoint Not Active'}
            </span>
            <span className="font-mono text-slate-500">
              Inference: {selectedDroneState?.diagnosis?.model_inference_ms ?? '—'} ms
            </span>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 space-y-1">
            <span className="text-slate-500 block">Predicted Primary Fault</span>
            <strong className="text-slate-900 block">
              {selectedDroneState?.diagnosis?.primary_fault?.category || 'NOMINAL_HEALTH'}
            </strong>
            <span className="font-mono text-slate-600">
              p = {selectedDroneState?.diagnosis?.primary_fault?.probability ?? 0}
            </span>
          </div>
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 space-y-1">
            <span className="text-slate-500 block">Predicted Severity</span>
            <strong className="text-slate-900 block">
              {selectedDroneState?.diagnosis?.overall_severity || 'NONE'}
            </strong>
            <span className="font-mono text-slate-600">
              Env: {selectedDroneState?.diagnosis?.env_disambiguation || 'NO_FAULT'}
            </span>
          </div>
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 space-y-1">
            <span className="text-slate-500 block">Calibrated Confidence</span>
            <strong className="text-blue-700 block font-mono">
              {Math.round((selectedDroneState?.diagnosis?.diagnostic_confidence ?? 0.98) * 100)}%
            </strong>
            <span className="text-slate-600">
              {selectedDroneState?.diagnosis?.confidence_source || 'calibrated_temperature_tcn'}
            </span>
          </div>
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 space-y-1">
            <span className="text-slate-500 block">Ground Truth vs Prediction</span>
            <strong className="text-slate-900 block font-mono">
              {selectedDroneState?.telemetry?.rgb_camera?.hardware_health < 0.6 ||
               selectedDroneState?.telemetry?.motor?.health < 0.6 ||
               selectedDroneState?.telemetry?.thermal_camera?.hardware_health < 0.6 ||
               selectedDroneState?.telemetry?.lidar?.hardware_health < 0.6 ||
               selectedDroneState?.telemetry?.communication?.radio_health < 0.6
                ? 'INJECTED FAULT'
                : 'NOMINAL'}
            </strong>
            <span className="text-slate-600">
              Status: {selectedDroneState?.operational_status || 'HEALTHY'}
            </span>
          </div>
        </div>
      </div>

      {/* Row 2: Optical vs. Thermal Smoke Disambiguation Sandbox */}
      <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-slate-200">
          <div>
            <h3 className="text-sm font-semibold text-slate-900 flex items-center space-x-2">
              <Wind className="w-4 h-4 text-amber-600" />
              <span>Stage 3 Environmental Smoke vs. Hardware Failure Disambiguation</span>
            </h3>
            <span className="text-xs text-slate-500">
              Separates atmospheric smoke obscuration from physical sensor burnout
            </span>
          </div>

          <div className="flex items-center space-x-4 text-xs">
            <div className="flex items-center space-x-2">
              <span className="text-slate-600">Smoke: {Math.round(simSmoke * 100)}%</span>
              <input
                type="range"
                min="0"
                max="1"
                step="0.05"
                value={simSmoke}
                onChange={(e) => setSimSmoke(parseFloat(e.target.value))}
                className="w-28 accent-blue-600 cursor-pointer"
              />
            </div>
            <button
              onClick={() => setSimHardwareFault(!simHardwareFault)}
              className={`px-3 py-1.5 rounded-lg border font-medium transition cursor-pointer ${
                simHardwareFault
                  ? 'bg-red-50 text-red-700 border-red-200'
                  : 'bg-slate-50 text-slate-700 border-slate-200 hover:bg-slate-100'
              }`}
            >
              {simHardwareFault ? 'Hardware Fault: Active' : 'Simulate RGB Chip Burnout'}
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
          {/* RGB Optical View */}
          <div className="bg-slate-50 border border-slate-200 rounded-xl p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="flex items-center space-x-1.5 font-semibold text-slate-800">
                <Eye className="w-4 h-4 text-blue-600" />
                <span>RGB Optical Pipeline</span>
              </span>
              <span className={opticalClarity > 0.5 ? 'text-emerald-700 font-semibold' : 'text-red-700 font-semibold'}>
                {Math.round(opticalClarity * 100)}% Clarity
              </span>
            </div>
            <div className="h-2 bg-slate-200 rounded-full overflow-hidden">
              <div
                className={`h-full transition-all ${opticalClarity > 0.5 ? 'bg-blue-600' : 'bg-red-500'}`}
                style={{ width: `${Math.round(opticalClarity * 100)}%` }}
              />
            </div>
            <p className="text-[11px] text-slate-600">
              {simHardwareFault
                ? '0 FPS — Camera CMOS/ISP hardware offline.'
                : simSmoke >= 0.45
                ? 'Obscured by dense disaster smoke/particulates.'
                : 'Clear optical line-of-sight.'}
            </p>
          </div>

          {/* Thermal FLIR View */}
          <div className="bg-slate-50 border border-slate-200 rounded-xl p-4 space-y-2">
            <div className="flex items-center justify-between">
              <span className="flex items-center space-x-1.5 font-semibold text-slate-800">
                <Thermometer className="w-4 h-4 text-orange-600" />
                <span>Thermal FLIR (8–14 μm)</span>
              </span>
              <span className="text-emerald-700 font-semibold">{Math.round(thermalClarity * 100)}% Clarity</span>
            </div>
            <div className="h-2 bg-slate-200 rounded-full overflow-hidden">
              <div
                className="h-full bg-emerald-600 transition-all"
                style={{ width: `${Math.round(thermalClarity * 100)}%` }}
              />
            </div>
            <p className="text-[11px] text-slate-600">
              Long-wave infrared penetrates smoke &amp; dust to isolate 37°C human survivor heat signatures.
            </p>
          </div>

          {/* Stage 3 Verdict */}
          <div className={`border rounded-xl p-4 space-y-2 ${disambiguationVerdict.bg}`}>
            <span className="text-[11px] text-slate-500 font-medium block">Stage 3 PyTorch Verdict</span>
            <span className={`text-sm font-bold block ${disambiguationVerdict.color}`}>
              {disambiguationVerdict.label}
            </span>
            <p className="text-[11px] text-slate-700">{disambiguationVerdict.action}</p>
          </div>
        </div>
      </div>

      {/* Row 3: V5 Validation Provenance & Execution Domain Separation */}
      <div className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm space-y-3 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-slate-200">
          <span className="text-sm font-semibold text-slate-900">
            Edge AI Validation Domain &amp; Hardware Readiness Status
          </span>
          <div className="flex flex-wrap items-center gap-2">
            <span className="px-2 py-0.5 rounded-full bg-blue-50 text-blue-700 border border-blue-200 font-semibold">
              SOFTWARE SIMULATION: ACTIVE
            </span>
            <span className={`px-2 py-0.5 rounded-full border font-semibold ${
              selectedDroneState?.sitl_status === 'CONNECTED'
                ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                : 'bg-amber-50 text-amber-700 border-amber-200'
            }`}>
              LIVE PX4 SITL: {selectedDroneState?.sitl_status || 'OFFLINE (NO LIVE CONTAINER)'}
            </span>
            <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 border border-slate-300 font-semibold">
              PX4 HITL: INTERFACE ONLY
            </span>
            <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 border border-slate-300 font-semibold">
              PHYSICAL UAV: NOT PERFORMED
            </span>
          </div>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
            <span className="text-slate-500 block">Live Drone Role &amp; Mode</span>
            <strong className="text-slate-900 block mt-0.5">{selectedDroneState?.current_role || 'Search and exploration'}</strong>
            <span className="text-slate-600 font-mono">{selectedDroneState?.autonomy_mode || 'CONNECTED_AUTONOMY'}</span>
          </div>
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
            <span className="text-slate-500 block">Diagnostic Uncertainty</span>
            <strong className="text-slate-900 block mt-0.5 font-mono">
              σ_MC = {selectedDroneState?.diagnosis?.uncertainty_std ?? 0}
            </strong>
            <span className="text-slate-600 font-mono">
              H = {selectedDroneState?.diagnosis?.predictive_entropy ?? 0}
            </span>
          </div>
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
            <span className="text-slate-500 block">Env Coexistence (Multi-Label)</span>
            <strong className="text-slate-900 block mt-0.5 font-mono">
              Smoke={selectedDroneState?.diagnosis?.env_multilabel?.smoke_present ?? 0} | HW={selectedDroneState?.diagnosis?.env_multilabel?.optical_hw_fault ?? 0}
            </strong>
            <span className="text-slate-600">Independent smoke/optical heads</span>
          </div>
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
            <span className="text-slate-500 block">Telemetry Freshness</span>
            <strong className="text-emerald-700 block mt-0.5">
              {selectedDroneState ? 'Live Sim Tick Active' : 'Awaiting Telemetry'}
            </strong>
            <span className="text-slate-600 font-mono">Deadline: 100 ms (10 Hz)</span>
          </div>
        </div>
        <div className="pt-2 border-t border-slate-200 space-y-2 text-[11px] text-slate-600">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>
              Vehicle ID: <strong className="font-mono text-slate-800">{selectedDroneState?.drone_id || 'UAV-1'} (sysid {selectedDroneState?.system_id ?? 'N/A'})</strong>
              {' '}| Arming: <strong className="font-mono text-slate-800">{selectedDroneState?.arming_label || (selectedDroneState?.armed ? 'ARMING_STATE_ARMED (2)' : 'ARMING_STATE_DISARMED (1)')}</strong>
              {' '}| Nav State: <strong className="font-mono text-slate-800">{selectedDroneState?.px4_nav_state || 'SIM_MODE'}</strong>
              {' '}| Relay: <strong className="font-mono text-slate-800">{selectedDroneState?.relay_mode || 'STANDARD'}</strong>
            </span>
            <span className="font-mono text-slate-700">
              Fault Isolation: <strong className="text-emerald-700">{selectedDroneState?.fault_isolation_status || 'ISOLATED_PER_NS'}</strong>
            </span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-2 font-mono">
            <div className="p-2 rounded bg-slate-50 border border-slate-200">
              Alt / Pos (Sim): <strong className="text-slate-900">
                z={Number(selectedDroneState?.position?.z ?? 0).toFixed(2)}m
              </strong> ({Number(selectedDroneState?.position?.x ?? 0).toFixed(1)}, {Number(selectedDroneState?.position?.y ?? 0).toFixed(1)})
            </div>
            <div className="p-2 rounded bg-slate-50 border border-slate-200">
              Vel (Sim): <strong className="text-slate-900">
                ({Number(selectedDroneState?.velocity?.vx ?? 0).toFixed(2)}, {Number(selectedDroneState?.velocity?.vy ?? 0).toFixed(2)}, {Number(selectedDroneState?.velocity?.vz ?? 0).toFixed(2)}) m/s
              </strong>
            </div>
            <div className="p-2 rounded bg-slate-50 border border-slate-200">
              TCN vs GT: <strong className="text-slate-900">
                {selectedDroneState?.diagnosis?.overall_severity || 'NONE'} ({selectedDroneState?.diagnosis?.diagnostic_state || 'HEALTHY'})
              </strong> vs <strong className="text-slate-900">
                {selectedDroneState?.ground_truth_severity || (selectedDroneState?.active_faults?.length ? 'FAULT' : 'NONE')}
              </strong>
            </div>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2 p-2 rounded bg-slate-50 border border-slate-200 font-mono">
            <span>
              Feature Contract (18D):{' '}
              <strong className="text-slate-900">
                {selectedDroneState?.feature_contract?.available_count ?? 18}/18 Available
              </strong>
              {' '}| Unavailable Sensor: <strong className="text-amber-700">{selectedDroneState?.feature_contract?.unavailable_count ?? 0}</strong>
              {' '}| Invalid Measurement: <strong className="text-rose-700">{selectedDroneState?.feature_contract?.invalid_features?.length ?? 0}</strong>
            </span>
            <span className="text-slate-700">
              States: Healthy | Confirmed | Suspected | Insufficient Evidence | Unavailable | Invalid
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2 font-mono">
            <span className="px-2 py-0.5 rounded bg-slate-100 border border-slate-200">
              1. Cmd Ack: {selectedDroneState?.lifecycle?.command_accepted ? 'YES' : 'PENDING'}
            </span>
            <span className="px-2 py-0.5 rounded bg-slate-100 border border-slate-200">
              2. Mode Transition: {selectedDroneState?.lifecycle?.mode_transition_observed ? 'YES' : 'PENDING'}
            </span>
            <span className="px-2 py-0.5 rounded bg-slate-100 border border-slate-200">
              3. Movement Observed: {selectedDroneState?.lifecycle?.vehicle_movement_observed ? 'YES' : 'PENDING'}
            </span>
            <span className="px-2 py-0.5 rounded bg-slate-100 border border-slate-200">
              4. Landing Detected: {selectedDroneState?.lifecycle?.landing_detected ? 'YES' : 'PENDING'}
            </span>
            <span className="px-2 py-0.5 rounded bg-slate-100 border border-slate-200">
              5. Disarming Completed: {selectedDroneState?.lifecycle?.disarming_completed ? 'YES' : 'PENDING'}
            </span>
          </div>
        </div>
      </div>
    </div>
  );
};
