/**
 * Configuration, conservative GPU presets, responsive framing,
 * cursor damping, and frame-time-based adaptive resolution governor
 * for the Skinfo AI black-hole hero visualization.
 */

export const PALETTE = Object.freeze({
  bgHex: '#070b18',
  voidHex: '#010207',
  blueHex: '#65a9ff',
  goldHex: '#f4c56a',
});

export const QUALITY_PRESETS = Object.freeze({
  standard: Object.freeze({
    id: 'standard',
    maxSteps: 38,
    diskOctaves: 2,
    particleCount: 72,
    initialScale: 0.78,
    minScale: 0.5,
    maxScale: 1.0,
    maxPixels: 620_000,
  }),
  balanced: Object.freeze({
    id: 'balanced',
    maxSteps: 32,
    diskOctaves: 2,
    particleCount: 52,
    initialScale: 0.7,
    minScale: 0.45,
    maxScale: 0.9,
    maxPixels: 450_000,
  }),
  mobile: Object.freeze({
    id: 'mobile',
    maxSteps: 28,
    diskOctaves: 2,
    particleCount: 38,
    initialScale: 0.65,
    minScale: 0.45,
    maxScale: 0.8,
    maxPixels: 300_000,
  }),
});

export const CONTEXT_LOSS_RECOVERY_MS = 2500;
export const REDUCED_MOTION_STATIC_TIME = 14.2;

export function clamp(value, min, max) {
  return Math.max(min, Math.min(max, value));
}

export function smoothstep(edge0, edge1, x) {
  const t = clamp((x - edge0) / (edge1 - edge0), 0, 1);
  return t * t * (3 - 2 * t);
}

/**
 * Selects a conservative starting quality tier.
 * Assumes desktop visitors may be on integrated GPUs and relies on
 * frame-time-based adaptive scaling rather than aggressive initial DPR.
 */
export function selectQualityPreset({
  isCoarsePointer = false,
  viewportWidth = 1280,
  hardwareConcurrency = 8,
  deviceMemory = 8,
} = {}) {
  if (isCoarsePointer || viewportWidth <= 768) {
    return QUALITY_PRESETS.mobile;
  }

  if (
    (typeof hardwareConcurrency === 'number' && hardwareConcurrency > 0 && hardwareConcurrency <= 4) ||
    (typeof deviceMemory === 'number' && deviceMemory > 0 && deviceMemory <= 4) ||
    viewportWidth < 1024
  ) {
    return QUALITY_PRESETS.balanced;
  }

  return QUALITY_PRESETS.standard;
}

/**
 * Computes responsive focal composition for the black hole:
 * - Desktop (>= 960px): 66% horizontal focal position to balance left-aligned hero copy.
 * - Mobile (<= 640px): smoothly centered (50% horizontal, 48% vertical).
 * - Intermediate widths: smoothstep interpolation with zero abrupt jumps.
 */
export function computeHeroFraming(width, height) {
  const safeW = Math.max(1, width || 1);
  const safeH = Math.max(1, height || 1);
  const desktopBlend = smoothstep(640, 960, safeW);

  const centerX = 0.5 + 0.16 * desktopBlend; // 0.50 -> 0.66
  const centerY = 0.48 + 0.02 * desktopBlend; // 0.48 -> 0.50

  // Calibrated so the full circular shadow, upper/lower lensed arches, and sweeping
  // accretion disk frame cleanly across desktop, tablet, and narrow mobile viewports.
  const aspect = safeW / safeH;
  const narrowFactor = smoothstep(1.2, 0.5, aspect);
  const viewScale = 1.48 + 0.68 * narrowFactor;
  const cameraDistance = 15.8 + 1.4 * narrowFactor;

  return {
    centerX,
    centerY,
    aspect,
    viewScale,
    cameraDistance,
    desktopBlend,
  };
}

/**
 * Computes clamped internal framebuffer dimensions given CSS size,
 * adaptive scale factor, devicePixelRatio, and preset pixel budget.
 */
export function computeBufferDimensions(cssWidth, cssHeight, renderScale, devicePixelRatio, preset) {
  const safeW = Math.max(1, cssWidth || 1);
  const safeH = Math.max(1, cssHeight || 1);
  const safeDpr = clamp(devicePixelRatio || 1, 1, 2);

  // Never render above native display pixels; start conservatively at preset scale.
  const targetRatio = Math.min(safeDpr, clamp(renderScale, preset.minScale, preset.maxScale));
  let width = Math.max(64, Math.round(safeW * targetRatio));
  let height = Math.max(64, Math.round(safeH * targetRatio));

  const pixels = width * height;
  if (pixels > preset.maxPixels) {
    const downFactor = Math.sqrt(preset.maxPixels / pixels);
    width = Math.max(64, Math.round(width * downFactor));
    height = Math.max(64, Math.round(height * downFactor));
  }

  return {
    width,
    height,
    effectiveRatio: width / safeW,
  };
}

/**
 * Creates a fresh cursor interaction state.
 */
export function createCursorState() {
  return {
    x: 0,
    y: 0,
    vx: 0,
    vy: 0,
    active: 0,
  };
}

/**
 * Frame-rate-independent exponential smoothing for cursor interaction.
 * Smoothly returns to (0, 0) with active -> 0 when cursor leaves the hero.
 */
export function stepCursorState(state, target, dtSeconds) {
  const dt = clamp(dtSeconds || 0, 0, 0.05);
  const posAlpha = 1 - Math.exp(-5.5 * dt);
  const activeRate = target.inside ? 4.8 : 2.2;
  const activeAlpha = 1 - Math.exp(-activeRate * dt);

  const goalX = target.inside ? clamp(target.x, -1, 1) : 0;
  const goalY = target.inside ? clamp(target.y, -1, 1) : 0;
  const goalActive = target.inside ? 1 : 0;

  const prevX = state.x;
  const prevY = state.y;

  state.x += (goalX - state.x) * posAlpha;
  state.y += (goalY - state.y) * posAlpha;
  state.active += (goalActive - state.active) * activeAlpha;

  if (Math.abs(state.active) < 0.0005 && !target.inside) {
    state.active = 0;
  }

  const instantVx = dt > 0.0001 ? clamp((state.x - prevX) / dt, -2.5, 2.5) : 0;
  const instantVy = dt > 0.0001 ? clamp((state.y - prevY) / dt, -2.5, 2.5) : 0;
  const velAlpha = 1 - Math.exp(-7.0 * dt);

  state.vx += (instantVx - state.vx) * velAlpha;
  state.vy += (instantVy - state.vy) * velAlpha;

  return state;
}

/**
 * Frame-time-based adaptive resolution governor.
 * Monitors rolling render intervals and adjusts resolution scale conservatively
 * to sustain smooth frame pacing without oscillating.
 */
export class AdaptiveScaleGovernor {
  constructor(preset, { devicePixelRatio = 1, isDesktop = true } = {}) {
    this.preset = preset;
    this.devicePixelRatio = clamp(devicePixelRatio || 1, 1, 3);
    this.isDesktop = Boolean(isDesktop);

    this.scale = preset.initialScale;
    this.emaFrameMs = 16.67;
    this.samples = [];
    this.maxSamples = 90;

    this.warmupFrames = 24;
    this.frameCount = 0;
    this.slowStreak = 0;
    this.fastStreak = 0;
    this.lastAdjustAt = 0;
    this.adjustments = 0;
    this.upgrades = 0;
    this.maxUpgrades = 2;
  }

  resetWarmup(nowMs = 0) {
    this.frameCount = 0;
    this.slowStreak = 0;
    this.fastStreak = 0;
    this.lastAdjustAt = nowMs;
  }

  /**
   * Records an observed frame delta (ms) and returns { changed, scale }.
   * Ignores huge pauses (> 120ms) from tab switches or scroll resumes.
   */
  recordFrame(deltaMs, nowMs = 0) {
    if (!Number.isFinite(deltaMs) || deltaMs <= 0 || deltaMs > 120) {
      return { changed: false, scale: this.scale };
    }

    this.frameCount += 1;
    this.emaFrameMs = this.frameCount === 1
      ? deltaMs
      : this.emaFrameMs * 0.9 + deltaMs * 0.1;

    this.samples.push(deltaMs);
    if (this.samples.length > this.maxSamples) {
      this.samples.shift();
    }

    if (this.frameCount <= this.warmupFrames) {
      return { changed: false, scale: this.scale };
    }

    const sinceAdjust = nowMs - this.lastAdjustAt;

    if (this.emaFrameMs > 20.5) {
      this.slowStreak += 1;
      this.fastStreak = 0;
    } else if (this.emaFrameMs <= 14.5) {
      this.fastStreak += 1;
      this.slowStreak = 0;
    } else {
      this.slowStreak = Math.max(0, this.slowStreak - 1);
      this.fastStreak = 0;
    }

    // Fast downgrade path when sustained frame time exceeds budget.
    if (
      this.slowStreak >= 16 &&
      sinceAdjust >= 2000 &&
      this.scale > this.preset.minScale + 0.01
    ) {
      const next = clamp(Number((this.scale * 0.85).toFixed(3)), this.preset.minScale, this.preset.maxScale);
      if (next < this.scale) {
        this.scale = next;
        this.slowStreak = 0;
        this.fastStreak = 0;
        this.lastAdjustAt = nowMs;
        this.adjustments += 1;
        return { changed: true, scale: this.scale };
      }
    }

    // Cautious, bounded upgrade path only on desktops with sustained headroom.
    if (
      this.isDesktop &&
      this.devicePixelRatio >= 1.0 &&
      this.upgrades < this.maxUpgrades &&
      this.fastStreak >= 120 &&
      sinceAdjust >= 5000 &&
      this.scale < Math.min(this.preset.maxScale, this.devicePixelRatio) - 0.02
    ) {
      const ceiling = Math.min(this.preset.maxScale, this.devicePixelRatio);
      const next = clamp(Number((this.scale + 0.1).toFixed(3)), this.preset.minScale, ceiling);
      if (next > this.scale) {
        this.scale = next;
        this.fastStreak = 0;
        this.slowStreak = 0;
        this.lastAdjustAt = nowMs;
        this.adjustments += 1;
        this.upgrades += 1;
        return { changed: true, scale: this.scale };
      }
    }

    return { changed: false, scale: this.scale };
  }

  getStats() {
    if (this.samples.length === 0) {
      return {
        avgFrameMs: 0,
        p95FrameMs: 0,
        scale: this.scale,
        adjustments: this.adjustments,
      };
    }

    const sorted = [...this.samples].sort((a, b) => a - b);
    const p95Index = Math.min(sorted.length - 1, Math.floor(sorted.length * 0.95));
    const avg = this.samples.reduce((sum, v) => sum + v, 0) / this.samples.length;

    return {
      avgFrameMs: Number(avg.toFixed(2)),
      p95FrameMs: Number(sorted[p95Index].toFixed(2)),
      scale: this.scale,
      adjustments: this.adjustments,
    };
  }
}
