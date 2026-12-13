import { useEffect, useRef } from "react";

/**
 * Nexus "ember" — an original, procedurally drawn glowing creature: a luminous
 * bell with drifting tendrils and rising sparks. Canvas 2D with additive
 * blending; capped at 30 fps, paused when off-screen or the window is hidden,
 * and drawn as a single still frame under Reduce Motion.
 */
export default function Ember({ className = "", tendrils = 16, sparks = 46, level = 0 }) {
  const canvasRef = useRef(null);
  const levelRef = useRef(level);
  levelRef.current = level;

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas.getContext("2d");
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let width = 0, height = 0, raf = 0, last = 0, visible = true;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);

    const rand = (a, b) => a + Math.random() * (b - a);
    const strands = Array.from({ length: tendrils }, (_, i) => ({
      offset: (i / (tendrils - 1)) * 2 - 1,
      length: rand(0.45, 0.95),
      phase: rand(0, Math.PI * 2),
      speed: rand(0.6, 1.2),
      width: rand(0.6, 1.8),
      alpha: rand(0.35, 0.8),
    }));
    const motes = Array.from({ length: sparks }, () => ({
      x: rand(0, 1), y: rand(0, 1), r: rand(0.4, 1.8), speed: rand(0.01, 0.04), drift: rand(0, Math.PI * 2), a: rand(0.2, 0.8),
    }));

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      width = rect.width; height = rect.height;
      canvas.width = Math.round(width * dpr); canvas.height = Math.round(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    const draw = t => {
      const time = t / 1000;
      const pulse = 1 + Math.sin(time * 1.3) * 0.035 + levelRef.current * 0.12;
      ctx.clearRect(0, 0, width, height);
      ctx.globalCompositeOperation = "lighter";

      const cx = width / 2 + Math.sin(time * 0.45) * width * 0.025;
      const cy = height * 0.3 + Math.sin(time * 0.8) * height * 0.02;
      const bellW = Math.min(width * 0.36, height * 0.3) * pulse;
      const bellH = bellW * 0.78;

      // Ambient halo
      const halo = ctx.createRadialGradient(cx, cy, 0, cx, cy, bellW * 2.6);
      halo.addColorStop(0, "rgba(255, 98, 36, 0.28)");
      halo.addColorStop(0.5, "rgba(255, 70, 20, 0.08)");
      halo.addColorStop(1, "rgba(255, 60, 10, 0)");
      ctx.fillStyle = halo;
      ctx.fillRect(0, 0, width, height);

      // Tendrils: wide faint pass + thin bright pass gives a glow without shadowBlur.
      for (const s of strands) {
        const startX = cx + s.offset * bellW * 0.92;
        const startY = cy + bellH * 0.18 + Math.abs(s.offset) * -bellH * 0.12;
        const len = height * 0.7 * s.length;
        ctx.beginPath();
        for (let k = 0; k <= 26; k++) {
          const p = k / 26;
          const sway = Math.sin(time * s.speed + s.phase + p * 4.2) * (8 + p * 34) + Math.sin(time * 0.5 + p * 2) * 10 * p;
          const x = startX + sway + s.offset * p * bellW * 0.35;
          const y = startY + p * len;
          k === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
        }
        ctx.strokeStyle = `rgba(255, 90, 30, ${0.09 * s.alpha})`;
        ctx.lineWidth = s.width * 5;
        ctx.stroke();
        ctx.strokeStyle = `rgba(255, 160, 110, ${0.55 * s.alpha})`;
        ctx.lineWidth = s.width * 0.9;
        ctx.stroke();
      }

      // Bell body
      const body = ctx.createRadialGradient(cx - bellW * 0.2, cy - bellH * 0.35, bellW * 0.05, cx, cy, bellW * 1.05);
      body.addColorStop(0, "rgba(255, 236, 220, 0.95)");
      body.addColorStop(0.25, "rgba(255, 150, 90, 0.75)");
      body.addColorStop(0.6, "rgba(255, 80, 25, 0.45)");
      body.addColorStop(1, "rgba(200, 40, 5, 0)");
      ctx.fillStyle = body;
      ctx.beginPath();
      ctx.ellipse(cx, cy, bellW, bellH, 0, Math.PI, 0);
      const skirt = Math.sin(time * 1.6) * bellH * 0.05;
      ctx.bezierCurveTo(cx + bellW * 0.7, cy + bellH * 0.28 + skirt, cx - bellW * 0.7, cy + bellH * 0.28 - skirt, cx - bellW, cy);
      ctx.fill();

      // Inner ribs
      ctx.lineWidth = 1;
      for (let r = -3; r <= 3; r++) {
        ctx.beginPath();
        ctx.moveTo(cx + r * bellW * 0.06, cy - bellH * 0.92);
        ctx.quadraticCurveTo(cx + r * bellW * 0.3, cy - bellH * 0.3, cx + r * bellW * 0.26, cy + bellH * 0.12);
        ctx.strokeStyle = `rgba(255, 210, 180, ${0.16 - Math.abs(r) * 0.03})`;
        ctx.stroke();
      }

      // Rising sparks
      for (const m of motes) {
        const y = ((m.y - time * m.speed) % 1 + 1) % 1;
        const x = m.x + Math.sin(time * 0.6 + m.drift) * 0.015;
        const fade = Math.sin(y * Math.PI);
        ctx.fillStyle = `rgba(255, 140, 80, ${m.a * fade})`;
        ctx.beginPath();
        ctx.arc(x * width, y * height, m.r, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalCompositeOperation = "source-over";
    };

    const loop = t => {
      raf = requestAnimationFrame(loop);
      if (!visible || document.hidden || t - last < 33) return; // ~30 fps
      last = t;
      draw(t);
    };

    resize();
    const ro = new ResizeObserver(() => { resize(); if (reduceMotion) draw(4000); });
    ro.observe(canvas);
    const io = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; });
    io.observe(canvas);
    if (reduceMotion) draw(4000);
    else raf = requestAnimationFrame(loop);

    return () => { cancelAnimationFrame(raf); ro.disconnect(); io.disconnect(); };
  }, [tendrils, sparks]);

  return <canvas ref={canvasRef} className={`ember-canvas ${className}`} aria-hidden="true" />;
}
