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
  { path: '/simulation', label: 'Swarm Arena', icon: Compass },
  { path: '/edge-lab', label: 'Edge AI Lab', icon: Cpu },
  { path: '/coordination', label: 'P2P Mesh', icon: Network },
  { path: '/analytics', label: 'Benchmarks', icon: BarChart3 },
  { path: '/about', label: 'Architecture', icon: Info },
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
      } bg-white border-r border-slate-200 flex flex-col justify-between h-[calc(100vh-53px)] sticky top-[53px] py-4 select-none z-20 transition-all duration-200 shrink-0`}
    >
      <div className="space-y-4">
        {/* Collapse Toggle Header */}
        <div className={`flex items-center ${collapsed ? 'justify-center' : 'justify-between px-2'}`}>
          {!collapsed && (
            <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">
              Navigation
            </span>
          )}
          <button
            onClick={() => setCollapsed(!collapsed)}
            className="p-1.5 rounded-lg bg-slate-50 border border-slate-200 text-slate-500 hover:text-slate-800 hover:bg-slate-100 transition cursor-pointer"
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
                  `group flex items-center ${
                    collapsed ? 'justify-center px-2 py-2.5' : 'px-3 py-2.5'
                  } rounded-xl text-sm transition-all duration-150 ${
                    isActive
                      ? 'bg-blue-50 text-blue-700 border border-blue-200 font-semibold'
                      : 'text-slate-600 hover:text-slate-900 hover:bg-slate-100 border border-transparent font-medium'
                  }`
                }
              >
                {({ isActive }) => (
                  <div className="flex items-center space-x-2.5 min-w-0">
                    <Icon
                      className={`w-4 h-4 shrink-0 ${
                        isActive ? 'text-blue-600' : 'text-slate-400 group-hover:text-slate-600'
                      }`}
                    />
                    {!collapsed && <span className="truncate">{item.label}</span>}
                  </div>
                )}
              </NavLink>
            );
          })}
        </nav>
      </div>

      {/* Compact Swarm Health Summary */}
      <div className="border-t border-slate-200 pt-3">
        {collapsed ? (
          <div className="flex flex-col items-center space-y-1.5 text-[10px]">
            <span className="w-2.5 h-2.5 rounded-full bg-emerald-500" title={`Nominal: ${healthyCount}`} />
            {degradedCount > 0 && (
              <span className="w-2.5 h-2.5 rounded-full bg-amber-500" title={`Degraded: ${degradedCount}`} />
            )}
            {criticalCount > 0 && (
              <span className="w-2.5 h-2.5 rounded-full bg-red-500" title={`Critical: ${criticalCount}`} />
            )}
          </div>
        ) : (
          <div className="bg-slate-50 rounded-xl p-3 border border-slate-200 space-y-2 text-xs">
            <div className="flex items-center justify-between text-slate-600">
              <span className="flex items-center space-x-1.5">
                <ShieldCheck className="w-3.5 h-3.5 text-blue-600" />
                <span className="font-medium">Fleet Health</span>
              </span>
              <span className="text-emerald-700 font-semibold">{healthyCount}/{drones.length} OK</span>
            </div>
            <div className="flex items-center space-x-0.5 h-1.5 rounded-full overflow-hidden bg-slate-200">
              {drones.length > 0 && (
                <>
                  <div
                    className="bg-emerald-500 h-full transition-all"
                    style={{ width: `${(healthyCount / drones.length) * 100}%` }}
                  />
                  <div
                    className="bg-amber-500 h-full transition-all"
                    style={{ width: `${(degradedCount / drones.length) * 100}%` }}
                  />
                  <div
                    className="bg-red-500 h-full transition-all"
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
