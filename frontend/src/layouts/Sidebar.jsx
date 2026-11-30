import React, { useState } from 'react';
import { NavLink } from 'react-router-dom';
import {
  Compass,
  Cpu,
  Network,
  BarChart3,
  ShieldCheck,
  ChevronLeft,
  ChevronRight,
  Info
} from 'lucide-react';
import { useSwarm } from '../context/SwarmContext';

const navItems = [
  { path: '/simulation', label: 'Tactical Swarm Arena', icon: Compass, tag: '3D' },
  { path: '/edge-lab', label: 'Edge AI & ET-GOA Lab', icon: Cpu, tag: 'AI' },
  { path: '/coordination', label: 'Decentralized P2P', icon: Network, tag: 'MESH' },
  { path: '/analytics', label: 'Research Benchmark', icon: BarChart3, tag: 'DATA' },
  { path: '/about', label: 'About SAFE-SWARM', icon: Info, tag: 'INFO' },
];

export const Sidebar = () => {
  const [collapsed, setCollapsed] = useState(false);
  const { simState } = useSwarm();
  const drones = simState?.drones || [];
  const healthyCount = drones.filter((d) => (d.operationalStatus || d.operational_status) === 'HEALTHY').length;
  const degradedCount = drones.filter((d) => (d.operationalStatus || d.operational_status) === 'DEGRADED').length;
  const criticalCount = drones.filter((d) => (d.operationalStatus || d.operational_status) === 'CRITICAL').length;

  return (
    <aside
      className={`${
        collapsed ? 'w-16 px-2' : 'w-56 px-3'
      } bg-[#070B14]/95 backdrop-blur-xl border-r border-slate-800/80 flex flex-col justify-between h-[calc(100vh-49px)] sticky top-[49px] py-3 select-none z-20 transition-all duration-200 shrink-0`}
    >
      <div className="space-y-4">
        {/* Collapse Toggle Header */}
        <div className={`flex items-center ${collapsed ? 'justify-center' : 'justify-between px-2'}`}>
          {!collapsed && (
            <span className="text-[10px] font-bold text-slate-500 uppercase tracking-widest font-mono">
              WORKSPACE
            </span>
          )}
          <button
            onClick={() => setCollapsed(!collapsed)}
            className="p-1 rounded-lg bg-slate-900 border border-slate-800 text-slate-400 hover:text-cyan-400 hover:border-cyan-500/40 transition cursor-pointer"
            title={collapsed ? 'Expand Sidebar' : 'Collapse Sidebar'}
          >
            {collapsed ? <ChevronRight className="w-3.5 h-3.5" /> : <ChevronLeft className="w-3.5 h-3.5" />}
          </button>
        </div>

        {/* Navigation Links */}
        <nav className="space-y-1">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.path}
                to={item.path}
                title={collapsed ? item.label : undefined}
                className={({ isActive }) =>
                  `group relative flex items-center ${
                    collapsed ? 'justify-center px-2 py-2.5' : 'justify-between px-3 py-2.5'
                  } rounded-xl text-xs font-medium transition-all duration-150 ${
                    isActive
                      ? 'bg-cyan-950/70 text-cyan-300 border border-cyan-500/40 shadow-[0_0_12px_rgba(6,182,212,0.12)] font-semibold'
                      : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/50 border border-transparent'
                  }`
                }
              >
                {({ isActive }) => (
                  <>
                    <div className="flex items-center space-x-2.5 min-w-0">
                      <Icon
                        className={`w-4 h-4 shrink-0 ${
                          isActive ? 'text-cyan-400' : 'text-slate-500 group-hover:text-slate-300'
                        }`}
                      />
                      {!collapsed && <span className="font-mono truncate">{item.label}</span>}
                    </div>
                    {!collapsed && (
                      <span
                        className={`text-[9px] px-1.5 py-0.5 rounded font-mono font-bold ${
                          isActive
                            ? 'bg-cyan-500/20 text-cyan-300'
                            : 'bg-slate-900 text-slate-500'
                        }`}
                      >
                        {item.tag}
                      </span>
                    )}
                  </>
                )}
              </NavLink>
            );
          })}
        </nav>
      </div>

      {/* Compact Swarm Health Summary Pill */}
      <div className="border-t border-slate-800/80 pt-3">
        {collapsed ? (
          <div className="flex flex-col items-center space-y-1.5 text-[10px] font-mono">
            <span className="w-2.5 h-2.5 rounded-full bg-emerald-400" title={`Nominal: ${healthyCount}`} />
            {degradedCount > 0 && (
              <span className="w-2.5 h-2.5 rounded-full bg-amber-400 animate-pulse" title={`Degraded: ${degradedCount}`} />
            )}
            {criticalCount > 0 && (
              <span className="w-2.5 h-2.5 rounded-full bg-red-400 animate-ping" title={`Critical: ${criticalCount}`} />
            )}
          </div>
        ) : (
          <div className="bg-slate-900/70 rounded-xl p-2.5 border border-slate-800/80 space-y-2 text-[11px] font-mono">
            <div className="flex items-center justify-between text-slate-400">
              <span className="flex items-center space-x-1.5">
                <ShieldCheck className="w-3.5 h-3.5 text-cyan-400" />
                <span className="text-[10px] uppercase font-bold">Fleet Health</span>
              </span>
              <span className="text-emerald-400 font-bold">{healthyCount}/{drones.length} OK</span>
            </div>
            <div className="flex items-center space-x-1 h-1.5 rounded-full overflow-hidden bg-slate-800">
              {drones.length > 0 && (
                <>
                  <div
                    className="bg-emerald-400 h-full transition-all"
                    style={{ width: `${(healthyCount / drones.length) * 100}%` }}
                  />
                  <div
                    className="bg-amber-400 h-full transition-all"
                    style={{ width: `${(degradedCount / drones.length) * 100}%` }}
                  />
                  <div
                    className="bg-red-400 h-full transition-all"
                    style={{ width: `${(criticalCount / drones.length) * 100}%` }}
                  />
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </aside>
  );
};
