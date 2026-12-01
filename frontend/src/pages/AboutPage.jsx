import React from 'react';
import { Link } from 'react-router-dom';
import {
  ShieldCheck,
  Compass,
  Radio,
  Cpu,
  Heart,
  Wrench,
  ArrowRight,
  CheckCircle2,
  AlertTriangle,
  Wifi,
  Layers
} from 'lucide-react';

const HOW_IT_WORKS_STEPS = [
  {
    step: '01',
    title: 'Spread Out & Explore Independently',
    description:
      'Instead of bunching together, each drone claims an unsearched room or floor zone and builds a shared wireless mesh.',
    icon: Compass,
    accent: 'text-blue-600 bg-blue-50 border-blue-200'
  },
  {
    step: '02',
    title: 'Monitor Health continuously',
    description:
      'Each drone checks its own camera, thermal sensor, LiDAR, battery, and radio signal every second—no human operator required.',
    icon: Cpu,
    accent: 'text-emerald-600 bg-emerald-50 border-emerald-200'
  },
  {
    step: '03',
    title: 'Switch Roles When Damaged',
    description:
      'If smoke blinds a drone’s camera, it switches to thermal heat search. If all sensors fail, it hovers as a wireless relay bridge.',
    icon: Wrench,
    accent: 'text-amber-600 bg-amber-50 border-amber-200'
  },
  {
    step: '04',
    title: 'Neighbors Pick Up the Slack',
    description:
      'When a drone leaves its post or steps down to relay, nearby healthy drones automatically bid on and finish its unfinished rooms.',
    icon: Wifi,
    accent: 'text-indigo-600 bg-indigo-50 border-indigo-200'
  }
];

const DRONE_ROLES = [
  {
    role: 'Search & Exploration',
    badge: 'Healthy Fleet',
    color: 'bg-blue-50 text-blue-700 border-blue-200',
    when: 'Default role when cameras, LiDAR, and battery are all healthy.',
    does: 'Flies between unvisited rooms on assigned floors and grows the 2D/3D map coverage.'
  },
  {
    role: 'Thermal Victim Detection',
    badge: 'Optics Backup',
    color: 'bg-rose-50 text-rose-700 border-rose-200',
    when: 'RGB camera is blocked by smoke or dust, while Thermal FLIR still works.',
    does: 'Hunts for survivor heat signatures through haze and confirms trapped victims.'
  },
  {
    role: 'LiDAR Mapping',
    badge: 'Laser Backup',
    color: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    when: 'Both optical and thermal cameras degrade, while LiDAR depth laser works.',
    does: 'Maps doorways, rubble obstacles, and corridor clearance so teammates fly safely.'
  },
  {
    role: 'Mesh Comm Relay',
    badge: 'Network Bridge',
    color: 'bg-amber-50 text-amber-700 border-amber-200',
    when: 'Imaging fails or concrete walls weaken cross-floor wireless signals.',
    does: 'Moves into the central stairwell duct to keep upper and lower floors connected.'
  }
];

const FAILURE_OUTCOMES = [
  {
    fault: 'Smoke obscures RGB camera',
    decision: 'Switches to Thermal Search',
    teamEffect: 'Keeps scanning for survivors by body heat without returning early.'
  },
  {
    fault: 'Both cameras fail indoors',
    decision: 'Switches to LiDAR Mapping',
    teamEffect: 'Maps walls and debris in low visibility; teammates receive thermal duty.'
  },
  {
    fault: 'Cross-floor Wi-Fi link weakens',
    decision: 'Moves to Stairwell Relay',
    teamEffect: 'Acts as a flying repeater between floors so mesh coverage stays near 100%.'
  },
  {
    fault: 'Critical battery or radio failure',
    decision: 'Safe Return-to-Home (RTL)',
    teamEffect: 'Hands its remaining rooms over to the closest healthy drone before landing.'
  }
];

export const AboutPage = () => {
  return (
    <div className="max-w-5xl mx-auto space-y-6 pb-8">
      {/* Header / Plain-English Summary */}
      <div className="bg-white border border-slate-200 rounded-2xl p-6 shadow-sm">
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div className="space-y-2 max-w-2xl">
            <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-blue-50 border border-blue-200 text-blue-700 text-xs font-semibold">
              <ShieldCheck className="w-3.5 h-3.5" />
              <span>About SAFE-SWARM</span>
            </div>
            <h1 className="text-2xl font-bold text-slate-900 tracking-tight">
              Self-Healing Rescue Drones Inside Damaged Buildings
            </h1>
            <p className="text-sm text-slate-600 leading-relaxed">
              Inside burning or collapsed buildings, GPS cuts out, thick smoke blinds cameras, and concrete walls block
              radio signals. SAFE-SWARM lets a team of indoor drones monitor their own hardware, switch jobs automatically
              when parts break, and hand off unfinished rooms to healthy neighbors—without losing search coverage.
            </p>
          </div>
          <Link
            to="/simulation"
            className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-xl bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold transition shrink-0 shadow-sm"
          >
            <span>Open Live 3D Simulation</span>
            <ArrowRight className="w-4 h-4" />
          </Link>
        </div>

        {/* Before vs After Comparison */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mt-6 pt-5 border-t border-slate-100">
          <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-1.5">
            <div className="flex items-center gap-2 text-xs font-semibold text-slate-700">
              <AlertTriangle className="w-4 h-4 text-amber-500" />
              <span>Ordinary Fixed-Role Drones</span>
            </div>
            <p className="text-xs text-slate-600 leading-relaxed">
              Drones follow rigid preset routes. If one camera gets covered in dust or the radio drops between floors,
              the drone either aborts or clusters near teammates—leaving parts of the building unsearched.
            </p>
          </div>
          <div className="p-4 rounded-xl bg-emerald-50/60 border border-emerald-200 space-y-1.5">
            <div className="flex items-center gap-2 text-xs font-semibold text-emerald-800">
              <CheckCircle2 className="w-4 h-4 text-emerald-600" />
              <span>SAFE-SWARM Adaptive Mesh</span>
            </div>
            <p className="text-xs text-emerald-900/80 leading-relaxed">
              Each drone avoids already-searched cells, maintains wireless mesh links across storeys, adapts its role on
              faults (Search → Thermal → LiDAR → Relay), and trades tasks with teammates in real time.
            </p>
          </div>
        </div>
      </div>

      {/* Step-by-Step How Teamwork & Coverage Work */}
      <div className="bg-white border border-slate-200 rounded-2xl p-6 shadow-sm space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-base font-bold text-slate-900">How the Swarm Works Step-by-Step</h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Even a first-time viewer can watch these four stages happen inside the Live 3D Arena.
            </p>
          </div>
          <Layers className="w-5 h-5 text-slate-400" />
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
          {HOW_IT_WORKS_STEPS.map((item) => {
            const Icon = item.icon;
            return (
              <div key={item.step} className="p-4 rounded-xl bg-slate-50/70 border border-slate-200 flex flex-col gap-2.5">
                <div className="flex items-center justify-between">
                  <span className={`w-8 h-8 rounded-lg border flex items-center justify-center ${item.accent}`}>
                    <Icon className="w-4 h-4" />
                  </span>
                  <span className="text-xs font-bold text-slate-400 font-mono">STEP {item.step}</span>
                </div>
                <h3 className="text-sm font-semibold text-slate-900">{item.title}</h3>
                <p className="text-xs text-slate-600 leading-relaxed">{item.description}</p>
              </div>
            );
          })}
        </div>
      </div>

      {/* Roles Explained Simply */}
      <div className="bg-white border border-slate-200 rounded-2xl p-6 shadow-sm space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-base font-bold text-slate-900">The 4 Drone Roles You Will See</h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Color-coded on every drone and logged in plain English whenever a switch takes place.
            </p>
          </div>
          <Radio className="w-5 h-5 text-slate-400" />
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
          {DRONE_ROLES.map((item) => (
            <div key={item.role} className="p-4 rounded-xl border border-slate-200 bg-white space-y-2">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-slate-900">{item.role}</h3>
                <span className={`px-2 py-0.5 rounded-full text-[11px] font-semibold border ${item.color}`}>
                  {item.badge}
                </span>
              </div>
              <p className="text-xs text-slate-500">
                <span className="font-semibold text-slate-700">When used:</span> {item.when}
              </p>
              <p className="text-xs text-slate-600">
                <span className="font-semibold text-slate-700">What it does:</span> {item.does}
              </p>
            </div>
          ))}
        </div>
      </div>

      {/* What Happens When Something Breaks */}
      <div className="bg-white border border-slate-200 rounded-2xl p-6 shadow-sm space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-base font-bold text-slate-900">What Happens When Hardware Breaks</h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Quick reference guide for testing failures in the Faults panel.
            </p>
          </div>
          <Heart className="w-5 h-5 text-rose-500" />
        </div>

        <div className="overflow-x-auto border border-slate-200 rounded-xl">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
              <tr>
                <th className="py-2.5 px-3.5 font-semibold">Problem / Failure</th>
                <th className="py-2.5 px-3.5 font-semibold">Immediate Role Switch</th>
                <th className="py-2.5 px-3.5 font-semibold">How Coverage Stays High</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-slate-700">
              {FAILURE_OUTCOMES.map((row) => (
                <tr key={row.fault} className="hover:bg-slate-50/70">
                  <td className="py-2.5 px-3.5 font-medium text-slate-900">{row.fault}</td>
                  <td className="py-2.5 px-3.5">
                    <span className="inline-block px-2 py-0.5 rounded-md bg-blue-50 text-blue-700 font-medium border border-blue-200">
                      {row.decision}
                    </span>
                  </td>
                  <td className="py-2.5 px-3.5 text-slate-600">{row.teamEffect}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
