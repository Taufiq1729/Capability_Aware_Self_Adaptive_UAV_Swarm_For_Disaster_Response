import React, { createContext, useContext, useState, useEffect, useCallback, useRef } from 'react';
import { socket } from '../services/socket';
import * as api from '../services/api';

const SwarmContext = createContext(null);

const DEFAULT_PATROL_ROUTES = {
  'UAV-Alpha': [
    { x: 115, y: 115, z: 8, floor: 1 },
    { x: 265, y: 115, z: 8, floor: 1 },
    { x: 265, y: 270, z: 8, floor: 1 },
    { x: 115, y: 270, z: 8, floor: 1 }
  ],
  'UAV-Beta': [
    { x: 330, y: 115, z: 8, floor: 1 },
    { x: 470, y: 115, z: 8, floor: 1 },
    { x: 470, y: 270, z: 8, floor: 1 },
    { x: 330, y: 270, z: 8, floor: 1 }
  ],
  'UAV-Gamma': [
    { x: 535, y: 115, z: 8, floor: 1 },
    { x: 685, y: 115, z: 8, floor: 1 },
    { x: 685, y: 270, z: 8, floor: 1 },
    { x: 535, y: 270, z: 8, floor: 1 }
  ],
  'UAV-Delta': [
    { x: 115, y: 325, z: 18, floor: 2 },
    { x: 265, y: 325, z: 18, floor: 2 },
    { x: 265, y: 485, z: 18, floor: 2 },
    { x: 115, y: 485, z: 18, floor: 2 }
  ],
  'UAV-Epsilon': [
    { x: 330, y: 325, z: 18, floor: 2 },
    { x: 470, y: 325, z: 18, floor: 2 },
    { x: 470, y: 485, z: 18, floor: 2 },
    { x: 330, y: 485, z: 18, floor: 2 }
  ],
  'UAV-Zeta': [
    { x: 535, y: 325, z: 18, floor: 3 },
    { x: 685, y: 325, z: 18, floor: 3 },
    { x: 685, y: 485, z: 18, floor: 3 },
    { x: 535, y: 485, z: 18, floor: 3 }
  ]
};

const DEFAULT_ROOMS = [
  { id: 'M101', name: 'Emergency Triage Bay', floor: 1, x: 90, y: 70, w: 200, h: 150, type: 'TRIAGE' },
  { id: 'M102', name: 'Main Clinic Reception & Lobby', floor: 1, x: 310, y: 70, w: 180, h: 150, type: 'RECEPTION' },
  { id: 'M103', name: 'Pharmacy & Medical Supplies', floor: 1, x: 510, y: 70, w: 190, h: 150, type: 'PHARMACY' },
  { id: 'M104', name: 'Central Stairwell & Elevator Shaft', floor: 1, x: 90, y: 240, w: 200, h: 150, type: 'SHAFT' },
  { id: 'M201', name: 'Inpatient Ward A', floor: 2, x: 310, y: 240, w: 190, h: 150, type: 'WARD' },
  { id: 'M202', name: 'ICU Trauma Bay', floor: 2, x: 520, y: 240, w: 180, h: 150, type: 'ICU' },
  { id: 'M203', name: 'Doctors Consultation', floor: 2, x: 90, y: 410, w: 200, h: 150, type: 'CONSULTATION' },
  { id: 'M301', name: 'Pathology & Diagnostics Lab', floor: 3, x: 310, y: 410, w: 190, h: 150, type: 'LABORATORY' },
  { id: 'M302', name: 'Observation Roof Deck', floor: 3, x: 520, y: 410, w: 180, h: 150, type: 'ROOF_DECK' }
];

const ALL_DRONE_NAMES = [
  'UAV-Alpha', 'UAV-Beta', 'UAV-Gamma', 'UAV-Delta',
  'UAV-Epsilon', 'UAV-Zeta', 'UAV-Eta', 'UAV-Theta',
  'UAV-Iota', 'UAV-Kappa', 'UAV-Lambda', 'UAV-Mu'
];

const ALL_DRONE_COLORS = [
  '#EF4444', '#10B981', '#3B82F6', '#00F0FF',
  '#F59E0B', '#8B5CF6', '#EC4899', '#14B8A6',
  '#F97316', '#A855F7', '#84CC16', '#0284C7'
];

const SPAWN_POSITIONS = [
  { x: 110, y: 525 }, { x: 220, y: 525 }, { x: 330, y: 525 },
  { x: 450, y: 525 }, { x: 560, y: 525 }, { x: 670, y: 525 },
  { x: 150, y: 475 }, { x: 260, y: 475 }, { x: 380, y: 475 },
  { x: 490, y: 475 }, { x: 600, y: 475 }, { x: 700, y: 475 }
];

function createDefaultSimulationState(count = 6, complexity = 'MEDIUM') {
  const safeCount = Math.max(3, Math.min(12, count));
  const numFloors = complexity === 'HIGH' ? 5 : complexity === 'LOW' ? 2 : 3;

  const initialDrones = Array.from({ length: safeCount }, (_, i) => {
    const id = ALL_DRONE_NAMES[i % ALL_DRONE_NAMES.length];
    const spawn = SPAWN_POSITIONS[i % SPAWN_POSITIONS.length];
    const floor = (i % numFloors) + 1;
    return {
      drone_id: id,
      home_x: spawn.x,
      home_y: spawn.y,
      home_z: floor * 8,
      x: spawn.x,
      y: spawn.y,
      z: floor * 8,
      floor,
      current_role: 'Search and exploration',
      initial_role: 'Search and exploration',
      operational_status: 'HEALTHY',
      battery: 99 - (i % 4),
      battery_drain_rate: 0.35,
      role_adapted: false,
      diagnostic_confidence: 0.98,
      assigned_color: ALL_DRONE_COLORS[i % ALL_DRONE_COLORS.length],
      speed: 16.0,
      wpt_idx: 0,
      capabilities: {
        c_RGB: 1.0,
        c_Thermal: 1.0,
        c_LiDAR: 1.0,
        c_Communication: 1.0,
        c_Mobility: 1.0,
        c_Localization: 0.98,
        c_Energy: 0.99,
        c_Compute: 0.96
      },
      trajectory: [{ x: Math.max(60, spawn.x - 35), y: Math.max(60, spawn.y - 25) }, { x: spawn.x, y: spawn.y }]
    };
  });

  const initialVictims = [
    {
      id: 'victim_1',
      name: 'Trapped Resident in Living Room',
      x: 170,
      y: 130,
      z: 8,
      floor: 1,
      vital_temp_c: 37.6,
      pulse_bpm: 98,
      urgency: 0.94,
      triage_tag: 'RED',
      triage_desc: 'IMMEDIATE: Elevated pulse & critical urgency',
      payload_status: 'PENDING',
      detected: false
    },
    {
      id: 'victim_2',
      name: 'Resident behind Kitchen Cabinets',
      x: 380,
      y: 130,
      z: 8,
      floor: 1,
      vital_temp_c: 37.0,
      pulse_bpm: 82,
      urgency: 0.84,
      triage_tag: 'YELLOW',
      triage_desc: 'DELAYED: Trapped behind collapsed cabinetry',
      payload_status: 'PENDING',
      detected: false
    },
    {
      id: 'victim_3',
      name: 'Resident in Garage Rubble',
      x: 590,
      y: 130,
      z: 8,
      floor: 1,
      vital_temp_c: 36.8,
      pulse_bpm: 76,
      urgency: 0.72,
      triage_tag: 'GREEN',
      triage_desc: 'MINOR: Ambulatory with superficial cuts',
      payload_status: 'PENDING',
      detected: false
    },
    {
      id: 'victim_4',
      name: 'Resident in 2F Master Bed Rubble',
      x: 400,
      y: 310,
      z: 18,
      floor: 2,
      vital_temp_c: 38.1,
      pulse_bpm: 104,
      urgency: 0.96,
      triage_tag: 'RED',
      triage_desc: 'IMMEDIATE: Severe trauma & acute distress',
      payload_status: 'PENDING',
      detected: false
    }
  ];

  return {
    sim_time: 0,
    step: 0,
    coverage_percent: 0,
    victims_detected: 0,
    total_victims: initialVictims.length,
    drones: initialDrones,
    environment: {
      complexity,
      num_floors: numFloors,
      rooms: DEFAULT_ROOMS,
      global_dust_level: 0.20,
      victims: initialVictims
    },
    topology: {
      nodes: initialDrones.map(d => ({ id: d.drone_id, x: d.x, y: d.y, floor: d.floor })),
      edges: [
        { source: 'UAV-Alpha', target: 'UAV-Beta', distance: 110, loss_prob: 0.04, is_stairwell_bridge: false },
        { source: 'UAV-Beta', target: 'UAV-Gamma', distance: 120, loss_prob: 0.05, is_stairwell_bridge: false },
        { source: 'UAV-Beta', target: 'UAV-Zeta', distance: 95, loss_prob: 0.06, is_stairwell_bridge: true },
        { source: 'UAV-Delta', target: 'UAV-Zeta', distance: 80, loss_prob: 0.03, is_stairwell_bridge: true },
        { source: 'UAV-Delta', target: 'UAV-Epsilon', distance: 115, loss_prob: 0.05, is_stairwell_bridge: false }
      ]
    },
    recent_events: []
  };
}

function stepLocalSimulation(prevState, complexity = 'MEDIUM', swarmIntent = 'DISPERSED_SEARCH') {
  if (!prevState || !prevState.drones) {
    return createDefaultSimulationState(6, complexity);
  }

  const dt = 0.5;
  const nextStep = (prevState.step || 0) + 1;
  let nextWearStep = prevState.next_wear_step ?? (10 + Math.floor(Math.random() * 14));
  let wearTargetId = null;
  if (nextStep >= nextWearStep) {
    const eligible = (prevState.drones || []).filter(
      (dr) => (dr.current_role === 'Search and exploration' || dr.current_role === 'Victim detection') && !dr.role_adapted
    );
    if (eligible.length > 0) {
      wearTargetId = eligible[Math.floor(Math.random() * eligible.length)].drone_id;
    }
    nextWearStep = nextStep + 14 + Math.floor(Math.random() * 18);
  }
  const victimsList = prevState.environment?.victims || [];
  const allVictimsIdentified = victimsList.length > 0 && victimsList.every((v) => v.detected);
  const criticalVictim = victimsList.find((v) => v.triage_tag === 'RED' || v.triage_tag === 'YELLOW');

  const rawDrones = prevState.drones.map((d, idx) => {
    const spawn = SPAWN_POSITIONS[idx % SPAWN_POSITIONS.length];
    const route = DEFAULT_PATROL_ROUTES[d.drone_id] || [
      { x: 160 + (idx % 3) * 180, y: 130, floor: d.floor || 1 },
      { x: 240 + (idx % 3) * 180, y: 260, floor: d.floor || 1 },
      { x: 200 + (idx % 3) * 180, y: 400, floor: d.floor || 1 },
      { x: 140 + (idx % 3) * 160, y: 290, floor: d.floor || 1 }
    ];

    let wptIdx = d.wpt_idx || 0;
    let target = route[wptIdx % route.length];
    let effectiveRole = d.current_role;
    let nextFloor = d.floor || 1;
    let nextZ = d.z || nextFloor * 8;

    // Only allow Return to Home / Land if drone cannot perform any task (RTL role) OR all victims found & coverage >= 90%
    if (
      effectiveRole === 'Return to Home / Land' ||
      swarmIntent === 'EMERGENCY_RTB' ||
      (allVictimsIdentified && (prevState.coverage_percent || 0) >= 90)
    ) {
      target = { x: d.home_x ?? spawn.x, y: d.home_y ?? spawn.y };
      effectiveRole = 'Return to Home / Land';
    } else if (swarmIntent === 'MESH_HEAL' && (idx === 0 || effectiveRole === 'Communication relay')) {
      target = { x: 390, y: 310 };
      effectiveRole = 'Communication relay';
    } else if (swarmIntent === 'VICTIM_CONVERGE' && criticalVictim && effectiveRole !== 'Communication relay') {
      const offsetAngle = (idx / Math.max(1, prevState.drones.length)) * Math.PI * 2;
      target = {
        x: criticalVictim.x + Math.cos(offsetAngle) * 65,
        y: criticalVictim.y + Math.sin(offsetAngle) * 65
      };
      nextFloor = criticalVictim.floor || nextFloor;
      nextZ = nextFloor * 8;
    } else if (swarmIntent === 'DISPERSED_SEARCH' && prevState.pheromone_grid) {
      // Pick least-explored cell inside or nearest this drone's zone that stays far away from teammates
      const pGrid = prevState.pheromone_grid;
      const gRows = pGrid.length || 12;
      const gCols = pGrid[0]?.length || 16;
      const curDist = Math.hypot(target.x - d.x, target.y - d.y);
      if (curDist <= 22.0) {
        let bestScore = -1e9;
        let bestFrontier = target;
        const secCol = idx % 3;
        const secRow = Math.floor(idx / 3) % 2;
        const x0 = 95 + secCol * 205;
        const x1 = x0 + 195;
        const y0 = 95 + secRow * 205;
        const y1 = y0 + 195;
        for (let r = 1; r < gRows - 1; r++) {
          const cy = (r + 0.5) * (600 / gRows);
          if (cy < 95 || cy > 505) continue;
          for (let c = 1; c < gCols - 1; c++) {
            const cx = (c + 0.5) * (800 / gCols);
            if (cx < 95 || cx > 705) continue;
            const unexplored = 1.0 - (pGrid[r]?.[c]?.explored || 0);
            let minPeer = 999;
            prevState.drones.forEach((other, j) => {
              if (j !== idx) {
                minPeer = Math.min(minPeer, Math.hypot(cx - other.x, cy - other.y));
              }
            });
            const inZone = cx >= x0 && cx <= x1 && cy >= y0 && cy <= y1 ? 80 : 0;
            const sc = unexplored * 200 + inZone + Math.min(160, minPeer) * 0.7 - Math.hypot(cx - d.x, cy - d.y) * 0.25;
            if (sc > bestScore) {
              bestScore = sc;
              bestFrontier = { x: cx, y: cy, floor: d.floor || 1 };
            }
          }
        }
        target = bestFrontier;
      }
    }

    const dx = target.x - d.x;
    const dy = target.y - d.y;
    const dist = Math.hypot(dx, dy);

    const isRelay = effectiveRole === 'Communication relay';
    const moveSpeed = swarmIntent === 'EMERGENCY_RTB' ? 38.0 : isRelay ? 10.0 : Math.max(32.0, d.speed || 32.0);

    let nextX = d.x;
    let nextY = d.y;

    if (dist > 16.0) {
      nextX += (dx / dist) * moveSpeed * dt;
      nextY += (dy / dist) * moveSpeed * dt;
    } else if (swarmIntent === 'DISPERSED_SEARCH') {
      wptIdx = (wptIdx + 1) % route.length;
    }

    // 3D Geofence Perimeter Clamping (Auterion / Swarm Defense)
    nextX = Math.max(40, Math.min(760, nextX));
    nextY = Math.max(40, Math.min(560, nextY));

    // Gentle battery drain (~0.12%/step in search, ~0.035%/step in eco-relay)
    const drain = (d.battery_drain_rate || (isRelay ? 0.10 : 0.35)) * 0.35 * dt;
    const nextBattery = Math.max(8, (d.battery ?? 100) - drain);

    // Append to trajectory breadcrumbs
    const traj = [...(d.trajectory || [])];
    if (traj.length === 0 || Math.hypot(nextX - traj[traj.length - 1].x, nextY - traj[traj.length - 1].y) > 8.0) {
      traj.push({ x: Math.round(nextX), y: Math.round(nextY), z: d.z });
      if (traj.length > 50) traj.shift();
    }

    return {
      ...d,
      x: nextX,
      y: nextY,
      z: nextZ,
      floor: nextFloor,
      wpt_idx: wptIdx,
      current_role: effectiveRole,
      battery: Number(nextBattery.toFixed(2)),
      trajectory: traj
    };
  });

  // Inter-Agent Spatial Dispersion (keeps every UAV safely distanced across the map)
  const drones = rawDrones.map((d, i) => {
    let sepX = 0;
    let sepY = 0;
    rawDrones.forEach((other, j) => {
      if (i === j) return;
      const dx = d.x - other.x;
      const dy = d.y - other.y;
      const dist = Math.hypot(dx, dy);
      if (dist > 0.1 && dist < 85) {
        const push = ((85 - dist) / 85) * 14.0;
        sepX += (dx / dist) * push;
        sepY += (dy / dist) * push;
      }
    });

    // Continuous Deep Health Assessment & Autonomous Confidence-Aware Role Switching
    const nextStep = (prevState.step || 0) + 1;
    const droneBattery = d.battery ?? 100;
    let caps = {
      c_RGB: 1.0,
      c_Thermal: 1.0,
      c_LiDAR: 1.0,
      c_Communication: 1.0,
      c_Mobility: 1.0,
      c_Localization: 0.98,
      c_Energy: Math.max(0.05, droneBattery / 100),
      c_Compute: 0.96,
      ...(d.capabilities || {})
    };
    caps.c_Energy = Number(Math.max(0.05, droneBattery / 100).toFixed(3));

    // Random stochastic disaster wear (random eligible drone at random intervals)
    let wearNote = null;
    if (d.drone_id === wearTargetId) {
      const wearMode = Math.floor(Math.random() * 4);
      if (wearMode === 0) {
        caps = { ...caps, c_RGB: 0.18, c_Thermal: 0.94 };
        wearNote = 'Dust/debris fouled RGB optics; Thermal FLIR healthy';
      } else if (wearMode === 1) {
        caps = { ...caps, c_RGB: 0.22, c_Thermal: 0.25, c_LiDAR: 0.91 };
        wearNote = 'RGB & Thermal obscured by heat; LiDAR nominal';
      } else if (wearMode === 2) {
        caps = { ...caps, c_RGB: 0.15, c_Thermal: 0.20, c_LiDAR: 0.25, c_Communication: 0.95 };
        wearNote = 'Imaging/LiDAR degraded; RF link strong';
      } else {
        caps = { ...caps, c_Communication: 0.20 };
        wearNote = 'RF transceiver link lost';
      }
    }

    // Reis & Reis (2025) B-Spline Signal Reconstruction & Conlon et al. (2024) MQA / Confidence
    const minCap = Math.min(caps.c_RGB, caps.c_Thermal, caps.c_LiDAR, caps.c_Communication, caps.c_Mobility);
    const isDegraded = minCap < 0.55 || droneBattery < 22 || d.comm_isolated;
    const rawSignal = isDegraded
      ? 0.52 + Math.sin(nextStep * 0.8 + i) * 0.34 + (Math.random() - 0.5) * 0.22
      : 0.93 + (Math.random() - 0.5) * 0.05;
    const prevHist = d.bspline_history || [];
    const nextRawHist = [...prevHist.map((p) => p.raw), rawSignal].slice(-12);
    let bsplineVal = rawSignal;
    if (nextRawHist.length >= 5) {
      const k = nextRawHist.slice(-5);
      bsplineVal = (k[0] + 4 * k[1] + 6 * k[2] + 4 * k[3] + k[4]) / 16;
    }
    const bsplineHistory = [
      ...prevHist,
      { raw: Number(rawSignal.toFixed(3)), smooth: Number(bsplineVal.toFixed(3)) }
    ].slice(-14);
    const bsplineResidual = Math.abs(rawSignal - bsplineVal);
    const mqaSurprise = Math.min(1.0, Number((bsplineResidual * 2.2 + (isDegraded ? 0.32 : 0.04)).toFixed(3)));
    const diagConf = Number(Math.max(0.52, Math.min(0.99, (d.diagnostic_confidence ?? 0.98) - (isDegraded ? 0.01 : 0))).toFixed(2));

    // Stage 5: Autonomous Safety-Constrained & Confidence-Aware Role Adaptation
    let nextRole = d.current_role || 'Search and exploration';
    let adaptationReason = d.adaptation_reason || 'Nominal search operation';
    let opStatus = 'HEALTHY';

    if (droneBattery < 18 || caps.c_Mobility < 0.22 || diagConf < 0.60 || caps.c_Communication < 0.55 || d.comm_isolated) {
      nextRole = 'Return to Home / Land';
      opStatus = 'CRITICAL';
      adaptationReason =
        caps.c_Communication < 0.55 || d.comm_isolated
          ? `Radio link lost (${Math.round(diagConf * 100)}% confidence) — stepping down from mesh and returning safely to base; nearby healthy drones bridge coverage.`
          : `Battery critically low (${droneBattery.toFixed(1)}%) — returning to base safely while healthy drones take over this sector.`;
    } else if (nextRole === 'Search and exploration' && caps.c_RGB < 0.50) {
      opStatus = 'DEGRADED';
      if (caps.c_Thermal >= 0.55 && caps.c_Mobility >= 0.35) {
        nextRole = 'Victim detection';
        adaptationReason = `RGB camera obscured (${wearNote || 'dust/smoke'}) — switched to Thermal Victim Detection so heat scans continue uninterrupted.`;
      } else if (caps.c_LiDAR >= 0.50 && caps.c_Localization >= 0.50) {
        nextRole = 'Mapping and reconnaissance';
        adaptationReason = `Cameras failed (${wearNote || 'optic wear'}) — switched to LiDAR Mapping to map rooms by laser and guide teammates.`;
      } else if (caps.c_Communication >= 0.55) {
        nextRole = 'Communication relay';
        adaptationReason = `Search sensors offline (${wearNote || 'sensor wear'}) — hovering as a Mesh Comm Relay so teammates stay connected across floors.`;
      }
    } else if (isDegraded || d.operational_status === 'DEGRADED' || d.operational_status === 'CRITICAL') {
      opStatus = d.operational_status === 'CRITICAL' ? 'CRITICAL' : 'DEGRADED';
    }

    const roleAdapted = nextRole !== (d.initial_role || 'Search and exploration');
    const nextDrain =
      nextRole === 'Communication relay' ? 0.10 : nextRole === 'Return to Home / Land' ? 0.05 : nextRole === 'Mapping and reconnaissance' ? 0.24 : 0.35;

    const autonomyLevel =
      nextRole === 'Return to Home / Land' || opStatus === 'CRITICAL'
        ? 'LOA-1: EMERGENCY RTL'
        : d.comm_isolated
          ? 'LOA-2: SAFE LOCAL FALLBACK'
          : roleAdapted
            ? 'LOA-3: ROLE-ADAPTED'
            : 'LOA-4: FULL AUTONOMY';

    return {
      ...d,
      x: Math.max(40, Math.min(760, d.x + sepX)),
      y: Math.max(40, Math.min(560, d.y + sepY)),
      current_role: nextRole,
      operational_status: opStatus,
      role_adapted: roleAdapted,
      battery_drain_rate: nextDrain,
      diagnostic_confidence: diagConf,
      capabilities: caps,
      adaptation_reason: adaptationReason,
      bspline_history: bsplineHistory,
      bspline_residual: Number(bsplineResidual.toFixed(4)),
      mqa_surprise: mqaSurprise,
      autonomy_level: autonomyLevel
    };
  });

  // Shalash (2026) Virtual Pheromone Gradient Grid (16x12 cells over 800x600)
  const cols = 16;
  const rows = 12;
  const prevGrid =
    prevState.pheromone_grid && prevState.pheromone_grid.length === rows
      ? prevState.pheromone_grid
      : Array.from({ length: rows }, () =>
        Array.from({ length: cols }, () => ({ explored: 0, victim_cue: 0 }))
      );

  const pheromoneGrid = prevGrid.map((row, r) =>
    row.map((cell, c) => {
      let explored = cell.explored * 0.985;
      let victim_cue = cell.victim_cue * 0.96;
      const cx = (c + 0.5) * (800 / cols);
      const cy = (r + 0.5) * (600 / rows);

      drones.forEach((d) => {
        if (Math.hypot(d.x - cx, d.y - cy) < 55) {
          explored = Math.min(1.0, explored + 0.35);
        }
      });

      victimsList.forEach((v) => {
        const dV = Math.hypot(v.x - cx, v.y - cy);
        if (dV < 95) {
          victim_cue = Math.max(victim_cue, (1 - dV / 95) * (v.triage_tag === 'RED' ? 1.0 : 0.7));
        }
      });

      return {
        explored: Number(explored.toFixed(3)),
        victim_cue: Number(victim_cue.toFixed(3))
      };
    })
  );

  // Victim discovery and payload deployment (requires active sweep to victim room)
  const currentStep = (prevState.step || 0) + 1;
  const victims = (prevState.environment?.victims || []).map((v) => {
    if (v.detected || currentStep < 3) return v;

    // Check tight sensor FOV distance to any capable drone on the same floor
    const discoveringDrone = drones.find(
      (d) =>
        (d.floor || 1) === (v.floor || 1) &&
        d.current_role !== 'Return to Home / Land' &&
        Math.hypot(d.x - v.x, d.y - v.y) < 42.0
    );
    if (discoveringDrone) {
      const isCritical = v.triage_tag === 'RED' || v.triage_tag === 'YELLOW';
      return {
        ...v,
        detected: true,
        detected_by: discoveringDrone.drone_id,
        payload_status: isCritical ? 'DELIVERED' : v.payload_status,
        payload_delivered_by: isCritical ? discoveringDrone.drone_id : v.payload_delivered_by
      };
    }
    return v;
  });

  const detectedCount = victims.filter((v) => v.detected).length;
  const simTime = (prevState.sim_time || 0) + dt;
  const exploredCount = pheromoneGrid.reduce(
    (acc, row) => acc + row.filter((cell) => cell.explored > 0.12).length,
    0
  );
  const coverage = Math.min(99, Math.max(prevState.coverage_percent || 0, Math.round((exploredCount / (cols * rows)) * 100)));

  const newRoleEvents = drones
    .filter((d, idx) => d.current_role !== prevState.drones[idx]?.current_role)
    .map((d) => ({
      eventType: 'ROLE_CHANGED',
      droneId: d.drone_id,
      previousRole: prevState.drones.find((p) => p.drone_id === d.drone_id)?.current_role,
      newRole: d.current_role,
      reason: d.adaptation_reason,
      timestamp: Math.round(simTime * 10) / 10
    }));

  const detailedStates = {};
  drones.forEach((d) => {
    detailedStates[d.drone_id] = d;
  });

  return {
    ...prevState,
    sim_time: Math.round(simTime * 10) / 10,
    step: (prevState.step || 0) + 1,
    next_wear_step: nextWearStep,
    coverage_percent: Math.round(coverage),
    victims_detected: detectedCount,
    total_victims: victims.length,
    drones,
    detailed_drone_states: detailedStates,
    pheromone_grid: pheromoneGrid,
    step_events: newRoleEvents,
    recent_events: [...newRoleEvents, ...(prevState.recent_events || [])].slice(0, 30),
    environment: {
      ...prevState.environment,
      victims
    },
    topology: {
      ...prevState.topology,
      nodes: drones.map((d) => ({ id: d.drone_id, x: d.x, y: d.y, floor: d.floor }))
    }
  };
}

export const SwarmProvider = ({ children }) => {
  const [simState, setSimState] = useState(() => createDefaultSimulationState(6, 'MEDIUM'));
  const [isRunning, setIsRunning] = useState(false);
  const [simSpeed, setSimSpeed] = useState(1.0);
  const [selectedDroneId, setSelectedDroneId] = useState('UAV-Alpha');
  const [droneCount, setDroneCount] = useState(6);
  const [buildingComplexity, setBuildingComplexity] = useState('MEDIUM');
  const [loading, setLoading] = useState(true);
  const [connectionStatus, setConnectionStatus] = useState('connecting');
  const [eventLog, setEventLog] = useState([]);

  // Swarm AI Features: Intent Mode & 3D Mission Replay History
  const [swarmIntent, setSwarmIntent] = useState('DISPERSED_SEARCH');
  const [missionHistory, setMissionHistory] = useState([]);
  const [replayIndex, setReplayIndex] = useState(null); // null = live mode; number = replaying snapshot index
  const lastTelemetryAtRef = useRef(0);
  const userStartedRef = useRef(false);
  const ignoreStopUntilRef = useRef(0);

  // Fetch initial state from backend
  const fetchInitialState = useCallback(async () => {
    try {
      const res = await api.getSimulationStatus();
      if (res.data && !userStartedRef.current) {
        setIsRunning(Boolean(res.data.isRunning));
        setSimSpeed(res.data.speed || 1.0);
        if (res.data.state) {
          setSimState(res.data.state);
        }
      }
      setLoading(false);
    } catch (err) {
      console.warn('Initial state fetch error (using autonomous fallback):', err.message);
      setSimState((prev) => prev || createDefaultSimulationState(droneCount, buildingComplexity));
      setLoading(false);
    }
  }, [droneCount, buildingComplexity]);

  // Socket listener setup — start a fresh simulation once on mount
  useEffect(() => {
    const initFreshSimulation = async () => {
      const freshSeed = Math.floor(Math.random() * 10000);
      if (!userStartedRef.current) {
        setIsRunning(false);
        setSimState(createDefaultSimulationState(6, 'MEDIUM'));
      }
      try {
        await api.pauseSimulation();
        if (userStartedRef.current) return;
        await api.resetSimulation(6, freshSeed, 'MEDIUM');
        if (userStartedRef.current) return;
        await fetchInitialState();
      } catch (err) {
        setConnectionStatus('disconnected');
        setLoading(false);
      }
    };
    initFreshSimulation();

    socket.on('connect', () => {
      setConnectionStatus('connected');
    });

    socket.on('connect_error', () => {
      setConnectionStatus('disconnected');
    });

    socket.on('disconnect', () => {
      setConnectionStatus('disconnected');
    });

    socket.on('telemetry_update', (data) => {
      if (data) {
        // Ignore stale t=0 reset packets if user already started the simulation
        if (userStartedRef.current && (data.sim_time ?? 0) === 0 && (data.step ?? 0) === 0) {
          return;
        }
        lastTelemetryAtRef.current = Date.now();
        setSimState(data);
        setMissionHistory((hist) => [...hist, data].slice(-120));
        if (data.recent_events && data.recent_events.length > 0) {
          setEventLog((prev) => {
            const newEvents = data.recent_events.filter(
              (e) => !prev.some((p) => p.timestamp === e.timestamp && p.eventType === e.eventType)
            );
            return [...newEvents, ...prev].slice(0, 50);
          });
        }
      }
    });

    socket.on('simulation_status', (data) => {
      if (data) {
        if (!data.isRunning && Date.now() < ignoreStopUntilRef.current) {
          return;
        }
        setIsRunning(Boolean(data.isRunning));
        if (data.speed) setSimSpeed(data.speed);
      }
    });

    return () => {
      socket.off('connect');
      socket.off('connect_error');
      socket.off('disconnect');
      socket.off('telemetry_update');
      socket.off('simulation_status');
    };
  }, []);

  // Autonomous simulation loop ONLY when backend socket stream is offline (>6s silent):
  // Never interleave local steps over live backend Socket.IO packets (prevents state blinking).
  useEffect(() => {
    if (!isRunning) return;

    const intervalMs = Math.max(150, Math.floor(750 / simSpeed));
    const timer = setInterval(() => {
      if (replayIndex !== null) return;
      if (connectionStatus === 'connected') return;
      if (Date.now() - lastTelemetryAtRef.current < 6000) return;
      setSimState((prev) => {
        const next = stepLocalSimulation(prev, buildingComplexity, swarmIntent);
        setMissionHistory((hist) => [...hist, next].slice(-120));
        return next;
      });
    }, intervalMs);

    return () => clearInterval(timer);
  }, [isRunning, simSpeed, connectionStatus, buildingComplexity, swarmIntent, replayIndex]);

  const scrubToFrame = (idx) => {
    setIsRunning(false);
    setReplayIndex(idx);
  };

  const exitReplay = () => {
    setReplayIndex(null);
  };

  const handleStart = async () => {
    userStartedRef.current = true;
    ignoreStopUntilRef.current = Date.now() + 3000;
    lastTelemetryAtRef.current = Date.now();
    setIsRunning(true);
    try {
      await api.startSimulation();
    } catch (err) {
      setConnectionStatus('disconnected');
      console.warn('Backend startSimulation failed, running autonomous local mode:', err.message);
    }
  };

  const handlePause = async () => {
    userStartedRef.current = false;
    ignoreStopUntilRef.current = 0;
    setIsRunning(false);
    try {
      await api.pauseSimulation();
    } catch (err) {
      console.warn('Backend pauseSimulation failed:', err.message);
    }
  };

  const handleStep = async () => {
    try {
      const res = await api.stepSimulation();
      setSimState(res.data);
    } catch (err) {
      setSimState((prev) => stepLocalSimulation(prev, buildingComplexity));
    }
  };

  const handleReset = async (numDrones = droneCount, seed = null, complexity = buildingComplexity) => {
    const freshSeed = seed && seed !== 42 ? seed : Math.floor(Math.random() * 10000);
    userStartedRef.current = false;
    ignoreStopUntilRef.current = 0;
    setIsRunning(false);
    setSimSpeed(1.0);
    setDroneCount(numDrones);
    setBuildingComplexity(complexity);
    setReplayIndex(null);
    setMissionHistory([]);
    setSwarmIntent('DISPERSED_SEARCH');
    setSimState(createDefaultSimulationState(numDrones, complexity));
    try {
      await api.pauseSimulation();
      await api.resetSimulation(numDrones, freshSeed, complexity);
      await fetchInitialState();
    } catch (err) {
      // Local state already reset to t=0 above
    }
  };

  const handleSpeedChange = async (speed) => {
    setSimSpeed(speed);
    try {
      await api.setSimulationSpeed(speed);
    } catch (err) {
      console.warn('Backend speed change failed:', err.message);
    }
  };

  const handleInjectFault = async (payload) => {
    try {
      const res = await api.injectFault(payload);
      return res.data;
    } catch (err) {
      // Local fault injection
      setSimState((prev) => {
        if (!prev || !prev.drones) return prev;
        const isCommFault =
          payload.component === 'comm_radio' ||
          payload.component === 'communication' ||
          payload.faultType === 'packet_corruption';
        const isCriticalBattery = payload.component === 'battery' && (payload.severity ?? 0.8) >= 0.8;
        const newRole = isCommFault || isCriticalBattery ? 'Return to Home / Land' : 'Communication relay';
        const reasonText = isCommFault
          ? `Communication fault on ${payload.component}: Relay barred. Returning directly to takeoff location (RTL).`
          : `Hardware fault on ${payload.component}: adapted to ${newRole}`;

        const drones = prev.drones.map((d) => {
          if (d.drone_id === payload.droneId) {
            return {
              ...d,
              operational_status: isCommFault ? 'CRITICAL' : 'DEGRADED',
              current_role: newRole,
              role_adapted: true,
              comm_isolated: isCommFault ? true : d.comm_isolated,
              battery_drain_rate: isCommFault ? 0.25 : 0.10,
              speed: isCommFault ? 16.0 : 8.0,
              autonomy_level: isCommFault ? 'LOA-1: EMERGENCY RTL' : 'LOA-3: ROLE-ADAPTED',
              adaptation_reason: reasonText,
              capabilities: {
                ...(d.capabilities || {}),
                ...(isCommFault ? { c_Communication: 0.05 } : {})
              }
            };
          }
          return d;
        });
        return {
          ...prev,
          drones,
          recent_events: [
            {
              eventType: 'ROLE_CHANGED',
              droneId: payload.droneId,
              newRole,
              reason: reasonText,
              timestamp: prev.sim_time
            },
            ...(prev.recent_events || [])
          ]
        };
      });
      return { success: true };
    }
  };

  const handleClearFault = async (droneId, component) => {
    try {
      const res = await api.clearFault({ droneId, component });
      return res.data;
    } catch (err) {
      setSimState((prev) => {
        if (!prev || !prev.drones) return prev;
        const drones = prev.drones.map((d) => {
          if (d.drone_id === droneId) {
            return {
              ...d,
              operational_status: 'HEALTHY',
              current_role: d.initial_role || 'Search and exploration',
              role_adapted: false,
              battery_drain_rate: 0.35,
              speed: 16.0
            };
          }
          return d;
        });
        return { ...prev, drones };
      });
      return { success: true };
    }
  };

  const handleIsolateComm = (droneId) => {
    setSimState((prev) => {
      if (!prev || !prev.drones) return prev;
      const drones = prev.drones.map((d) => {
        if (d.drone_id === droneId) {
          const nextIsolated = !d.comm_isolated;
          return {
            ...d,
            comm_isolated: nextIsolated,
            operational_status: nextIsolated ? 'CRITICAL' : 'HEALTHY',
            current_role: nextIsolated ? 'Return to Home / Land' : (d.initial_role || 'Search and exploration'),
            role_adapted: nextIsolated,
            autonomy_level: nextIsolated ? 'LOA-1: EMERGENCY RTL' : 'LOA-4: FULL AUTONOMY',
            adaptation_reason: nextIsolated
              ? 'Communication fault: Relay barred. Returning directly to takeoff location (RTL).'
              : 'P2P RF link restored. Resuming full swarm autonomy.',
            capabilities: {
              ...(d.capabilities || {}),
              c_Communication: nextIsolated ? 0.05 : 1.0
            }
          };
        }
        return d;
      });
      return { ...prev, drones };
    });
  };

  const handleUpdateEnvironment = async (params) => {
    try {
      const res = await api.updateEnvironment(params);
      return res.data;
    } catch (err) {
      return { success: true };
    }
  };

  const activeSimState =
    replayIndex !== null && missionHistory[replayIndex] ? missionHistory[replayIndex] : simState;

  const selectedDroneState =
    activeSimState?.detailed_drone_states?.[selectedDroneId] ||
    activeSimState?.drones?.find((d) => d.drone_id === selectedDroneId) ||
    null;

  // Compute real-time Inter-Agent Separation & Floor Scan Coverage (Auterion + Skydio 3D Scan)
  const activeDrones = activeSimState?.drones || [];
  let minSeparation = 999;
  for (let i = 0; i < activeDrones.length; i++) {
    for (let j = i + 1; j < activeDrones.length; j++) {
      if ((activeDrones[i].floor || 1) === (activeDrones[j].floor || 1)) {
        const dist = Math.hypot(activeDrones[i].x - activeDrones[j].x, activeDrones[i].y - activeDrones[j].y);
        if (dist < minSeparation) minSeparation = dist;
      }
    }
  }
  const minSeparationMeters = minSeparation === 999 ? 'N/A' : `${(minSeparation * 0.15).toFixed(1)}m`;

  return (
    <SwarmContext.Provider
      value={{
        simState: activeSimState,
        isRunning,
        simSpeed,
        selectedDroneId,
        setSelectedDroneId,
        selectedDroneState,
        droneCount,
        setDroneCount,
        buildingComplexity,
        setBuildingComplexity,
        connectionStatus,
        eventLog,
        loading,
        swarmIntent,
        setSwarmIntent,
        missionHistory,
        replayIndex,
        scrubToFrame,
        exitReplay,
        minSeparationMeters,
        handleStart,
        handlePause,
        handleStep,
        handleReset,
        handleSpeedChange,
        handleInjectFault,
        handleClearFault,
        handleIsolateComm,
        handleUpdateEnvironment,
        refreshState: fetchInitialState
      }}
    >
      {children}
    </SwarmContext.Provider>
  );
};

export const useSwarm = () => {
  const context = useContext(SwarmContext);
  if (!context) {
    throw new Error('useSwarm must be used within a SwarmProvider');
  }
  return context;
};

