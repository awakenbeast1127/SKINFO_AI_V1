/**
 * Graceful Canvas 2D fallback renderer for environments where WebGL is unavailable,
 * shader compilation fails, software WebGL is avoided, or context loss cannot recover.
 *
 * Always initialized on a fresh, untainted 2D <canvas> element.
 */

import { computeHeroFraming } from './config.js';

function createDeterministicRng(seed) {
  let s = seed >>> 0;
  return () => {
    s = (Math.imul(1664525, s) + 1013904223) >>> 0;
    return s / 4294967296;
  };
}

export function createFallback2DRenderer(canvas) {
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;

  const rand = createDeterministicRng(90210);
  const stars = Array.from({ length: 85 }, () => ({
    u: rand(),
    v: rand(),
    r: 0.5 + rand() * 1.15,
    alpha: 0.16 + rand() * 0.55,
    warm: rand() > 0.78,
  }));

  const orbiters = Array.from({ length: 36 }, () => ({
    angle: rand() * Math.PI * 2,
    orbit: 1.35 + rand() * 1.65,
    speed: 0.12 + rand() * 0.18,
    size: 0.9 + rand() * 1.4,
    gold: rand() > 0.76,
    phase: rand() * Math.PI * 2,
  }));

  let width = 1;
  let height = 1;
  let dpr = 1;

  function resize(cssWidth, cssHeight, devicePixelRatio = 1) {
    width = Math.max(1, cssWidth || 1);
    height = Math.max(1, cssHeight || 1);
    dpr = Math.min(Math.max(devicePixelRatio || 1, 1), 1.5);

    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  function render(timeSeconds, cursor) {
    if (!width || !height) return;

    const framing = computeHeroFraming(width, height);
    const tiltX = (cursor?.x || 0) * (cursor?.active || 0) * 14;
    const tiltY = (cursor?.y || 0) * (cursor?.active || 0) * -10;
    const cx = width * framing.centerX + tiltX * 0.35;
    const cy = height * (1 - framing.centerY) + tiltY * 0.35;
    const baseR = Math.min(width, height) * (framing.desktopBlend > 0.5 ? 0.175 : 0.155);

    // 1. Deep space backdrop
    const bgGrad = ctx.createRadialGradient(cx, cy, baseR * 0.4, cx, cy, Math.max(width, height) * 0.85);
    bgGrad.addColorStop(0, '#0c1c3e');
    bgGrad.addColorStop(0.38, '#081024');
    bgGrad.addColorStop(1, '#060a16');
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, width, height);

    // 2. Subtle starfield with gentle lensing push away from horizon
    for (let i = 0; i < stars.length; i += 1) {
      const s = stars[i];
      let sx = s.u * width;
      let sy = s.v * height;
      const dx = sx - cx;
      const dy = sy - cy;
      const dist = Math.hypot(dx, dy);
      if (dist < baseR * 1.15) continue;
      if (dist < baseR * 3.2 && dist > 0.01) {
        const push = (1 - dist / (baseR * 3.2)) * baseR * 0.22;
        sx += (dx / dist) * push;
        sy += (dy / dist) * push;
      }
      ctx.fillStyle = s.warm
        ? `rgba(244, 212, 148, ${s.alpha})`
        : `rgba(195, 224, 255, ${s.alpha})`;
      ctx.beginPath();
      ctx.arc(sx, sy, s.r, 0, Math.PI * 2);
      ctx.fill();
    }

    // 3. Lensed upper & lower arched back-disk glow
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(-0.16 + (cursor?.x || 0) * (cursor?.active || 0) * 0.03);

    const archGrad = ctx.createRadialGradient(baseR * 0.22, -baseR * 0.15, baseR * 0.72, 0, 0, baseR * 2.15);
    archGrad.addColorStop(0, 'rgba(6, 10, 22, 0)');
    archGrad.addColorStop(0.46, 'rgba(130, 198, 255, 0.42)');
    archGrad.addColorStop(0.62, 'rgba(72, 142, 240, 0.20)');
    archGrad.addColorStop(0.78, 'rgba(244, 197, 106, 0.09)');
    archGrad.addColorStop(1, 'rgba(10, 20, 46, 0)');
    ctx.fillStyle = archGrad;
    ctx.beginPath();
    ctx.arc(0, 0, baseR * 2.15, 0, Math.PI * 2);
    ctx.fill();

    // 4. Asymmetrical tilted accretion disk (brighter blue-white right, softer warm-gold left)
    ctx.save();
    const tiltRatio = 0.27 + (cursor?.y || 0) * (cursor?.active || 0) * 0.03;
    ctx.scale(1, tiltRatio);

    const diskGrad = ctx.createRadialGradient(baseR * 0.55, 0, baseR * 0.65, 0, 0, baseR * 3.4);
    diskGrad.addColorStop(0, 'rgba(220, 242, 255, 0)');
    diskGrad.addColorStop(0.28, 'rgba(205, 234, 255, 0.78)');
    diskGrad.addColorStop(0.46, 'rgba(101, 169, 255, 0.52)');
    diskGrad.addColorStop(0.68, 'rgba(244, 197, 106, 0.22)');
    diskGrad.addColorStop(1, 'rgba(14, 30, 68, 0)');

    ctx.fillStyle = diskGrad;
    ctx.beginPath();
    ctx.arc(0, 0, baseR * 3.4, 0, Math.PI * 2);
    ctx.fill();

    // Soft layered inner plasma glow (avoids crisp geometric strokes)
    const spin = timeSeconds * 0.14;
    const innerGlow = ctx.createRadialGradient(
      baseR * 0.45 + Math.cos(spin) * baseR * 0.08,
      Math.sin(spin) * baseR * 0.06,
      baseR * 0.85,
      0,
      0,
      baseR * 2.25
    );
    innerGlow.addColorStop(0, 'rgba(220, 242, 255, 0)');
    innerGlow.addColorStop(0.35, 'rgba(228, 244, 255, 0.45)');
    innerGlow.addColorStop(0.58, 'rgba(101, 169, 255, 0.28)');
    innerGlow.addColorStop(0.76, 'rgba(244, 197, 106, 0.22)');
    innerGlow.addColorStop(1, 'rgba(14, 30, 68, 0)');
    ctx.fillStyle = innerGlow;
    ctx.beginPath();
    ctx.arc(0, 0, baseR * 2.25, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();

    // 5. Event horizon core & subtle photon ring
    ctx.fillStyle = '#010207';
    ctx.beginPath();
    ctx.arc(0, 0, baseR * 0.96, 0, Math.PI * 2);
    ctx.fill();

    const rimGrad = ctx.createRadialGradient(baseR * 0.18, 0, baseR * 0.91, 0, 0, baseR * 1.12);
    rimGrad.addColorStop(0, 'rgba(1, 2, 7, 0)');
    rimGrad.addColorStop(0.45, 'rgba(162, 214, 255, 0.65)');
    rimGrad.addColorStop(0.7, 'rgba(244, 197, 106, 0.22)');
    rimGrad.addColorStop(1, 'rgba(65, 130, 240, 0)');
    ctx.fillStyle = rimGrad;
    ctx.beginPath();
    ctx.arc(0, 0, baseR * 1.12, 0, Math.PI * 2);
    ctx.fill();

    // 6. Subtle orbiting dust sparks
    for (let i = 0; i < orbiters.length; i += 1) {
      const p = orbiters[i];
      const ang = p.angle + timeSeconds * p.speed;
      const ox = Math.cos(ang) * baseR * p.orbit;
      const oy = Math.sin(ang) * baseR * p.orbit * 0.31;
      // Hide behind event horizon when on far arc
      if (Math.sin(ang) < 0 && Math.hypot(ox, oy) < baseR * 1.02) continue;

      const alpha = 0.28 + 0.3 * (0.5 + 0.5 * Math.sin(timeSeconds * 0.9 + p.phase));
      ctx.fillStyle = p.gold
        ? `rgba(244, 197, 106, ${alpha})`
        : `rgba(176, 218, 255, ${alpha})`;
      ctx.beginPath();
      ctx.arc(ox, oy, p.size, 0, Math.PI * 2);
      ctx.fill();
    }

    ctx.restore();
  }

  return {
    resize,
    render,
    getBufferSize: () => ({ width: canvas.width, height: canvas.height, effectiveRatio: dpr }),
    destroy: () => {},
  };
}
