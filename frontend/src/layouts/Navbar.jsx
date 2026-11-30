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
    <header className="bg-[#0B111E]/95 backdrop-blur-md border-b border-slate-800/90 px-5 py-2 flex items-center justify-between sticky top-0 z-40 shadow-lg">
      {/* Brand & Project Identity */}
      <div className="flex items-center space-x-3">
        <div className="relative">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-tr from-cyan-600 via-sky-500 to-emerald-400 flex items-center justify-center text-white font-black shadow-cyan-glow">
            <Activity className="w-4 h-4 text-slate-950 stroke-[2.5]" />
          </div>
          <span
            className={`absolute -top-0.5 -right-0.5 w-2.5 h-2.5 rounded-full ring-2 ring-[#0B111E] ${
              isRunning ? 'bg-emerald-400 animate-pulse' : 'bg-amber-400'
            }`}
          />
        </div>

        <div className="flex items-baseline space-x-2.5">
          <h1 className="text-sm font-bold text-white tracking-wider font-mono">
            SAFE-SWARM
          </h1>
          <span className="hidden md:inline text-[11px] text-slate-500 font-mono">
            // Autonomous UAV Disaster Command
          </span>
        </div>
      </div>

      {/* QGroundControl / Lattice-Style Global Telemetry Strip */}
      <div className="flex items-center space-x-2 sm:space-x-3 text-[11px] font-mono">
        <span
          className={`px-2 py-0.5 rounded-md font-bold border flex items-center space-x-1.5 ${
            isRunning
              ? 'bg-emerald-950/70 text-emerald-400 border-emerald-500/40'
              : 'bg-slate-900 text-amber-400 border-amber-500/30'
          }`}
        >
          <span className={`w-1.5 h-1.5 rounded-full ${isRunning ? 'bg-emerald-400 animate-ping' : 'bg-amber-400'}`} />
          <span>{isRunning ? 'LIVE' : 'STANDBY'}</span>
        </span>

        <div className="hidden sm:flex items-center space-x-1 bg-slate-900/90 border border-slate-800 px-2 py-0.5 rounded-md text-slate-300">
          <Users className="w-3 h-3 text-cyan-400" />
          <span>{drones.length} UAVs</span>
        </div>

        <div className="hidden md:flex items-center space-x-1 bg-slate-900/90 border border-slate-800 px-2 py-0.5 rounded-md text-slate-300">
          <Battery className={`w-3 h-3 ${avgBattery > 40 ? 'text-emerald-400' : 'text-amber-400'}`} />
          <span>{avgBattery}% Avg</span>
        </div>

        <div className="hidden lg:flex items-center space-x-1 bg-slate-900/90 border border-slate-800 px-2 py-0.5 rounded-md text-slate-300">
          <Radio className="w-3 h-3 text-purple-400" />
          <span>Victims: {victimsFound}/{totalVictims}</span>
        </div>

        <div className="flex items-center space-x-1 bg-slate-900/90 border border-slate-800 px-2 py-0.5 rounded-md text-cyan-300">
          <Clock className="w-3 h-3 text-cyan-400" />
          <span>{simState?.sim_time ?? 0}s</span>
        </div>
      </div>
    </header>
  );
};
