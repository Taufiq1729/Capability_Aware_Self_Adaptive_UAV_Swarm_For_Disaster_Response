import React, { useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { Activity, ArrowRight } from 'lucide-react';

export const LandingPage = () => {
  const navigate = useNavigate();
  const canvasRef = useRef(null);

  // Subtle Light-Themed Swarm Mesh Backdrop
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

    const colors = ['#2563EB', '#059669', '#4F46E5', '#D97706'];
    const drones = Array.from({ length: 6 }, (_, i) => ({
      x: Math.random() * window.innerWidth,
      y: Math.random() * window.innerHeight,
      vx: (Math.random() >= 0.5 ? 1 : -1) * (1.4 + Math.random() * 1.2),
      vy: (Math.random() - 0.5) * 1.2,
      color: colors[i % colors.length],
      isRelay: i % 3 === 0,
      height: i % 3 === 0 ? 110 : 90,
      phase: Math.random() * Math.PI * 2
    }));

    let frame = 0;
    const drawQuadcopter = (d) => {
      const tilt = Math.max(-0.18, Math.min(0.18, d.vx * 0.12));
      const hoverBob = Math.sin(frame * 0.03 + d.phase) * 3;
      const drawW = d.height * 1.34;
      const drawH = d.height;

      ctx.save();
      ctx.translate(d.x, d.y + hoverBob);

      ctx.strokeStyle = 'rgba(37, 99, 235, 0.14)';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.arc(0, 0, drawW * 0.5, 0, Math.PI * 2);
      ctx.stroke();

      ctx.rotate(tilt);
      if (d.vx < 0) ctx.scale(-1, 1);

      if (droneImg.complete && droneImg.naturalWidth > 0) {
        ctx.globalAlpha = 0.65;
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

      drones.forEach((d) => {
        d.x += d.vx;
        d.y += d.vy;
        if (d.x < 40 || d.x > canvas.width - 40) d.vx *= -1;
        if (d.y < 40 || d.y > canvas.height - 40) d.vy *= -1;
      });

      const maxDist = 260;
      for (let i = 0; i < drones.length; i++) {
        for (let j = i + 1; j < drones.length; j++) {
          const dx = drones[i].x - drones[j].x;
          const dy = drones[i].y - drones[j].y;
          const dist = Math.hypot(dx, dy);
          if (dist < maxDist) {
            const alpha = (1 - dist / maxDist) * 0.18;
            ctx.strokeStyle = `rgba(37, 99, 235, ${alpha})`;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(drones[i].x, drones[i].y);
            ctx.lineTo(drones[j].x, drones[j].y);
            ctx.stroke();
          }
        }
      }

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
    <div className="relative min-h-screen bg-gradient-to-b from-white via-slate-50 to-slate-100 text-slate-900 overflow-hidden flex flex-col justify-between selection:bg-blue-100">
      {/* Subtle Live Mesh Canvas */}
      <canvas ref={canvasRef} className="absolute inset-0 pointer-events-none opacity-60" />

      {/* Minimal Top Brand Bar */}
      <header className="relative z-10 px-6 md:px-12 py-5 flex items-center justify-between">
        <div className="flex items-center space-x-3">
          <div className="w-9 h-9 rounded-xl bg-blue-600 flex items-center justify-center shadow-sm">
            <Activity className="w-5 h-5 text-white stroke-[2.25]" />
          </div>
          <span className="text-base font-bold tracking-tight text-slate-900">SAFE-SWARM</span>
        </div>
        <span className="text-xs font-medium text-slate-600 bg-white border border-slate-200 px-3 py-1 rounded-full shadow-sm">
          Disaster Response Multi-Agent System
        </span>
      </header>

      {/* Center Hero Section */}
      <main className="relative z-10 flex-1 flex items-center justify-center px-6 py-12">
        <div className="max-w-3xl text-center space-y-6 bg-white/85 backdrop-blur-sm border border-slate-200/80 rounded-3xl p-8 md:p-12 shadow-sm">
          <div className="inline-flex items-center space-x-2 px-3.5 py-1.5 rounded-full bg-blue-50 border border-blue-200 text-xs font-medium text-blue-700">
            <span className="w-2 h-2 rounded-full bg-emerald-500" />
            <span>Autonomous UAV Disaster Response</span>
          </div>

          <h1 className="text-4xl sm:text-5xl font-extrabold tracking-tight text-slate-900 leading-tight">
            Capability-Aware{' '}
            <span className="text-blue-600">
              Self-Adaptive UAV Swarms
            </span>
          </h1>

          <p className="text-sm sm:text-base text-slate-600 max-w-2xl mx-auto leading-relaxed">
            <strong className="text-slate-900">Swarm AI</strong> enables autonomous drones to collaborate like a
            self-organizing collective—sensing their surroundings, assessing onboard health, and dynamically adapting
            mission roles without any central controller. In disaster zones,{' '}
            <span className="text-blue-700 font-medium">a damaged drone doesn&apos;t mean a lost drone</span>: it
            seamlessly shifts to a communication relay while healthy peers continue search and rescue.
          </p>

          <div className="pt-2">
            <button
              onClick={() => navigate('/simulation')}
              className="group inline-flex items-center space-x-2.5 px-7 py-3.5 rounded-xl text-sm font-semibold bg-blue-600 hover:bg-blue-700 text-white shadow-sm transition-all duration-150 cursor-pointer"
            >
              <span>Open Simulation</span>
              <ArrowRight className="w-4 h-4 transition-transform group-hover:translate-x-1" />
            </button>
          </div>
        </div>
      </main>

      {/* Subtle Footer */}
      <footer className="relative z-10 px-6 py-4 text-center text-xs text-slate-500">
        SAFE-SWARM • Autonomous Multi-Storey Disaster Response Simulation
      </footer>
    </div>
  );
};
