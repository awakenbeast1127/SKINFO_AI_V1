/**
 * Skinfo AI — Black-Hole Hero Controller
 *
 * Orchestrates:
 * - Custom WebGL2/WebGL1 rendering (Pass 1: geodesic raymarcher, Pass 2: 3D particles)
 * - Canvas-replacement fallback to Canvas 2D when WebGL fails or context loss is unrecovered
 * - WebGL context-loss / restoration lifecycle
 * - Frame-time-based adaptive resolution scaling
 * - Smooth cursor-driven perspective, lensing, and particle response (bound to .hero)
 * - prefers-reduced-motion, IntersectionObserver, Page Visibility API, and ResizeObserver
 */

import {
  AdaptiveScaleGovernor,
  CONTEXT_LOSS_RECOVERY_MS,
  REDUCED_MOTION_STATIC_TIME,
  clamp,
  computeBufferDimensions,
  computeHeroFraming,
  createCursorState,
  selectQualityPreset,
  stepCursorState,
} from './config.js';
import { createFallback2DRenderer } from './fallback-2d.js';
import {
  createFullscreenTriangleBuffer,
  createNoiseTexture,
  createParticleBuffer,
  createProgram,
  createWebGLContext,
  disposeWebGLResources,
  inspectRendererInfo,
} from './gl-utils.js';
import { NOISE_TEXTURE_SIZE, generateNoiseTextureData } from './noise-texture.js';
import {
  FULLSCREEN_VERTEX_SHADER,
  PARTICLES_FRAGMENT_SHADER,
  PARTICLES_VERTEX_SHADER,
  buildBlackHoleFragmentShader,
} from './shaders.js';

/**
 * Replaces a canvas element that may already be permanently bound to a WebGL context
 * with a fresh, untainted <canvas> so Canvas 2D getContext('2d') always succeeds.
 */
export function replaceCanvasForFallback(oldCanvas, doc = document) {
  const fresh = doc.createElement('canvas');
  fresh.className = oldCanvas.className;
  if (oldCanvas.hasAttribute && oldCanvas.hasAttribute('aria-hidden')) {
    fresh.setAttribute('aria-hidden', oldCanvas.getAttribute('aria-hidden'));
  }
  if (typeof oldCanvas.replaceWith === 'function') {
    oldCanvas.replaceWith(fresh);
  } else if (oldCanvas.parentNode) {
    oldCanvas.parentNode.replaceChild(fresh, oldCanvas);
  }
  return fresh;
}

export function initBlackHoleHero(initialCanvas, options = {}) {
  if (!initialCanvas) return null;

  const doc = options.document || (typeof document !== 'undefined' ? document : null);
  const win = options.window || (typeof window !== 'undefined' ? window : null);
  const nav = options.navigator || (typeof navigator !== 'undefined' ? navigator : {});
  const allowSoftwareRenderer = Boolean(options.allowSoftwareRenderer);
  const recoveryTimeoutMs = typeof options.recoveryTimeoutMs === 'number'
    ? options.recoveryTimeoutMs
    : CONTEXT_LOSS_RECOVERY_MS;

  const visualContainer = initialCanvas.closest ? initialCanvas.closest('.hero-visual') : null;
  const heroSection = initialCanvas.closest ? initialCanvas.closest('.hero') : visualContainer;

  const reducedMotionQuery = win && typeof win.matchMedia === 'function'
    ? win.matchMedia('(prefers-reduced-motion: reduce)')
    : null;
  const finePointerQuery = win && typeof win.matchMedia === 'function'
    ? win.matchMedia('(hover: hover) and (pointer: fine)')
    : null;

  let reducedMotion = reducedMotionQuery ? reducedMotionQuery.matches : false;
  let isFinePointer = finePointerQuery ? finePointerQuery.matches : true;

  let activeCanvas = initialCanvas;
  let mode = 'initializing'; // 'webgl2' | 'webgl' | 'context-lost' | 'fallback-2d' | 'destroyed'
  let gl = null;
  let glVersion = null;
  let resources = null;
  let fallbackRenderer = null;
  let rendererName = '';
  let compileMs = 0;

  let cssWidth = 0;
  let cssHeight = 0;
  let bufferWidth = 0;
  let bufferHeight = 0;
  let effectiveRatio = 1;

  let rafId = null;
  let isHeroVisible = true;
  let isDocHidden = doc ? Boolean(doc.hidden) : false;
  let isManuallyPaused = false;
  let recoveryTimer = null;

  let simTime = 0;
  let lastFrameTimestamp = 0;
  let lastRenderTimestamp = 0;
  let highRefreshDetected = false;
  let shortIntervalStreak = 0;

  const cursorState = createCursorState();
  const cursorTarget = { x: 0, y: 0, inside: false };

  const initialRect = (visualContainer || activeCanvas).getBoundingClientRect
    ? (visualContainer || activeCanvas).getBoundingClientRect()
    : { width: 1280, height: 680 };

  const preset = options.preset || selectQualityPreset({
    isCoarsePointer: !isFinePointer,
    viewportWidth: win ? win.innerWidth : initialRect.width,
    hardwareConcurrency: nav.hardwareConcurrency,
    deviceMemory: nav.deviceMemory,
  });

  const governor = new AdaptiveScaleGovernor(preset, {
    devicePixelRatio: win ? win.devicePixelRatio || 1 : 1,
    isDesktop: isFinePointer && (win ? win.innerWidth >= 960 : true),
  });

  // Lazily cached procedural noise bytes so context restoration does not recompute them.
  let cachedNoiseData = null;

  function getNoiseData() {
    if (!cachedNoiseData) {
      cachedNoiseData = generateNoiseTextureData(NOISE_TEXTURE_SIZE);
    }
    return cachedNoiseData;
  }

  function clearRecoveryTimer() {
    if (recoveryTimer !== null) {
      clearTimeout(recoveryTimer);
      recoveryTimer = null;
    }
  }

  function stopLoop() {
    if (rafId !== null && win && typeof win.cancelAnimationFrame === 'function') {
      win.cancelAnimationFrame(rafId);
      rafId = null;
    }
    lastFrameTimestamp = 0;
  }

  function measureContainer() {
    const targetEl = visualContainer || activeCanvas;
    const rect = targetEl && typeof targetEl.getBoundingClientRect === 'function'
      ? targetEl.getBoundingClientRect()
      : { width: 1280, height: 680 };
    cssWidth = Math.max(0, Math.round(rect.width));
    cssHeight = Math.max(0, Math.round(rect.height));
  }

  function applyCanvasSizing() {
    measureContainer();
    if (!cssWidth || !cssHeight) return false;

    const dpr = win ? win.devicePixelRatio || 1 : 1;

    if (mode === 'fallback-2d' && fallbackRenderer) {
      fallbackRenderer.resize(cssWidth, cssHeight, dpr);
      const sz = fallbackRenderer.getBufferSize();
      bufferWidth = sz.width;
      bufferHeight = sz.height;
      effectiveRatio = sz.effectiveRatio;
      return true;
    }

    if (gl && (mode === 'webgl2' || mode === 'webgl')) {
      const dims = computeBufferDimensions(cssWidth, cssHeight, governor.scale, dpr, preset);
      if (activeCanvas.width !== dims.width || activeCanvas.height !== dims.height) {
        activeCanvas.width = dims.width;
        activeCanvas.height = dims.height;
      }
      bufferWidth = dims.width;
      bufferHeight = dims.height;
      effectiveRatio = dims.effectiveRatio;
      gl.viewport(0, 0, bufferWidth, bufferHeight);
      return true;
    }

    return false;
  }

  function buildWebGLResources(context) {
    const bhFrag = buildBlackHoleFragmentShader({
      maxSteps: preset.maxSteps,
      diskOctaves: preset.diskOctaves,
    });

    const bhResult = createProgram(context, FULLSCREEN_VERTEX_SHADER, bhFrag);
    if (!bhResult.ok) {
      return { ok: false, error: bhResult.error };
    }

    const ptResult = createProgram(context, PARTICLES_VERTEX_SHADER, PARTICLES_FRAGMENT_SHADER);
    if (!ptResult.ok) {
      context.deleteProgram(bhResult.program);
      return { ok: false, error: ptResult.error };
    }

    compileMs = Number((bhResult.compileMs + ptResult.compileMs).toFixed(2));

    const fullscreenBuffer = createFullscreenTriangleBuffer(context);
    const particles = createParticleBuffer(context, preset.particleCount);
    const noiseTexture = createNoiseTexture(context, getNoiseData(), NOISE_TEXTURE_SIZE);

    const bhProgram = bhResult.program;
    const particleProgram = ptResult.program;

    const bhLocations = {
      aPosition: context.getAttribLocation(bhProgram, 'aPosition'),
      uResolution: context.getUniformLocation(bhProgram, 'uResolution'),
      uTime: context.getUniformLocation(bhProgram, 'uTime'),
      uCenterOffset: context.getUniformLocation(bhProgram, 'uCenterOffset'),
      uViewScale: context.getUniformLocation(bhProgram, 'uViewScale'),
      uCameraDist: context.getUniformLocation(bhProgram, 'uCameraDist'),
      uCursor: context.getUniformLocation(bhProgram, 'uCursor'),
      uCursorVel: context.getUniformLocation(bhProgram, 'uCursorVel'),
      uCursorActive: context.getUniformLocation(bhProgram, 'uCursorActive'),
      uNoiseTex: context.getUniformLocation(bhProgram, 'uNoiseTex'),
    };

    const ptLocations = {
      aOrbit: context.getAttribLocation(particleProgram, 'aOrbit'),
      aStyle: context.getAttribLocation(particleProgram, 'aStyle'),
      uResolution: context.getUniformLocation(particleProgram, 'uResolution'),
      uTime: context.getUniformLocation(particleProgram, 'uTime'),
      uCenterOffset: context.getUniformLocation(particleProgram, 'uCenterOffset'),
      uViewScale: context.getUniformLocation(particleProgram, 'uViewScale'),
      uCameraDist: context.getUniformLocation(particleProgram, 'uCameraDist'),
      uCursor: context.getUniformLocation(particleProgram, 'uCursor'),
      uCursorActive: context.getUniformLocation(particleProgram, 'uCursorActive'),
      uPixelRatio: context.getUniformLocation(particleProgram, 'uPixelRatio'),
    };

    return {
      ok: true,
      resources: {
        bhProgram,
        particleProgram,
        fullscreenBuffer,
        particleBuffer: particles.buffer,
        particleCount: particles.count,
        particleStride: particles.strideBytes,
        noiseTexture,
        bhLocations,
        ptLocations,
      },
    };
  }

  function renderWebGLFrame(timeSeconds) {
    if (!gl || !resources || !bufferWidth || !bufferHeight) return;
    if (typeof gl.isContextLost === 'function' && gl.isContextLost()) return;

    const framing = computeHeroFraming(cssWidth, cssHeight);
    const wrappedTime = timeSeconds % 628.3185;
    const cx = reducedMotion ? 0 : cursorState.x;
    const cy = reducedMotion ? 0 : cursorState.y;
    const cvx = reducedMotion ? 0 : cursorState.vx;
    const cvy = reducedMotion ? 0 : cursorState.vy;
    const cActive = reducedMotion ? 0 : cursorState.active;

    // Pass 1: Physically inspired black-hole geodesic raymarcher
    gl.disable(gl.BLEND);
    gl.useProgram(resources.bhProgram);

    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, resources.noiseTexture);
    gl.uniform1i(resources.bhLocations.uNoiseTex, 0);

    gl.uniform2f(resources.bhLocations.uResolution, bufferWidth, bufferHeight);
    gl.uniform1f(resources.bhLocations.uTime, wrappedTime);
    gl.uniform2f(resources.bhLocations.uCenterOffset, framing.centerX, framing.centerY);
    gl.uniform1f(resources.bhLocations.uViewScale, framing.viewScale);
    gl.uniform1f(resources.bhLocations.uCameraDist, framing.cameraDistance);
    gl.uniform2f(resources.bhLocations.uCursor, cx, cy);
    gl.uniform2f(resources.bhLocations.uCursorVel, cvx, cvy);
    gl.uniform1f(resources.bhLocations.uCursorActive, cActive);

    gl.bindBuffer(gl.ARRAY_BUFFER, resources.fullscreenBuffer);
    gl.enableVertexAttribArray(resources.bhLocations.aPosition);
    gl.vertexAttribPointer(resources.bhLocations.aPosition, 2, gl.FLOAT, false, 0, 0);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    gl.disableVertexAttribArray(resources.bhLocations.aPosition);

    // Pass 2: Additive 3D orbiting particles occluded by the event horizon
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
    gl.useProgram(resources.particleProgram);

    gl.uniform2f(resources.ptLocations.uResolution, bufferWidth, bufferHeight);
    gl.uniform1f(resources.ptLocations.uTime, wrappedTime);
    gl.uniform2f(resources.ptLocations.uCenterOffset, framing.centerX, framing.centerY);
    gl.uniform1f(resources.ptLocations.uViewScale, framing.viewScale);
    gl.uniform1f(resources.ptLocations.uCameraDist, framing.cameraDistance);
    gl.uniform2f(resources.ptLocations.uCursor, cx, cy);
    gl.uniform1f(resources.ptLocations.uCursorActive, cActive);
    gl.uniform1f(resources.ptLocations.uPixelRatio, Math.max(0.75, effectiveRatio));

    gl.bindBuffer(gl.ARRAY_BUFFER, resources.particleBuffer);
    if (resources.ptLocations.aOrbit >= 0) {
      gl.enableVertexAttribArray(resources.ptLocations.aOrbit);
      gl.vertexAttribPointer(
        resources.ptLocations.aOrbit,
        4,
        gl.FLOAT,
        false,
        resources.particleStride,
        0
      );
    }
    if (resources.ptLocations.aStyle >= 0) {
      gl.enableVertexAttribArray(resources.ptLocations.aStyle);
      gl.vertexAttribPointer(
        resources.ptLocations.aStyle,
        3,
        gl.FLOAT,
        false,
        resources.particleStride,
        16
      );
    }

    gl.drawArrays(gl.POINTS, 0, resources.particleCount);

    if (resources.ptLocations.aOrbit >= 0) {
      gl.disableVertexAttribArray(resources.ptLocations.aOrbit);
    }
    if (resources.ptLocations.aStyle >= 0) {
      gl.disableVertexAttribArray(resources.ptLocations.aStyle);
    }
    gl.disable(gl.BLEND);
  }

  function renderSingleFrame(timeSeconds) {
    if (mode === 'destroyed' || mode === 'context-lost') return;

    if (!bufferWidth || !bufferHeight) {
      applyCanvasSizing();
    }

    if (mode === 'fallback-2d' && fallbackRenderer) {
      fallbackRenderer.render(timeSeconds, reducedMotion ? null : cursorState);
      return;
    }

    if (mode === 'webgl2' || mode === 'webgl') {
      renderWebGLFrame(timeSeconds);
    }
  }

  function shouldAnimate() {
    return (
      mode !== 'destroyed' &&
      mode !== 'context-lost' &&
      !reducedMotion &&
      isHeroVisible &&
      !isDocHidden &&
      !isManuallyPaused
    );
  }

  function tick(timestamp) {
    rafId = null;
    if (!shouldAnimate()) return;

    if (lastFrameTimestamp === 0) {
      lastFrameTimestamp = timestamp;
      lastRenderTimestamp = timestamp;
    }

    const rawDeltaMs = timestamp - lastFrameTimestamp;
    lastFrameTimestamp = timestamp;

    // Detect >= 110Hz displays and gently pace to ~60fps to avoid doubling GPU load.
    if (rawDeltaMs > 0 && rawDeltaMs < 10.5) {
      shortIntervalStreak += 1;
      if (shortIntervalStreak >= 8) {
        highRefreshDetected = true;
      }
    } else if (rawDeltaMs > 12.5) {
      shortIntervalStreak = 0;
    }

    if (highRefreshDetected && timestamp - lastRenderTimestamp < 15.2) {
      rafId = win.requestAnimationFrame(tick);
      return;
    }

    const renderDeltaMs = timestamp - lastRenderTimestamp;
    lastRenderTimestamp = timestamp;

    const dtSeconds = clamp((renderDeltaMs > 0 ? renderDeltaMs : 16.67) / 1000, 0, 0.05);
    simTime += dtSeconds;

    stepCursorState(cursorState, cursorTarget, dtSeconds);
    renderSingleFrame(simTime);

    if (mode === 'webgl2' || mode === 'webgl') {
      const adj = governor.recordFrame(renderDeltaMs, timestamp);
      if (adj.changed) {
        applyCanvasSizing();
      }
    }

    rafId = win.requestAnimationFrame(tick);
  }

  function startLoop() {
    if (!shouldAnimate() || rafId !== null) return;
    if (!win || typeof win.requestAnimationFrame !== 'function') return;
    lastFrameTimestamp = 0;
    rafId = win.requestAnimationFrame(tick);
  }

  function detachContextListeners(canvasEl) {
    if (!canvasEl || typeof canvasEl.removeEventListener !== 'function') return;
    canvasEl.removeEventListener('webglcontextlost', handleContextLost);
    canvasEl.removeEventListener('webglcontextrestored', handleContextRestored);
  }

  function activateFallback2D({ needsCanvasSwap }) {
    clearRecoveryTimer();
    stopLoop();

    if (gl) {
      detachContextListeners(activeCanvas);
      disposeWebGLResources(gl, resources);
      resources = null;
      // Release GPU backing store cleanly before detaching.
      try {
        const loseExt = gl.getExtension && gl.getExtension('WEBGL_lose_context');
        if (loseExt && !(typeof gl.isContextLost === 'function' && gl.isContextLost())) {
          loseExt.loseContext();
        }
      } catch {
        // Ignore cleanup errors.
      }
      gl = null;
      glVersion = null;
    }

    if (needsCanvasSwap && doc) {
      activeCanvas = replaceCanvasForFallback(activeCanvas, doc);
    }

    fallbackRenderer = createFallback2DRenderer(activeCanvas);
    if (!fallbackRenderer && !needsCanvasSwap && doc) {
      activeCanvas = replaceCanvasForFallback(activeCanvas, doc);
      fallbackRenderer = createFallback2DRenderer(activeCanvas);
    }
    if (!fallbackRenderer) {
      mode = 'fallback-2d';
      return;
    }

    mode = 'fallback-2d';
    applyCanvasSizing();
    renderSingleFrame(reducedMotion ? REDUCED_MOTION_STATIC_TIME : simTime);
    if (shouldAnimate()) {
      startLoop();
    }
  }

  function scheduleContextRecoveryTimeout() {
    clearRecoveryTimer();
    if (isDocHidden) return; // Defer failover while tab is hidden.

    recoveryTimer = setTimeout(() => {
      recoveryTimer = null;
      if (mode === 'context-lost') {
        activateFallback2D({ needsCanvasSwap: true });
      }
    }, recoveryTimeoutMs);
  }

  function handleContextLost(event) {
    if (event && typeof event.preventDefault === 'function') {
      event.preventDefault();
    }
    if (mode === 'destroyed' || mode === 'fallback-2d') return;

    mode = 'context-lost';
    stopLoop();
    resources = null;
    scheduleContextRecoveryTimeout();
  }

  function handleContextRestored() {
    if (mode === 'destroyed' || mode === 'fallback-2d' || !gl) return;
    clearRecoveryTimer();

    const rebuilt = buildWebGLResources(gl);
    if (!rebuilt.ok) {
      activateFallback2D({ needsCanvasSwap: true });
      return;
    }

    resources = rebuilt.resources;
    mode = glVersion || 'webgl';
    governor.resetWarmup(typeof performance !== 'undefined' ? performance.now() : 0);
    applyCanvasSizing();
    renderSingleFrame(reducedMotion ? REDUCED_MOTION_STATIC_TIME : simTime);

    if (shouldAnimate()) {
      startLoop();
    }
  }

  function initWebGL() {
    const ctxResult = createWebGLContext(activeCanvas);
    if (!ctxResult.gl) {
      // No WebGL context acquired, but swapping guarantees an untainted canvas even on quirky engines.
      activateFallback2D({ needsCanvasSwap: false });
      return;
    }

    gl = ctxResult.gl;
    glVersion = ctxResult.version;

    const info = inspectRendererInfo(gl);
    rendererName = info.renderer;

    if (info.isSoftware && !allowSoftwareRenderer) {
      activateFallback2D({ needsCanvasSwap: true });
      return;
    }

    const built = buildWebGLResources(gl);
    if (!built.ok) {
      activateFallback2D({ needsCanvasSwap: true });
      return;
    }

    resources = built.resources;
    mode = glVersion;

    if (typeof activeCanvas.addEventListener === 'function') {
      activeCanvas.addEventListener('webglcontextlost', handleContextLost, false);
      activeCanvas.addEventListener('webglcontextrestored', handleContextRestored, false);
    }

    applyCanvasSizing();
    renderSingleFrame(reducedMotion ? REDUCED_MOTION_STATIC_TIME : simTime);

    if (shouldAnimate()) {
      startLoop();
    }
  }

  // --- Pointer interaction (attached to .hero so .hero-visual stays pointer-events: none) ---
  function handlePointerMove(event) {
    if (!isFinePointer || reducedMotion || !heroSection) return;
    const rect = heroSection.getBoundingClientRect();
    if (!rect.width || !rect.height) return;

    cursorTarget.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
    // Flip Y to match WebGL UV coordinates (bottom = -1, top = +1)
    cursorTarget.y = 1 - ((event.clientY - rect.top) / rect.height) * 2;
    cursorTarget.inside = true;
  }

  function handlePointerLeave() {
    cursorTarget.inside = false;
  }

  if (heroSection && typeof heroSection.addEventListener === 'function') {
    heroSection.addEventListener('pointermove', handlePointerMove, { passive: true });
    heroSection.addEventListener('pointerleave', handlePointerLeave, { passive: true });
    heroSection.addEventListener('pointercancel', handlePointerLeave, { passive: true });
  }

  // --- Visibility, Resize, and Reduced Motion lifecycle ---
  let intersectionObserver = null;
  if (win && 'IntersectionObserver' in win && (heroSection || visualContainer)) {
    intersectionObserver = new win.IntersectionObserver(
      (entries) => {
        const entry = entries[0];
        if (!entry) return;
        isHeroVisible = entry.isIntersecting;
        if (isHeroVisible) {
          startLoop();
        } else {
          stopLoop();
        }
      },
      { threshold: 0.01 }
    );
    intersectionObserver.observe(heroSection || visualContainer);
  }

  function handleVisibilityChange() {
    isDocHidden = doc ? Boolean(doc.hidden) : false;
    if (isDocHidden) {
      stopLoop();
      clearRecoveryTimer();
    } else if (mode === 'context-lost') {
      scheduleContextRecoveryTimeout();
    } else {
      startLoop();
    }
  }

  if (doc && typeof doc.addEventListener === 'function') {
    doc.addEventListener('visibilitychange', handleVisibilityChange);
  }

  let resizeRaf = null;
  function handleResize() {
    if (mode === 'destroyed') return;
    if (resizeRaf !== null) return;
    const runResize = () => {
      resizeRaf = null;
      if (mode === 'destroyed') return;
      applyCanvasSizing();
      if (reducedMotion || !shouldAnimate()) {
        renderSingleFrame(reducedMotion ? REDUCED_MOTION_STATIC_TIME : simTime);
      }
    };
    if (win && typeof win.requestAnimationFrame === 'function') {
      resizeRaf = win.requestAnimationFrame(runResize);
    } else {
      runResize();
    }
  }

  let resizeObserver = null;
  if (win && 'ResizeObserver' in win && (visualContainer || heroSection)) {
    resizeObserver = new win.ResizeObserver(handleResize);
    resizeObserver.observe(visualContainer || heroSection);
  } else if (win && typeof win.addEventListener === 'function') {
    win.addEventListener('resize', handleResize, { passive: true });
  }

  function handleReducedMotionChange(event) {
    reducedMotion = Boolean(event.matches);
    if (reducedMotion) {
      stopLoop();
      cursorTarget.inside = false;
      cursorState.x = 0;
      cursorState.y = 0;
      cursorState.vx = 0;
      cursorState.vy = 0;
      cursorState.active = 0;
      renderSingleFrame(REDUCED_MOTION_STATIC_TIME);
    } else {
      startLoop();
    }
  }

  function handleFinePointerChange(event) {
    isFinePointer = Boolean(event.matches);
    if (!isFinePointer) {
      cursorTarget.inside = false;
    }
  }

  if (reducedMotionQuery && typeof reducedMotionQuery.addEventListener === 'function') {
    reducedMotionQuery.addEventListener('change', handleReducedMotionChange);
  }
  if (finePointerQuery && typeof finePointerQuery.addEventListener === 'function') {
    finePointerQuery.addEventListener('change', handleFinePointerChange);
  }

  // Boot renderer
  initWebGL();

  const controller = {
    getMode: () => mode,
    getCanvas: () => activeCanvas,
    getContext: () => gl,
    pause: () => {
      isManuallyPaused = true;
      stopLoop();
    },
    resume: () => {
      isManuallyPaused = false;
      startLoop();
    },
    getMetrics: () => {
      const stats = governor.getStats();
      return {
        mode,
        preset: preset.id,
        renderer: rendererName,
        cssWidth,
        cssHeight,
        bufferWidth,
        bufferHeight,
        renderScale: stats.scale,
        effectiveRatio: Number(effectiveRatio.toFixed(3)),
        avgFrameMs: stats.avgFrameMs,
        p95FrameMs: stats.p95FrameMs,
        compileMs,
        scaleAdjustments: stats.adjustments,
        reducedMotion,
        paused: rafId === null,
      };
    },
    destroy: () => {
      if (mode === 'destroyed') return;
      mode = 'destroyed';
      clearRecoveryTimer();
      stopLoop();

      if (resizeRaf !== null && win && typeof win.cancelAnimationFrame === 'function') {
        win.cancelAnimationFrame(resizeRaf);
        resizeRaf = null;
      }

      if (heroSection && typeof heroSection.removeEventListener === 'function') {
        heroSection.removeEventListener('pointermove', handlePointerMove);
        heroSection.removeEventListener('pointerleave', handlePointerLeave);
        heroSection.removeEventListener('pointercancel', handlePointerLeave);
      }

      if (intersectionObserver) {
        intersectionObserver.disconnect();
        intersectionObserver = null;
      }

      if (resizeObserver) {
        resizeObserver.disconnect();
        resizeObserver = null;
      } else if (win && typeof win.removeEventListener === 'function') {
        win.removeEventListener('resize', handleResize);
      }

      if (doc && typeof doc.removeEventListener === 'function') {
        doc.removeEventListener('visibilitychange', handleVisibilityChange);
      }

      if (reducedMotionQuery && typeof reducedMotionQuery.removeEventListener === 'function') {
        reducedMotionQuery.removeEventListener('change', handleReducedMotionChange);
      }

      if (finePointerQuery && typeof finePointerQuery.removeEventListener === 'function') {
        finePointerQuery.removeEventListener('change', handleFinePointerChange);
      }

      detachContextListeners(activeCanvas);
      disposeWebGLResources(gl, resources);
      resources = null;
      gl = null;

      if (fallbackRenderer) {
        fallbackRenderer.destroy();
        fallbackRenderer = null;
      }
    },
  };

  return controller;
}
