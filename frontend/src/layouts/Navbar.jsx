import React from 'react';
import { Activity, Battery, Radio, Users, Clock } from 'lucide-react';
import { useSwarm } from '../context/SwarmContext';

export const Navbar = () => {
  const { simState, isRunning } = useSwarm();
  const drones = simState?.drones || [];
  const avgBattery = drones.length
    ? Math.round(drones.reduce((acc, d) => acc + (d.battery ?? 100), 0) / drones.length)
    : 100;
  const victimsFound = simState?.victims_detected ?? 0;
  const totalVictims = simState?.total_victims ?? 8;

  return (
    <header className="bg-white border-b border-slate-200 px-5 py-2.5 flex items-center justify-between sticky top-0 z-40">
      {/* Brand & Project Identity */}
      <div className="flex items-center space-x-3 shrink-0">
        <div className="relative">
          <div className="w-8 h-8 rounded-lg bg-blue-600 flex items-center justify-center text-white shadow-sm">
            <Activity className="w-4 h-4 text-white stroke-[2.25]" />
          </div>
          <span
            className={`absolute -top-0.5 -right-0.5 w-2.5 h-2.5 rounded-full ring-2 ring-white ${
              isRunning ? 'bg-emerald-500' : 'bg-amber-400'
            }`}
          />
        </div>

        <div className="flex items-baseline space-x-2.5">
          <h1 className="text-sm font-bold text-slate-900 tracking-tight">
            SAFE-SWARM
          </h1>
          <span className="hidden md:inline text-xs text-slate-500">
            Autonomous UAV Disaster Response
          </span>
        </div>
      </div>

      {/* Fixed-Width Telemetry Summary (zero horizontal jitter on tick updates) */}
      <div className="flex items-center space-x-2 text-xs shrink-0 tabular-nums">
        <span
          className={`w-24 justify-center py-1 rounded-full font-medium border flex items-center space-x-1.5 shrink-0 ${
            isRunning
              ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
              : 'bg-slate-100 text-slate-600 border-slate-200'
          }`}
        >
          <span className={`w-1.5 h-1.5 rounded-full shrink-0 ${isRunning ? 'bg-emerald-500' : 'bg-slate-400'}`} />
          <span>{isRunning ? 'Running' : 'Standby'}</span>
        </span>

        <div className="hidden sm:flex items-center justify-center space-x-1.5 bg-slate-50 border border-slate-200 w-24 py-1 rounded-lg text-slate-700 shrink-0">
          <Users className="w-3.5 h-3.5 text-blue-600 shrink-0" />
          <span>{drones.length} UAVs</span>
        </div>

        <div className="hidden md:flex items-center justify-center space-x-1.5 bg-slate-50 border border-slate-200 w-28 py-1 rounded-lg text-slate-700 shrink-0">
          <Battery className={`w-3.5 h-3.5 shrink-0 ${avgBattery > 40 ? 'text-emerald-600' : 'text-amber-600'}`} />
          <span>{avgBattery}% Avg</span>
        </div>

        <div className="hidden lg:flex items-center justify-center space-x-1.5 bg-slate-50 border border-slate-200 w-32 py-1 rounded-lg text-slate-700 shrink-0">
          <Radio className="w-3.5 h-3.5 text-slate-500 shrink-0" />
          <span>Victims: {victimsFound}/{totalVictims}</span>
        </div>

        <div className="flex items-center justify-center space-x-1.5 bg-slate-50 border border-slate-200 w-24 py-1 rounded-lg text-slate-700 font-medium font-mono shrink-0">
          <Clock className="w-3.5 h-3.5 text-slate-500 shrink-0" />
          <span>{(simState?.sim_time ?? 0).toFixed(1)}s</span>
        </div>
      </div>
    </header>
  );
};
