import React, { useRef, useEffect, useState } from 'react';

const DRONE_PALETTE = [
  '#00F0FF', // Alpha: Vibrant Electric Cyan
  '#F59E0B', // Beta: Bright Amber Gold
  '#10B981', // Gamma: Vivid Emerald Mint
  '#EC4899', // Delta: Radiant Neon Pink
  '#8B5CF6', // Epsilon: Deep Violet Purple
  '#3B82F6', // Zeta: Royal Aerospace Blue
  '#14B8A6', // Eta: Radiant Teal
  '#F97316', // Theta: Vivid Orange
  '#A855F7', // Iota: Bright Violet
  '#84CC16', // Kappa: Lime Green
  '#E11D48', // Lambda: Crimson Rose
  '#0284C7'  // Mu: Sky Blue
];

export const CanvasSimulation = ({
  simState,
  selectedDroneId,
  onSelectDrone,
  showCoverage = true,
  showCommLinks = true,
  showSmoke = true,
  showPheromones = true
}) => {
  const canvasRef = useRef(null);
  const [viewMode, setViewMode] = useState('CUTAWAY'); // 'CUTAWAY', 'BLUEPRINT', 'ELEVATION'
  const [selectedFloor, setSelectedFloor] = useState('ALL');
  const [showImageBackdrop, setShowImageBackdrop] = useState(true);
  const [showBeams, setShowBeams] = useState(true);

  // Background building image ref
  const bgImageRef = useRef(null);
  const [imageLoaded, setImageLoaded] = useState(false);

  // Smooth 60 FPS Drone Motion Interpolation & Animation State
  const droneAnimRef = useRef({});
  const animFrameRef = useRef(null);
  const timeRef = useRef(0);
  const renderPropsRef = useRef({
    simState,
    selectedDroneId,
    showCoverage,
    showCommLinks,
    showSmoke,
    showPheromones,
    selectedFloor,
    viewMode,
    showImageBackdrop,
    showBeams,
    imageLoaded
  });
  renderPropsRef.current = {
    simState,
    selectedDroneId,
    showCoverage,
    showCommLinks,
    showSmoke,
    showPheromones,
    selectedFloor,
    viewMode,
    showImageBackdrop,
    showBeams,
    imageLoaded
  };

  // Load realistic building image
  useEffect(() => {
    const img = new Image();
    img.src = '/disaster_building.jpg';
    img.onload = () => {
      bgImageRef.current = img;
      setImageLoaded(true);
    };
    img.onerror = () => {
      // Fallback try png
      const pngImg = new Image();
      pngImg.src = '/disaster_building.png';
      pngImg.onload = () => {
        bgImageRef.current = pngImg;
        setImageLoaded(true);
      };
    };
  }, []);

  // Update target coordinates into droneAnimRef when simState updates
  useEffect(() => {
    if (!simState?.drones) return;
    const current = droneAnimRef.current;
    simState.drones.forEach((d) => {
      if (!current[d.drone_id]) {
        current[d.drone_id] = {
          x: d.x,
          y: d.y,
          z: d.z || 10,
          targetX: d.x,
          targetY: d.y,
          targetZ: d.z || 10,
          angle: 0,
          rotorAngle: Math.random() * Math.PI * 2,
          speed: 1.0
        };
      } else {
        const item = current[d.drone_id];
        item.targetX = d.x;
        item.targetY = d.y;
        item.targetZ = d.z || 10;
        const dx = d.x - item.x;
        const dy = d.y - item.y;
        if (Math.hypot(dx, dy) > 1.5) {
          item.angle = Math.atan2(dy, dx);
          item.speed = Math.min(3.5, Math.hypot(dx, dy));
        }
      }
    });
  }, [simState]);

  // Main 60 FPS Continuous Render & Animation Loop (mounts once so live ticks never clear/flash canvas)
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const width = 800;
    const height = 600;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    let isRunning = true;

    const render = () => {
      if (!isRunning) return;
      timeRef.current += 0.016;
      const t = timeRef.current;
      const {
        simState,
        selectedDroneId,
        showCoverage,
        showCommLinks,
        showSmoke,
        showPheromones,
        selectedFloor,
        viewMode,
        showImageBackdrop,
        showBeams
      } = renderPropsRef.current;

      // Smoothly interpolate all drone positions (lerp)
      const anims = droneAnimRef.current;
      Object.keys(anims).forEach((id) => {
        const item = anims[id];
        item.x += (item.targetX - item.x) * 0.12;
        item.y += (item.targetY - item.y) * 0.12;
        item.z += (item.targetZ - item.z) * 0.12;
        item.rotorAngle += 0.45; // Fast continuous rotor spin
      });

      // Clear Canvas to Crisp Daylight Architectural Ground / Blueprint Background
      ctx.fillStyle = viewMode === 'BLUEPRINT' ? '#F8FAFC' : '#E2E8F0';
      ctx.fillRect(0, 0, width, height);

      const env = simState?.environment;
      const numFloors = env?.num_floors || 3;
      const rooms = env?.rooms || [];
      const drones = simState?.drones || [];

      // =========================================================================
      // 1. RENDER BUILDING BACKDROP (Based on Selected View Mode)
      // =========================================================================

      if (viewMode === 'CUTAWAY') {
        // --- MODE A: REALISTIC ARCHITECTURAL BUILDING SITE & FLOORPLAN ---
        if (showImageBackdrop && bgImageRef.current) {
          ctx.save();
          ctx.globalAlpha = 0.88;
          ctx.drawImage(bgImageRef.current, 0, 0, width, height);
          ctx.restore();

          const vignette = ctx.createRadialGradient(width / 2, height / 2, 180, width / 2, height / 2, 440);
          vignette.addColorStop(0, 'rgba(15, 23, 42, 0.15)');
          vignette.addColorStop(1, 'rgba(15, 23, 42, 0.55)');
          ctx.fillStyle = vignette;
          ctx.fillRect(0, 0, width, height);
        } else {
          drawProceduralCutawayBuilding(ctx, width, height, numFloors, rooms, selectedFloor);
        }

        // Draw realistic architectural rooms, furniture cues, stair treads & labels
        drawArchitecturalRoomOverlays(ctx, rooms, selectedFloor, !showImageBackdrop);

      } else if (viewMode === 'BLUEPRINT') {
        // --- MODE B: CAD STRUCTURAL FLOORPLAN BLUEPRINT ---
        drawCADBlueprintFloorplan(ctx, width, height, rooms, selectedFloor, env?.obstacles);

      } else {
        // --- MODE C: MULTISTOREY VERTICAL ELEVATION VIEW (L1 to L5) ---
        drawVerticalElevationView(ctx, width, height, numFloors, env, drones, anims, selectedFloor);
      }

      // =========================================================================
      // 2. RADAR SEARCH COVERAGE CONES & HEATMAP
      // =========================================================================
      if (showCoverage && viewMode !== 'ELEVATION') {
        drones.forEach((d) => {
          const anim = anims[d.drone_id] || d;
          const radGrad = ctx.createRadialGradient(anim.x, anim.y, 8, anim.x, anim.y, 75);
          radGrad.addColorStop(0, 'rgba(6, 182, 212, 0.22)');
          radGrad.addColorStop(0.5, 'rgba(16, 185, 129, 0.08)');
          radGrad.addColorStop(1, 'rgba(6, 182, 212, 0.0)');
          ctx.fillStyle = radGrad;
          ctx.beginPath();
          ctx.arc(anim.x, anim.y, 75, 0, Math.PI * 2);
          ctx.fill();
        });
      }

      // =========================================================================
      // 3. VOLUMETRIC SMOKE & CHEMICAL HAZARD PLUMES
      // =========================================================================
      if (showSmoke && env?.smoke_zones && viewMode !== 'ELEVATION') {
        env.smoke_zones.forEach((sm, smIdx) => {
          const pulse = Math.sin(t * 1.5 + smIdx) * 6;
          const r = sm.radius + pulse;
          const radGrad = ctx.createRadialGradient(sm.x, sm.y, 10, sm.x, sm.y, r);
          radGrad.addColorStop(0, 'rgba(148, 163, 184, 0.48)');
          radGrad.addColorStop(0.5, 'rgba(100, 116, 139, 0.25)');
          radGrad.addColorStop(1, 'rgba(15, 23, 42, 0.0)');
          ctx.fillStyle = radGrad;
          ctx.beginPath();
          ctx.arc(sm.x, sm.y, r, 0, Math.PI * 2);
          ctx.fill();

          ctx.fillStyle = 'rgba(239, 68, 68, 0.8)';
          ctx.beginPath();
          ctx.arc(sm.x, sm.y, 3, 0, Math.PI * 2);
          ctx.fill();

          ctx.fillStyle = '#CBD5E1';
          ctx.font = '8px JetBrains Mono, monospace';
          ctx.fillText(`DENSE SMOKE ${Math.round(sm.density * 100)}%`, sm.x - 30, sm.y - 6);
        });
      }

      // =========================================================================
      // 4. P2P WIRELESS MESH COMMUNICATION LINKS (NetworkX Dynamic Graph)
      // =========================================================================
      const topology = simState?.topology;
      if (showCommLinks && topology?.edges && viewMode !== 'ELEVATION') {
        topology.edges.forEach((edge) => {
          const p1 = anims[edge.source] || drones.find((d) => d.drone_id === edge.source);
          const p2 = anims[edge.target] || drones.find((d) => d.drone_id === edge.target);
          if (p1 && p2) {
            const d1 = drones.find((d) => d.drone_id === edge.source);
            const d2 = drones.find((d) => d.drone_id === edge.target);
            const isRelayEdge =
              d1?.current_role === 'Communication relay' || d2?.current_role === 'Communication relay';
            const loss = edge.loss_prob || 0.03;
            const isWeak = loss > 0.25 || edge.cross_floor;

            ctx.save();
            ctx.setLineDash(isWeak ? [5, 4] : [0]);
            ctx.strokeStyle = isRelayEdge
              ? 'rgba(79, 70, 229, 0.75)'
              : isWeak
              ? 'rgba(217, 119, 6, 0.75)'
              : 'rgba(16, 185, 129, 0.65)';
            ctx.lineWidth = isRelayEdge ? 2.4 : 1.8;
            ctx.beginPath();
            ctx.moveTo(p1.x, p1.y);
            ctx.lineTo(p2.x, p2.y);
            ctx.stroke();

            // Midpoint link indicator pill
            const mx = (p1.x + p2.x) / 2;
            const my = (p1.y + p2.y) / 2;
            ctx.fillStyle = isRelayEdge ? '#4F46E5' : isWeak ? '#D97706' : '#059669';
            ctx.beginPath();
            ctx.arc(mx, my, isRelayEdge ? 3.5 : 2.3, 0, Math.PI * 2);
            ctx.fill();
            ctx.restore();
          }
        });
      }

      // =========================================================================
      // 5. DRONE TRAJECTORY FLIGHT PATH TRAILS (Vibrant Assigned Colors)
      // =========================================================================
      if (viewMode !== 'ELEVATION') {
        drones.forEach((drone, idx) => {
          const droneColor = drone.assigned_color || drone.assignedColor || DRONE_PALETTE[idx % DRONE_PALETTE.length];
          const traj = drone.trajectory || [];
          if (traj.length > 1) {
            ctx.save();
            ctx.strokeStyle = droneColor;
            ctx.lineWidth = 2.2;
            ctx.beginPath();
            traj.forEach((pt, pIdx) => {
              if (pIdx === 0) ctx.moveTo(pt.x, pt.y);
              else ctx.lineTo(pt.x, pt.y);
            });
            ctx.stroke();

            // Breadcrumb waypoints
            traj.forEach((pt, pIdx) => {
              if (pIdx % 5 === 0) {
                ctx.fillStyle = droneColor;
                ctx.beginPath();
                ctx.arc(pt.x, pt.y, 2, 0, Math.PI * 2);
                ctx.fill();
              }
            });
            ctx.restore();
          }
        });
      }

      // =========================================================================
      // 5.5 EXPLORED MESH COVERAGE TILES & HEAT TRAIL
      // =========================================================================
      if (showPheromones && simState?.pheromone_grid && viewMode !== 'ELEVATION') {
        const grid = simState.pheromone_grid;
        const rows = grid.length;
        const cols = grid[0]?.length || 16;
        const cw = width / cols;
        const ch = height / rows;
        ctx.save();
        for (let r = 0; r < rows; r++) {
          for (let c = 0; c < cols; c++) {
            const cell = grid[r][c];
            if (cell.explored > 0.06) {
              ctx.fillStyle = `rgba(16, 185, 129, ${Math.min(0.24, cell.explored * 0.22)})`;
              ctx.fillRect(c * cw + 1, r * ch + 1, cw - 2, ch - 2);
              ctx.strokeStyle = `rgba(5, 150, 105, ${Math.min(0.22, cell.explored * 0.2)})`;
              ctx.lineWidth = 0.8;
              ctx.strokeRect(c * cw + 1, r * ch + 1, cw - 2, ch - 2);
            }
            if (cell.victim_cue > 0.05) {
              ctx.fillStyle = `rgba(245, 158, 11, ${Math.min(0.32, cell.victim_cue * 0.32)})`;
              ctx.beginPath();
              ctx.arc((c + 0.5) * cw, (r + 0.5) * ch, Math.min(cw, ch) * 0.4, 0, Math.PI * 2);
              ctx.fill();
            }
          }
        }
        ctx.restore();
      }

      // =========================================================================
      // 6. HUMAN CASUALTY FIGURES (Anatomical Vector Silhouettes & Thermal Halo)
      // =========================================================================
      if (env?.victims && viewMode !== 'ELEVATION') {
        env.victims.forEach((v, vIdx) => {
          if (selectedFloor !== 'ALL' && v.floor && v.floor !== Number(selectedFloor)) return;

          ctx.save();
          const vx = v.x;
          const vy = v.y;
          const isDetected = v.detected;

          // Pulsing Thermal Infrared Glow
          const heatRadius = isDetected ? 24 : 18 + Math.sin(t * 3 + vIdx) * 3;
          const heatGrad = ctx.createRadialGradient(vx, vy, 4, vx, vy, heatRadius);
          heatGrad.addColorStop(0, isDetected ? 'rgba(16, 185, 129, 0.55)' : 'rgba(239, 68, 68, 0.65)');
          heatGrad.addColorStop(0.6, isDetected ? 'rgba(52, 211, 153, 0.20)' : 'rgba(249, 115, 22, 0.25)');
          heatGrad.addColorStop(1, 'rgba(0, 0, 0, 0)');
          ctx.fillStyle = heatGrad;
          ctx.beginPath();
          ctx.arc(vx, vy, heatRadius, 0, Math.PI * 2);
          ctx.fill();

          // Draw Anatomical Human Figure Silhouette
          ctx.save();
          ctx.translate(vx, vy);
          const bodyColor = isDetected ? '#34D399' : '#EF4444';
          ctx.fillStyle = bodyColor;
          ctx.strokeStyle = '#FFFFFF';
          ctx.lineWidth = 1;

          // Human Head
          ctx.beginPath();
          ctx.arc(0, -7, 3.5, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();

          // Human Torso
          ctx.beginPath();
          ctx.moveTo(-3, -3.5);
          ctx.lineTo(3, -3.5);
          ctx.lineTo(2.5, 4.5);
          ctx.lineTo(-2.5, 4.5);
          ctx.closePath();
          ctx.fill();
          ctx.stroke();

          // Human Arms (One signaling for help, one resting)
          ctx.beginPath();
          ctx.moveTo(-3, -2);
          ctx.lineTo(-6, -6);
          ctx.moveTo(3, -2);
          ctx.lineTo(5.5, 3);
          ctx.stroke();

          // Human Legs
          ctx.beginPath();
          ctx.moveTo(-1.5, 4.5);
          ctx.lineTo(-3, 10);
          ctx.moveTo(1.5, 4.5);
          ctx.lineTo(3, 10);
          ctx.stroke();
          ctx.restore();

          // Medical Triage HUD Badge
          ctx.font = 'bold 8.5px JetBrains Mono, monospace';
          const triageTag = isDetected
            ? `✓ SURVIVOR #${vIdx + 1} [LOCATED • FL ${v.floor}]`
            : `SOS [TRAPPED • FL ${v.floor}]`;
          const tagWidth = ctx.measureText(triageTag).width;

          ctx.fillStyle = 'rgba(15, 23, 42, 0.90)';
          ctx.strokeStyle = isDetected ? '#10B981' : '#EF4444';
          ctx.lineWidth = 1;
          ctx.fillRect(vx + 10, vy - 10, tagWidth + 8, 16);
          ctx.strokeRect(vx + 10, vy - 10, tagWidth + 8, 16);

          ctx.fillStyle = isDetected ? '#34D399' : '#F87171';
          ctx.fillText(triageTag, vx + 14, vy + 2);

          // Vital Signs Subtitle
          ctx.font = '7.5px JetBrains Mono, monospace';
          ctx.fillStyle = '#94A3B8';
          ctx.fillText(
            `Temp: ${v.vital_temp_c || 37.0}°C • HR: ${v.pulse_bpm || 80} BPM`,
            vx + 10,
            vy + 16
          );
          ctx.restore();
        });
      }

      // =========================================================================
      // 7. SMOOTH CONTINUOUS DRONE QUADROTORS (60 FPS Motion, Spinners, Beams)
      // =========================================================================
      if (viewMode !== 'ELEVATION') {
        drones.forEach((drone, idx) => {
          if (selectedFloor !== 'ALL' && drone.floor && drone.floor !== Number(selectedFloor)) return;

          const anim = anims[drone.drone_id] || drone;
          const isSelected = drone.drone_id === selectedDroneId;
          const status = drone.operational_status || drone.operationalStatus || 'HEALTHY';
          const curRole = drone.current_role || drone.currentRole || 'Search and exploration';
          const isRelay = curRole === 'Communication relay';
          const droneColor = drone.assigned_color || drone.assignedColor || DRONE_PALETTE[idx % DRONE_PALETTE.length];
          const drainRate = drone.battery_drain_rate || drone.batteryDrainRate || (isRelay ? 0.10 : 0.35);

          ctx.save();
          ctx.translate(anim.x, anim.y);

          // Dynamic Forward Scanning Searchlight / LiDAR Beam
          if (showBeams && !isRelay) {
            const beamAngle = anim.angle + Math.sin(t * 3.5) * 0.22; // Smooth continuous beam sweep
            const beamDist = 65;
            const beamSpread = 0.55;

            ctx.save();
            const beamGrad = ctx.createRadialGradient(0, 0, 8, 0, 0, beamDist);
            beamGrad.addColorStop(0, 'rgba(0, 240, 255, 0.40)');
            beamGrad.addColorStop(0.5, 'rgba(0, 240, 255, 0.15)');
            beamGrad.addColorStop(1, 'rgba(0, 240, 255, 0.0)');

            ctx.fillStyle = beamGrad;
            ctx.beginPath();
            ctx.moveTo(0, 0);
            ctx.arc(0, 0, beamDist, beamAngle - beamSpread, beamAngle + beamSpread);
            ctx.closePath();
            ctx.fill();
            ctx.restore();
          } else if (isRelay) {
            // Pulsing Eco Relay Wireless Anchor Ring
            const relayPulse = 28 + Math.sin(t * 4) * 5;
            ctx.strokeStyle = 'rgba(168, 85, 247, 0.65)';
            ctx.lineWidth = 1.8;
            ctx.setLineDash([3, 3]);
            ctx.beginPath();
            ctx.arc(0, 0, relayPulse, 0, Math.PI * 2);
            ctx.stroke();
            ctx.setLineDash([]);
          }

          // Pulsing Thruster Exhaust Glow Behind Drone
          const thrusterPulse = Math.sin(t * 12) * 2;
          ctx.fillStyle = isRelay ? 'rgba(168, 85, 247, 0.4)' : 'rgba(0, 240, 255, 0.35)';
          ctx.beginPath();
          ctx.arc(0, 0, 16 + thrusterPulse, 0, Math.PI * 2);
          ctx.fill();

          // Selected Ring Indicator
          if (isSelected) {
            ctx.strokeStyle = '#38BDF8';
            ctx.lineWidth = 2.2;
            ctx.setLineDash([4, 4]);
            ctx.beginPath();
            ctx.arc(0, 0, 24, 0, Math.PI * 2);
            ctx.stroke();
            ctx.setLineDash([]);
          }

          // Drone Quadrotor Carbon-Fiber Arms
          ctx.strokeStyle = '#334155';
          ctx.lineWidth = 2.5;
          ctx.beginPath();
          ctx.moveTo(-11, -11);
          ctx.lineTo(11, 11);
          ctx.moveTo(-11, 11);
          ctx.lineTo(11, -11);
          ctx.stroke();

          // Rotating Propeller Blades in Drone's Distinct Vibrant Color
          const bladeRot = anim.rotorAngle || 0;
          [
            [-11, -11],
            [11, -11],
            [-11, 11],
            [11, 11]
          ].forEach(([rx, ry], rIdx) => {
            ctx.save();
            ctx.translate(rx, ry);
            ctx.rotate(bladeRot * (rIdx % 2 === 0 ? 1 : -1));

            // Propeller Blade Disk
            ctx.strokeStyle = droneColor;
            ctx.lineWidth = 1.4;
            ctx.beginPath();
            ctx.moveTo(-5.5, 0);
            ctx.lineTo(5.5, 0);
            ctx.stroke();

            // Rotor Hub
            ctx.fillStyle = '#1E293B';
            ctx.beginPath();
            ctx.arc(0, 0, 2.5, 0, Math.PI * 2);
            ctx.fill();
            ctx.stroke();
            ctx.restore();
          });

          // Fuselage Core with Role Hue
          ctx.fillStyle = '#0F172A';
          ctx.strokeStyle = droneColor;
          ctx.lineWidth = 2;
          ctx.beginPath();
          ctx.arc(0, 0, 8, 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();

          // Health Status LED Indicator
          ctx.fillStyle =
            status === 'HEALTHY' ? '#10B981' : status === 'DEGRADED' ? '#F59E0B' : '#EF4444';
          ctx.beginPath();
          ctx.arc(0, 0, 3.2, 0, Math.PI * 2);
          ctx.fill();

          // Drone Callout HUD Tag (High-contrast slate badge so always legible on daylight plan)
          const roleName = drone.current_role || drone.currentRole || 'Search and exploration';
          const shortRole = roleName.includes('Thermal') || roleName.includes('Victim')
            ? 'THERMAL VICTIM'
            : roleName.includes('Mapping')
            ? 'LIDAR MAPPING'
            : roleName.includes('relay')
            ? 'MESH RELAY'
            : roleName.includes('Return') || roleName.includes('Land')
            ? 'SAFE RTL'
            : 'SEARCH';
          const badgeBg = isRelay
            ? '#4F46E5'
            : shortRole === 'THERMAL VICTIM'
            ? '#E11D48'
            : shortRole === 'LIDAR MAPPING'
            ? '#059669'
            : shortRole === 'SAFE RTL'
            ? '#DC2626'
            : '#2563EB';
          const shortLabel = shortRole === 'THERMAL VICTIM'
            ? 'THERMAL'
            : shortRole === 'LIDAR MAPPING'
            ? 'LIDAR'
            : shortRole === 'MESH RELAY'
            ? 'RELAY'
            : shortRole === 'SAFE RTL'
            ? 'RTL'
            : 'SEARCH';
          const badgeOffY = idx % 2 === 0 ? -24 : 10;

          ctx.fillStyle = 'rgba(15, 23, 42, 0.88)';
          ctx.fillRect(12, badgeOffY, 82, 26);
          ctx.strokeStyle = badgeBg;
          ctx.lineWidth = 1;
          ctx.strokeRect(12, badgeOffY, 82, 26);

          ctx.font = 'bold 8.5px JetBrains Mono, monospace';
          ctx.fillStyle = '#FFFFFF';
          ctx.fillText(drone.drone_id, 15, badgeOffY + 10);

          ctx.fillStyle = badgeBg;
          ctx.fillRect(15, badgeOffY + 13, 48, 10);
          ctx.fillStyle = '#FFFFFF';
          ctx.font = 'bold 7px JetBrains Mono, monospace';
          ctx.fillText(shortLabel, 17, badgeOffY + 20.5);

          ctx.font = '7px JetBrains Mono, monospace';
          ctx.fillStyle = '#CBD5E1';
          ctx.fillText(`${Math.round(drone.battery)}%`, 67, badgeOffY + 20.5);

          ctx.restore();
        });
      }

      animFrameRef.current = requestAnimationFrame(render);
    };

    animFrameRef.current = requestAnimationFrame(render);

    return () => {
      isRunning = false;
      if (animFrameRef.current) cancelAnimationFrame(animFrameRef.current);
    };
  }, []);

  // Click handler for drone selection
  const handleCanvasClick = (e) => {
    const canvas = canvasRef.current;
    if (!canvas || !onSelectDrone) return;
    const rect = canvas.getBoundingClientRect();
    const scaleX = 800 / rect.width;
    const scaleY = 600 / rect.height;
    const clickX = (e.clientX - rect.left) * scaleX;
    const clickY = (e.clientY - rect.top) * scaleY;

    const drones = simState?.drones || [];
    for (const d of drones) {
      const anim = droneAnimRef.current[d.drone_id] || d;
      const dist = Math.hypot(clickX - anim.x, clickY - anim.y);
      if (dist <= 30) {
        onSelectDrone(d.drone_id);
        return;
      }
    }
  };

  const env = simState?.environment;
  const numFloors = env?.num_floors || 3;
  const buildingName = env?.building_name || 'Multistorey Disaster Complex';

  return (
    <div className="relative border border-slate-200 rounded-xl overflow-hidden bg-white shadow-sm flex flex-col items-center justify-center">
      {/* Top 2D Viewport Toolbar */}
      <div className="w-full bg-white border-b border-slate-200 px-4 py-2.5 flex flex-wrap items-center justify-between text-xs select-none gap-2">
        <div className="flex items-center space-x-2 text-slate-800">
          <span className="w-2 h-2 rounded-full bg-blue-600" />
          <span className="font-semibold">{buildingName}</span>
          <span className="text-slate-300">|</span>
          <span className="text-slate-500">{numFloors}-Storey Structure</span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center bg-slate-100 p-0.5 rounded-lg border border-slate-200">
            <button
              onClick={() => setViewMode('CUTAWAY')}
              className={`px-2.5 py-1 rounded-md text-xs font-medium transition cursor-pointer ${
                viewMode === 'CUTAWAY'
                  ? 'bg-white text-blue-700 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Cutaway
            </button>
            <button
              onClick={() => setViewMode('BLUEPRINT')}
              className={`px-2.5 py-1 rounded-md text-xs font-medium transition cursor-pointer ${
                viewMode === 'BLUEPRINT'
                  ? 'bg-white text-blue-700 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              CAD Floorplan
            </button>
            <button
              onClick={() => setViewMode('ELEVATION')}
              className={`px-2.5 py-1 rounded-md text-xs font-medium transition cursor-pointer ${
                viewMode === 'ELEVATION'
                  ? 'bg-white text-blue-700 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Elevation (L1–L{numFloors})
            </button>
          </div>

          {viewMode !== 'ELEVATION' && (
            <div className="flex items-center space-x-1 bg-slate-100 p-0.5 rounded-lg border border-slate-200">
              <button
                onClick={() => setSelectedFloor('ALL')}
                className={`px-2 py-1 rounded-md text-xs font-medium transition cursor-pointer ${
                  selectedFloor === 'ALL'
                    ? 'bg-white text-blue-700 shadow-sm'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                All
              </button>
              {Array.from({ length: numFloors }).map((_, i) => {
                const fl = i + 1;
                return (
                  <button
                    key={fl}
                    onClick={() => setSelectedFloor(fl.toString())}
                    className={`px-2 py-1 rounded-md text-xs font-medium transition cursor-pointer ${
                      selectedFloor === fl.toString()
                        ? 'bg-white text-blue-700 shadow-sm'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    L{fl}
                  </button>
                );
              })}
            </div>
          )}

          <div className="flex items-center space-x-1">
            {viewMode === 'CUTAWAY' && (
              <button
                onClick={() => setShowImageBackdrop(!showImageBackdrop)}
                className={`px-2.5 py-1 rounded-lg text-xs font-medium border transition cursor-pointer ${
                  showImageBackdrop
                    ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                    : 'bg-white text-slate-500 border-slate-200'
                }`}
              >
                Photo: {showImageBackdrop ? 'On' : 'Off'}
              </button>
            )}
            <button
              onClick={() => setShowBeams(!showBeams)}
              className={`px-2.5 py-1 rounded-lg text-xs font-medium border transition cursor-pointer ${
                showBeams
                  ? 'bg-blue-50 text-blue-700 border-blue-200'
                  : 'bg-white text-slate-500 border-slate-200'
              }`}
            >
              Beams
            </button>
          </div>
        </div>
      </div>

      <canvas
        ref={canvasRef}
        onClick={handleCanvasClick}
        style={{ width: '100%', height: 'auto', aspectRatio: '800 / 600' }}
        className="cursor-crosshair block bg-slate-100"
      />

      {/* Bottom Legend */}
      <div className="w-full bg-slate-50 border-t border-slate-200 px-4 py-2 flex flex-wrap items-center justify-between text-[11px] text-slate-600 select-none gap-2">
        <div className="flex flex-wrap items-center gap-4">
          <span className="flex items-center space-x-1.5">
            <span className="w-2.5 h-2.5 rounded-sm bg-emerald-500/30 border border-emerald-600" />
            <span>Explored Area</span>
          </span>
          <span className="flex items-center space-x-1.5">
            <span className="w-3.5 h-0.5 bg-emerald-600" />
            <span>Strong Mesh Link</span>
          </span>
          <span className="flex items-center space-x-1.5">
            <span className="w-3.5 h-0.5 bg-indigo-600" />
            <span>Stairwell Relay Bridge</span>
          </span>
          <span className="flex items-center space-x-1.5">
            <span className="w-2.5 h-0.5 bg-amber-600" />
            <span>Cross-Floor / Weak RF</span>
          </span>
          <span className="flex items-center space-x-1.5">
            <span className="w-2 h-2 rounded-full bg-red-500" />
            <span>Survivor (Untriaged / Found)</span>
          </span>
        </div>
      </div>
    </div>
  );
};

// =============================================================================
// PROCEDURAL ARCHITECTURAL RENDERERS (Real-Life Building & Site Context)
// =============================================================================

function drawSiteSurroundings2D(ctx, width, height) {
  // Grassy Perimeter Lawn & Courtyard Ground
  ctx.fillStyle = '#DCFCE7';
  ctx.fillRect(0, 0, width, height);

  // Asphalt City Street along Bottom & Left Perimeter
  ctx.fillStyle = '#334155';
  ctx.fillRect(0, height - 34, width, 34);
  ctx.fillRect(0, 0, 26, height);

  // Dashed Center Road Markings
  ctx.strokeStyle = '#F8FAFC';
  ctx.lineWidth = 1.5;
  ctx.setLineDash([16, 12]);
  ctx.beginPath();
  ctx.moveTo(30, height - 17);
  ctx.lineTo(width, height - 17);
  ctx.stroke();
  ctx.setLineDash([]);

  // White Pedestrian Crosswalk at Building Main Entrance
  ctx.fillStyle = '#F1F5F9';
  for (let cx = width / 2 - 36; cx <= width / 2 + 28; cx += 12) {
    ctx.fillRect(cx, height - 31, 6, 26);
  }

  // Concrete Paved Sidewalk Apron around the Building
  ctx.fillStyle = '#CBD5E1';
  ctx.fillRect(30, 26, width - 54, height - 64);
  ctx.strokeStyle = '#94A3B8';
  ctx.lineWidth = 1;
  ctx.strokeRect(30, 26, width - 54, height - 64);

  // Landscaping Courtyard Trees along Right / Top Perimeter
  [
    [16, 80],
    [16, 210],
    [16, 390],
    [width - 14, 95],
    [width - 14, 290],
    [width - 14, 470],
    [120, 14],
    [680, 14]
  ].forEach(([tx, ty]) => {
    ctx.fillStyle = '#15803D';
    ctx.beginPath();
    ctx.arc(tx, ty, 10, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = '#22C55E';
    ctx.beginPath();
    ctx.arc(tx - 2, ty - 2, 6, 0, Math.PI * 2);
    ctx.fill();
  });
}

function drawRoomInteriorProps2D(ctx, room) {
  const { x, y, w, h, name = '', type = '' } = room;
  const lowName = name.toLowerCase();

  ctx.save();
  // Subtle interior furniture & stair silhouettes
  if (type === 'SHAFT' || lowName.includes('stair')) {
    // Staircase treads & handrail
    ctx.fillStyle = '#E2E8F0';
    ctx.fillRect(x + 8, y + 22, w - 16, h - 30);
    ctx.strokeStyle = '#64748B';
    ctx.lineWidth = 1;
    const steps = 7;
    const stepH = (h - 32) / steps;
    for (let s = 0; s < steps; s++) {
      ctx.beginPath();
      ctx.moveTo(x + 10, y + 24 + s * stepH);
      ctx.lineTo(x + w - 10, y + 24 + s * stepH);
      ctx.stroke();
    }
    ctx.strokeStyle = '#475569';
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(x + w / 2, y + h - 10);
    ctx.lineTo(x + w / 2, y + 26);
    ctx.stroke();
  } else if (lowName.includes('ward') || lowName.includes('bed') || lowName.includes('icu') || lowName.includes('patient')) {
    // Hospital / Bedroom Beds
    const cols = w > 180 ? 2 : 1;
    for (let c = 0; c < cols; c++) {
      const bx = x + 14 + c * 52;
      const by = y + 28;
      ctx.fillStyle = '#FFFFFF';
      ctx.strokeStyle = '#94A3B8';
      ctx.lineWidth = 1;
      ctx.fillRect(bx, by, 38, 22);
      ctx.strokeRect(bx, by, 38, 22);
      ctx.fillStyle = '#BFDBFE';
      ctx.fillRect(bx + 2, by + 3, 10, 16);
    }
  } else if (lowName.includes('living') || lowName.includes('lounge') || lowName.includes('lobby') || lowName.includes('waiting')) {
    // Sofa + Coffee Table
    ctx.fillStyle = '#E2E8F0';
    ctx.strokeStyle = '#94A3B8';
    ctx.lineWidth = 1;
    ctx.fillRect(x + 14, y + 30, 44, 16);
    ctx.strokeRect(x + 14, y + 30, 44, 16);
    ctx.fillStyle = '#D6D3D1';
    ctx.fillRect(x + 22, y + 52, 28, 14);
  } else {
    // Desk / Workbench
    ctx.fillStyle = '#E7E5E4';
    ctx.strokeStyle = '#A8A29E';
    ctx.lineWidth = 1;
    ctx.fillRect(x + w - 52, y + 26, 36, 18);
    ctx.strokeRect(x + w - 52, y + 26, 36, 18);
  }
  ctx.restore();
}

function drawProceduralCutawayBuilding(ctx, width, height, numFloors, rooms, selectedFloor) {
  drawSiteSurroundings2D(ctx, width, height);

  // Building Footing & Interior Slab
  ctx.fillStyle = '#F8FAFC';
  ctx.fillRect(40, 40, width - 80, height - 80);

  // Tiled Central Access Corridor
  ctx.fillStyle = '#EEF2F7';
  ctx.fillRect(48, height / 2 - 24, width - 96, 48);
  ctx.strokeStyle = '#CBD5E1';
  ctx.lineWidth = 1;
  for (let gx = 48; gx < width - 48; gx += 24) {
    ctx.beginPath();
    ctx.moveTo(gx, height / 2 - 24);
    ctx.lineTo(gx, height / 2 + 24);
    ctx.stroke();
  }

  // Thick Exterior Brick / Architectural Walls
  ctx.strokeStyle = '#334155';
  ctx.lineWidth = 7;
  ctx.strokeRect(40, 40, width - 80, height - 80);

  // Glazed Perimeter Glass Window Strips along exterior facade
  ctx.strokeStyle = '#38BDF8';
  ctx.lineWidth = 3;
  for (let wx = 70; wx < width - 90; wx += 95) {
    ctx.beginPath();
    ctx.moveTo(wx, 40);
    ctx.lineTo(wx + 52, 40);
    if (Math.abs(wx - width / 2) > 55) {
      ctx.moveTo(wx, height - 40);
      ctx.lineTo(wx + 52, height - 40);
    }
    ctx.stroke();
  }
  for (let wy = 75; wy < height - 95; wy += 95) {
    ctx.beginPath();
    ctx.moveTo(40, wy);
    ctx.lineTo(40, wy + 52);
    ctx.moveTo(width - 40, wy);
    ctx.lineTo(width - 40, wy + 52);
    ctx.stroke();
  }

  // Main Ground Entrance Vestibule
  ctx.fillStyle = '#F8FAFC';
  ctx.fillRect(width / 2 - 36, height - 44, 72, 10);
  ctx.fillStyle = '#0F172A';
  ctx.font = 'bold 8px JetBrains Mono, monospace';
  ctx.fillText('▲ MAIN ENTRANCE LOBBY', width / 2 - 54, height - 46);

  // Structural Reinforced Columns
  ctx.fillStyle = '#475569';
  for (let x = 60; x < width - 60; x += 140) {
    ctx.fillRect(x - 4, 38, 8, 8);
    ctx.fillRect(x - 4, height - 46, 8, 8);
  }
}

function drawCADBlueprintFloorplan(ctx, width, height, rooms, selectedFloor, obstacles) {
  // Architectural White/Slate Technical Blueprint Grid
  ctx.strokeStyle = 'rgba(148, 163, 184, 0.25)';
  ctx.lineWidth = 1;
  for (let x = 0; x <= width; x += 30) {
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, height);
    ctx.stroke();
  }
  for (let y = 0; y <= height; y += 30) {
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
    ctx.stroke();
  }

  // Double-line Architectural Exterior Masonry Walls
  ctx.fillStyle = '#FFFFFF';
  ctx.fillRect(40, 40, width - 80, height - 80);
  ctx.strokeStyle = '#0F172A';
  ctx.lineWidth = 4;
  ctx.strokeRect(40, 40, width - 80, height - 80);
  ctx.strokeStyle = '#475569';
  ctx.lineWidth = 1.2;
  ctx.strokeRect(46, 46, width - 92, height - 92);

  // Exterior Entrance Doorway
  ctx.fillStyle = '#FFFFFF';
  ctx.fillRect(width / 2 - 40, height - 43, 80, 9);
  ctx.strokeStyle = '#0284C7';
  ctx.strokeRect(width / 2 - 40, height - 43, 80, 9);
  ctx.fillStyle = '#0369A1';
  ctx.font = 'bold 8px JetBrains Mono, monospace';
  ctx.fillText('▼ GROUND ENTRANCE', width / 2 - 48, height - 26);

  // Central Corridor
  ctx.fillStyle = '#F1F5F9';
  ctx.fillRect(50, height / 2 - 24, width - 100, 48);
  ctx.strokeStyle = '#94A3B8';
  ctx.setLineDash([6, 4]);
  ctx.strokeRect(50, height / 2 - 24, width - 100, 48);
  ctx.setLineDash([]);
  ctx.fillStyle = '#475569';
  ctx.font = '8px JetBrains Mono, monospace';
  ctx.fillText('CENTRAL ACCESS CORRIDOR', width / 2 - 64, height / 2 + 3);

  // Concrete Rooms with Door Swing Arcs & Furniture
  rooms.forEach((room) => {
    if (selectedFloor !== 'ALL' && room.floor !== Number(selectedFloor)) return;
    const { x, y, w, h, id, name, floor } = room;

    ctx.fillStyle = floor === 1 ? '#F0F9FF' : floor === 2 ? '#F0FDF4' : '#FAF5FF';
    ctx.fillRect(x, y, w, h);

    drawRoomInteriorProps2D(ctx, room);

    ctx.strokeStyle = '#334155';
    ctx.lineWidth = 2;
    ctx.strokeRect(x, y, w, h);

    // Door Swing Arc
    const doorX = x + 16;
    const doorY = y + h;
    ctx.strokeStyle = '#0284C7';
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.arc(doorX, doorY, 14, Math.PI, Math.PI * 1.5);
    ctx.stroke();

    // Structural Columns
    ctx.fillStyle = '#0F172A';
    [
      [x, y],
      [x + w, y],
      [x, y + h],
      [x + w, y + h]
    ].forEach(([cx, cy]) => {
      ctx.fillRect(cx - 3, cy - 3, 6, 6);
    });

    ctx.font = 'bold 8.5px JetBrains Mono, monospace';
    ctx.fillStyle = '#0F172A';
    ctx.fillText(`${id} • ${name.toUpperCase()}`, x + 8, y + 15);
    ctx.font = '7.5px JetBrains Mono, monospace';
    ctx.fillStyle = '#64748B';
    ctx.fillText(`FLOOR ${floor}`, x + 8, y + 25);
  });

  if (obstacles) {
    obstacles.forEach((obs) => {
      ctx.fillStyle = '#FEF3C7';
      ctx.strokeStyle = '#D97706';
      ctx.lineWidth = 1.5;
      ctx.fillRect(obs.x, obs.y, obs.width, obs.height);
      ctx.strokeRect(obs.x, obs.y, obs.width, obs.height);

      ctx.fillStyle = '#B45309';
      ctx.font = 'bold 8px JetBrains Mono, monospace';
      ctx.fillText(`⊘ ${obs.id}`, obs.x + 4, obs.y + 12);
    });
  }
}

function drawArchitecturalRoomOverlays(ctx, rooms, selectedFloor, isDaylightPlan) {
  rooms.forEach((room) => {
    if (selectedFloor !== 'ALL' && room.floor !== Number(selectedFloor)) return;

    const { x, y, w, h, id, name, floor, type } = room;

    if (isDaylightPlan) {
      // Realistic flooring finish per floor / zone
      ctx.fillStyle =
        type === 'SHAFT'
          ? 'rgba(226, 232, 240, 0.92)'
          : floor === 1
          ? 'rgba(255, 251, 235, 0.85)' // warm travertine / wood
          : floor === 2
          ? 'rgba(240, 253, 250, 0.82)'
          : 'rgba(239, 246, 255, 0.82)';
      ctx.fillRect(x, y, w, h);
      drawRoomInteriorProps2D(ctx, room);
    } else {
      ctx.fillStyle = 'rgba(6, 182, 212, 0.08)';
      ctx.fillRect(x, y, w, h);
    }

    // Crisp Room Partition Walls + Doorway Cutout
    ctx.strokeStyle = isDaylightPlan
      ? floor === 1
        ? '#475569'
        : floor === 2
        ? '#059669'
        : '#4F46E5'
      : room.floor === 1
      ? '#06B6D4'
      : room.floor === 2
      ? '#10B981'
      : '#A78BFA';
    ctx.lineWidth = isDaylightPlan ? 2.2 : 1.6;
    ctx.strokeRect(x, y, w, h);

    // Doorway swing arc on lower edge
    if (type !== 'SHAFT') {
      ctx.strokeStyle = isDaylightPlan ? '#64748B' : '#38BDF8';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.arc(x + 14, y + h, 11, Math.PI, Math.PI * 1.5);
      ctx.stroke();
    }

    // Clean Header Tag (clipped to room width so labels never spill outside room box)
    ctx.save();
    ctx.beginPath();
    ctx.rect(x + 2, y + 2, Math.max(20, w - 4), 17);
    ctx.clip();
    ctx.fillStyle = isDaylightPlan ? 'rgba(255, 255, 255, 0.94)' : 'rgba(15, 23, 42, 0.85)';
    ctx.fillRect(x + 2, y + 2, Math.max(20, w - 4), 17);
    ctx.fillStyle = isDaylightPlan ? '#0F172A' : '#F8FAFC';
    ctx.font = 'bold 8px JetBrains Mono, monospace';
    ctx.fillText(`${id} • ${name.toUpperCase()}`, x + 7, y + 13);
    ctx.restore();

    // Stairwell / Elevator Relay Core Highlight
    if (type === 'SHAFT') {
      ctx.strokeStyle = '#6366F1';
      ctx.lineWidth = 1.6;
      ctx.setLineDash([4, 3]);
      ctx.strokeRect(x + 4, y + 4, w - 8, h - 8);
      ctx.setLineDash([]);
      ctx.fillStyle = '#4338CA';
      ctx.font = 'bold 7.5px JetBrains Mono, monospace';
      ctx.fillText('▲ STAIRWELL RELAY SHAFT ▼', x + 8, y + h - 6);
    }
  });
}

function drawVerticalElevationView(ctx, width, height, numFloors, env, drones, anims, selectedFloor) {
  // Daylight Sky Gradient & Ground Street
  const skyGrad = ctx.createLinearGradient(0, 0, 0, height - 40);
  skyGrad.addColorStop(0, '#E0F2FE');
  skyGrad.addColorStop(1, '#F8FAFC');
  ctx.fillStyle = skyGrad;
  ctx.fillRect(0, 0, width, height - 40);

  // Adjacent Neighbouring Building Silhouettes in Background for Real-Life Context
  ctx.fillStyle = '#CBD5E1';
  ctx.fillRect(10, height - 210, 32, 170);
  ctx.fillRect(width - 42, height - 260, 32, 220);

  // Asphalt Street & Sidewalk Base
  ctx.fillStyle = '#94A3B8';
  ctx.fillRect(0, height - 42, width, 12);
  ctx.fillStyle = '#334155';
  ctx.fillRect(0, height - 30, width, 30);

  // Main Cutaway Building Structure
  ctx.fillStyle = '#FFFFFF';
  ctx.fillRect(50, 50, width - 100, height - 90);
  ctx.strokeStyle = '#334155';
  ctx.lineWidth = 4;
  ctx.strokeRect(50, 50, width - 100, height - 90);

  // Roof Parapet, HVAC Unit & Helipad Penthouse
  ctx.fillStyle = '#475569';
  ctx.fillRect(width / 2 - 80, 24, 160, 26);
  ctx.strokeStyle = '#1E293B';
  ctx.strokeRect(width / 2 - 80, 24, 160, 26);

  ctx.strokeStyle = '#FFFFFF';
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.arc(width / 2, 37, 9, 0, Math.PI * 2);
  ctx.stroke();
  ctx.fillStyle = '#FFFFFF';
  ctx.font = 'bold 9px JetBrains Mono, monospace';
  ctx.fillText('H', width / 2 - 3.5, 40.5);

  // Rooftop Antenna Mast
  ctx.strokeStyle = '#475569';
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(width / 2 - 120, 50);
  ctx.lineTo(width / 2 - 120, 12);
  ctx.stroke();
  ctx.fillStyle = '#EF4444';
  ctx.beginPath();
  ctx.arc(width / 2 - 120, 12, 3.5, 0, Math.PI * 2);
  ctx.fill();

  // Draw Vertical Floors, Glass Window Bays & Reinforced Slabs
  const floorHeight = (height - 110) / numFloors;

  for (let f = 0; f < numFloors; f++) {
    const floorNum = numFloors - f;
    const floorY = 50 + f * floorHeight;

    // Subtle interior wall backdrop & window panes
    ctx.fillStyle = floorNum % 2 === 0 ? '#F8FAFC' : '#F1F5F9';
    ctx.fillRect(52, floorY, width - 104, floorHeight - 12);

    // Glazed Exterior Window Bays
    ctx.fillStyle = 'rgba(186, 230, 253, 0.55)';
    ctx.strokeStyle = '#64748B';
    ctx.lineWidth = 1;
    for (let wx = 78; wx < width - 120; wx += 140) {
      if (Math.abs(wx - width / 2) > 55) {
        ctx.fillRect(wx, floorY + 14, 72, Math.max(18, floorHeight - 40));
        ctx.strokeRect(wx, floorY + 14, 72, Math.max(18, floorHeight - 40));
      }
    }

    // Concrete Floor Slab
    ctx.fillStyle = '#64748B';
    ctx.fillRect(50, floorY + floorHeight - 12, width - 100, 12);
    ctx.strokeStyle = '#334155';
    ctx.strokeRect(50, floorY + floorHeight - 12, width - 100, 12);

    // Floor Label
    ctx.fillStyle = '#0F172A';
    ctx.font = 'bold 9.5px JetBrains Mono, monospace';
    ctx.fillText(`FLOOR ${floorNum} (${floorNum * 4}m)`, 62, floorY + 20);

    // Structural Columns
    for (let c = 120; c < width - 100; c += 140) {
      ctx.fillStyle = '#94A3B8';
      ctx.fillRect(c, floorY, 10, floorHeight - 12);
    }
  }

  // Central Vertical Stairwell & Relay Shaft
  const shaftX = width / 2 - 35;
  const shaftW = 70;
  ctx.fillStyle = 'rgba(99, 102, 241, 0.08)';
  ctx.fillRect(shaftX, 50, shaftW, height - 102);
  ctx.strokeStyle = '#4F46E5';
  ctx.lineWidth = 2;
  ctx.setLineDash([4, 4]);
  ctx.strokeRect(shaftX, 50, shaftW, height - 102);
  ctx.setLineDash([]);

  ctx.fillStyle = '#4338CA';
  ctx.font = 'bold 8px JetBrains Mono, monospace';
  ctx.fillText('STAIRWELL CORE', shaftX + 2, 66);

  // Victims on Floor Levels
  if (env?.victims) {
    env.victims.forEach((v, vIdx) => {
      const f = v.floor || 1;
      const vy = 50 + (numFloors - f) * floorHeight + floorHeight - 24;
      const vx = 100 + ((vIdx * 55) % (width - 240));

      ctx.fillStyle = v.detected ? '#10B981' : '#EF4444';
      ctx.beginPath();
      ctx.arc(vx, vy, 4.5, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = '#0F172A';
      ctx.font = 'bold 7.5px JetBrains Mono, monospace';
      ctx.fillText(`Survivor #${vIdx + 1} (F${f})`, vx + 8, vy + 3);
    });
  }

  // Cross-Floor Mesh Links in Elevation View
  const topology = drones.length > 1 ? env?.topology : null;
  if (drones.length > 1) {
    const getPos = (d) => ({
      dx: 120 + (d.x / 800) * (width - 260),
      dy: 50 + (numFloors - (d.floor || 1)) * floorHeight + 35
    });
    const relayDrone = drones.find((d) => (d.current_role || '').toLowerCase().includes('relay'));
    if (relayDrone) {
      const rp = getPos(relayDrone);
      drones.forEach((d) => {
        if (d.drone_id === relayDrone.drone_id) return;
        const dp = getPos(d);
        ctx.save();
        ctx.strokeStyle = 'rgba(79, 70, 229, 0.45)';
        ctx.lineWidth = 1.4;
        ctx.setLineDash([4, 3]);
        ctx.beginPath();
        ctx.moveTo(rp.dx, rp.dy);
        ctx.lineTo(dp.dx, dp.dy);
        ctx.stroke();
        ctx.restore();
      });
    }
  }

  // Drones Navigating Vertical Floors
  drones.forEach((d, idx) => {
    const f = d.floor || 1;
    const droneColor = d.assigned_color || d.assignedColor || DRONE_PALETTE[idx % DRONE_PALETTE.length];
    const dy = 50 + (numFloors - f) * floorHeight + 35 + (idx % 3) * 14;
    const dx = 120 + (d.x / 800) * (width - 260);

    ctx.save();
    ctx.translate(dx, dy);

    ctx.strokeStyle = droneColor;
    ctx.lineWidth = 2.2;
    ctx.beginPath();
    ctx.moveTo(-8, -8);
    ctx.lineTo(8, 8);
    ctx.moveTo(-8, 8);
    ctx.lineTo(8, -8);
    ctx.stroke();

    ctx.fillStyle = '#0F172A';
    ctx.beginPath();
    ctx.arc(0, 0, 5, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = '#0F172A';
    ctx.font = 'bold 8px JetBrains Mono, monospace';
    ctx.fillText(`${d.drone_id} (F${f})`, 12, 3);
    ctx.restore();
  });
}
