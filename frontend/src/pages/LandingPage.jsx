import React, { useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { Activity, ArrowRight } from 'lucide-react';

export const LandingPage = () => {
  const navigate = useNavigate();
  const canvasRef = useRef(null);

  // Animated Swarm AI Quadcopter Mesh Backdrop
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let animId;
    const resize = () => {
      canvas.width = window.innerWidth;
      canvas.height = window.innerHeight;
    };
    resize();
    window.addEventListener('resize', resize);

    const droneImg = new Image();
    droneImg.src = '/drone_sprite.png';

    const colors = ['#06B6D4', '#10B981', '#8B5CF6', '#F59E0B'];
    const drones = Array.from({ length: 7 }, (_, i) => ({
      x: Math.random() * window.innerWidth,
      y: Math.random() * window.innerHeight,
      vx: (Math.random() >= 0.5 ? 1 : -1) * (2.0 + Math.random() * 1.6),
      vy: (Math.random() - 0.5) * 1.8,
      color: colors[i % colors.length],
      isRelay: i % 3 === 0,
      height: i % 3 === 0 ? 130 : 105,
      phase: Math.random() * Math.PI * 2
    }));

    let frame = 0;
    const drawQuadcopter = (d) => {
      const tilt = Math.max(-0.2, Math.min(0.2, d.vx * 0.15));
      const hoverBob = Math.sin(frame * 0.04 + d.phase) * 4;
      const drawW = d.height * 1.34;
      const drawH = d.height;

      ctx.save();
      ctx.translate(d.x, d.y + hoverBob);

      // Subtle communication / sensor ring
      ctx.strokeStyle = d.isRelay ? 'rgba(139, 92, 246, 0.25)' : 'rgba(6, 182, 212, 0.18)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.arc(0, 0, drawW * 0.55, 0, Math.PI * 2);
      ctx.stroke();

      // Natural aerodynamic banking & horizontal facing
      ctx.rotate(tilt);
      if (d.vx < 0) ctx.scale(-1, 1);

      if (droneImg.complete && droneImg.naturalWidth > 0) {
        ctx.globalAlpha = 0.95;
        ctx.drawImage(droneImg, -drawW / 2, -drawH / 2, drawW, drawH);
      } else {
        ctx.fillStyle = d.color;
        ctx.beginPath();
        ctx.arc(0, 0, 5, 0, Math.PI * 2);
        ctx.fill();
      }

      ctx.restore();
    };

    const render = () => {
      frame += 1;
      ctx.clearRect(0, 0, canvas.width, canvas.height);

      // Update positions
      drones.forEach((d) => {
        d.x += d.vx;
        d.y += d.vy;
        if (d.x < 40 || d.x > canvas.width - 40) d.vx *= -1;
        if (d.y < 40 || d.y > canvas.height - 40) d.vy *= -1;
      });

      // Draw P2P Mesh Links between drones
      const maxDist = 260;
      for (let i = 0; i < drones.length; i++) {
        for (let j = i + 1; j < drones.length; j++) {
          const dx = drones[i].x - drones[j].x;
          const dy = drones[i].y - drones[j].y;
          const dist = Math.hypot(dx, dy);
          if (dist < maxDist) {
            const alpha = (1 - dist / maxDist) * 0.35;
            ctx.strokeStyle = `rgba(6, 182, 212, ${alpha})`;
            ctx.lineWidth = 1.2;
            ctx.beginPath();
            ctx.moveTo(drones[i].x, drones[i].y);
            ctx.lineTo(drones[j].x, drones[j].y);
            ctx.stroke();
          }
        }
      }

      // Draw moving quadcopters
      drones.forEach(drawQuadcopter);

      animId = requestAnimationFrame(render);
    };

    render();
    return () => {
      cancelAnimationFrame(animId);
      window.removeEventListener('resize', resize);
    };
  }, []);

  return (
    <div className="relative min-h-screen bg-[#070B14] text-slate-100 overflow-hidden flex flex-col justify-between selection:bg-cyan-500/30">
      {/* Project-Related Disaster Building Backdrop */}
      <div
        className="absolute inset-0 bg-cover bg-center opacity-20 scale-105 pointer-events-none"
        style={{ backgroundImage: "url('/disaster_building.jpg')" }}
      />
      <div className="absolute inset-0 bg-gradient-to-b from-[#070B14]/90 via-[#070B14]/75 to-[#070B14] pointer-events-none" />

      {/* Live Animated UAV Quadcopter Swarm Canvas */}
      <canvas ref={canvasRef} className="absolute inset-0 pointer-events-none" />

      {/* Minimal Top Brand Bar */}
      <header className="relative z-10 px-6 md:px-12 py-5 flex items-center justify-between">
        <div className="flex items-center space-x-3">
          <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-cyan-600 via-sky-500 to-emerald-400 flex items-center justify-center shadow-[0_0_20px_rgba(6,182,212,0.4)]">
            <Activity className="w-5 h-5 text-slate-950 stroke-[2.5]" />
          </div>
          <span className="text-base font-bold font-mono tracking-wider text-white">SAFE-SWARM</span>
        </div>
        <span className="text-[11px] font-mono text-cyan-400/90 bg-cyan-950/60 border border-cyan-500/30 px-3 py-1 rounded-full">
          Disaster Response Multi-Agent System
        </span>
      </header>

      {/* Center Hero Section */}
      <main className="relative z-10 flex-1 flex items-center justify-center px-6 py-12">
        <div className="max-w-3xl text-center space-y-7">
          <div className="inline-flex items-center space-x-2 px-3.5 py-1.5 rounded-full bg-slate-900/80 border border-cyan-500/30 text-xs font-mono text-cyan-300 backdrop-blur-md">
            <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
            <span>SWARM AI • AUTONOMOUS UAV DISASTER RESPONSE</span>
          </div>

          <h1 className="text-4xl sm:text-5xl md:text-6xl font-extrabold tracking-tight text-white leading-[1.1]">
            Capability-Aware{' '}
            <span className="bg-gradient-to-r from-cyan-400 via-sky-300 to-emerald-400 bg-clip-text text-transparent">
              Self-Adaptive UAV Swarms
            </span>
          </h1>

          <p className="text-sm sm:text-base text-slate-300 max-w-2xl mx-auto leading-relaxed">
            <strong className="text-white">Swarm AI</strong> enables autonomous drones to collaborate like a
            self-organizing collective—sensing their surroundings, assessing onboard health, and dynamically adapting
            mission roles without any central controller. In disaster zones,{' '}
            <span className="text-cyan-300 font-medium">a damaged drone doesn&apos;t mean a lost drone</span>: it
            seamlessly shifts to a communication relay while healthy peers continue search and rescue.
          </p>

          {/* Primary CTA: Redirect to Simulation Page */}
          <div className="pt-2">
            <button
              onClick={() => navigate('/simulation')}
              className="group inline-flex items-center space-x-3 px-8 py-4 rounded-2xl text-sm font-mono font-bold bg-gradient-to-r from-cyan-500 to-emerald-500 hover:from-cyan-400 hover:to-emerald-400 text-slate-950 shadow-[0_0_30px_rgba(6,182,212,0.45)] hover:shadow-[0_0_40px_rgba(16,185,129,0.55)] transition-all duration-200 cursor-pointer"
            >
              <span>Get Started</span>
              <ArrowRight className="w-4 h-4 transition-transform group-hover:translate-x-1" />
            </button>
          </div>
        </div>
      </main>

      {/* Subtle Footer */}
      <footer className="relative z-10 px-6 py-4 text-center text-[11px] font-mono text-slate-500">
        SAFE-SWARM • Autonomous Multi-Storey Disaster Response Simulation
      </footer>
    </div>
  );
};
