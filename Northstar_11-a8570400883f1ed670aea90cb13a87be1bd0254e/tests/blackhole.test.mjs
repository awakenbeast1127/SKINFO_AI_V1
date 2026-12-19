import assert from 'node:assert/strict';
import test from 'node:test';

import {
  AdaptiveScaleGovernor,
  QUALITY_PRESETS,
  computeBufferDimensions,
  computeHeroFraming,
  createCursorState,
  selectQualityPreset,
  stepCursorState,
} from '../js/blackhole/config.js';
import { NOISE_TEXTURE_SIZE, generateNoiseTextureData } from '../js/blackhole/noise-texture.js';
import {
  FULLSCREEN_VERTEX_SHADER,
  PARTICLES_FRAGMENT_SHADER,
  PARTICLES_VERTEX_SHADER,
  buildBlackHoleFragmentShader,
} from '../js/blackhole/shaders.js';
import { initBlackHoleHero } from '../js/blackhole/blackhole-hero.js';

function createMock2DContext() {
  const calls = [];
  const gradStub = { addColorStop: () => {} };
  return {
    calls,
    setTransform: (...args) => calls.push(['setTransform', args]),
    createRadialGradient: () => gradStub,
    fillRect: (...args) => calls.push(['fillRect', args]),
    beginPath: () => {},
    arc: () => {},
    fill: () => calls.push(['fill']),
    stroke: () => calls.push(['stroke']),
    save: () => {},
    restore: () => {},
    translate: () => {},
    rotate: () => {},
    scale: () => {},
    fillStyle: '',
    strokeStyle: '',
    lineWidth: 1,
  };
}

function createMockWebGLContext({
  compileOk = true,
  linkOk = true,
  renderer = 'ANGLE (Intel, Intel(R) Iris(R) Xe Graphics)',
  lost = false,
} = {}) {
  let isLost = lost;
  let programsCreated = 0;
  let drawCalls = 0;
  let loseContextCalled = false;

  const gl = {
    VERTEX_SHADER: 0x8b31,
    FRAGMENT_SHADER: 0x8b30,
    COMPILE_STATUS: 0x8b81,
    LINK_STATUS: 0x8b82,
    ARRAY_BUFFER: 0x8892,
    STATIC_DRAW: 0x88e4,
    TEXTURE_2D: 0x0de1,
    TEXTURE0: 0x84c0,
    RGBA: 0x1908,
    UNSIGNED_BYTE: 0x1401,
    TEXTURE_WRAP_S: 0x2802,
    TEXTURE_WRAP_T: 0x2803,
    TEXTURE_MIN_FILTER: 0x2801,
    TEXTURE_MAG_FILTER: 0x2800,
    REPEAT: 0x2901,
    LINEAR_MIPMAP_LINEAR: 0x2703,
    LINEAR: 0x2601,
    BLEND: 0x0be2,
    SRC_ALPHA: 0x0302,
    ONE: 0x0001,
    FLOAT: 0x1406,
    TRIANGLES: 0x0004,
    POINTS: 0x0000,
    RENDERER: 0x1f01,
    createShader: (type) => ({ type }),
    shaderSource: () => {},
    compileShader: () => {},
    getShaderParameter: () => compileOk,
    getShaderInfoLog: () => (compileOk ? '' : 'Simulated GLSL compile failure'),
    deleteShader: () => {},
    createProgram: () => {
      programsCreated += 1;
      return { id: programsCreated };
    },
    attachShader: () => {},
    linkProgram: () => {},
    getProgramParameter: () => linkOk,
    getProgramInfoLog: () => (linkOk ? '' : 'Simulated link failure'),
    deleteProgram: () => {},
    createBuffer: () => ({}),
    bindBuffer: () => {},
    bufferData: () => {},
    deleteBuffer: () => {},
    createTexture: () => ({}),
    bindTexture: () => {},
    texImage2D: () => {},
    texParameteri: () => {},
    generateMipmap: () => {},
    deleteTexture: () => {},
    getAttribLocation: () => 0,
    getUniformLocation: (_prog, name) => ({ name }),
    viewport: () => {},
    disable: () => {},
    enable: () => {},
    blendFunc: () => {},
    useProgram: () => {},
    activeTexture: () => {},
    uniform1i: () => {},
    uniform1f: () => {},
    uniform2f: () => {},
    enableVertexAttribArray: () => {},
    disableVertexAttribArray: () => {},
    vertexAttribPointer: () => {},
    drawArrays: () => {
      drawCalls += 1;
    },
    isContextLost: () => isLost,
    getParameter: (param) => (param === 0x9246 || param === 0x1f01 ? renderer : ''),
    getExtension: (name) => {
      if (name === 'WEBGL_debug_renderer_info') {
        return { UNMASKED_RENDERER_WEBGL: 0x9246 };
      }
      if (name === 'WEBGL_lose_context') {
        return {
          loseContext: () => {
            loseContextCalled = true;
            isLost = true;
          },
          restoreContext: () => {
            isLost = false;
          },
        };
      }
      return null;
    },
    _stats: () => ({ programsCreated, drawCalls, loseContextCalled }),
    _setLost: (val) => {
      isLost = val;
    },
  };

  return gl;
}

function createMockDOM({ webglMode = 'webgl2', glOptions = {}, reducedMotion = false } = {}) {
  const listeners = new Map();
  let replacedWith = null;
  let rafCount = 0;

  function makeCanvas({ allowWebGL = true } = {}) {
    let boundContextType = null;
    const canvasListeners = new Map();
    const attrs = new Map([['aria-hidden', 'true']]);
    const canvas = {
      className: 'constellation-canvas',
      width: 0,
      height: 0,
      _ctx2d: null,
      _gl: null,
      hasAttribute: (k) => attrs.has(k),
      getAttribute: (k) => attrs.get(k),
      setAttribute: (k, v) => attrs.set(k, v),
      getBoundingClientRect: () => ({ left: 0, top: 0, width: 1280, height: 680 }),
      closest: (selector) => {
        if (selector === '.hero-visual') return visualEl;
        if (selector === '.hero') return heroEl;
        return null;
      },
      addEventListener: (type, fn) => {
        if (!canvasListeners.has(type)) canvasListeners.set(type, new Set());
        canvasListeners.get(type).add(fn);
      },
      removeEventListener: (type, fn) => {
        canvasListeners.get(type)?.delete(fn);
      },
      dispatchEvent: (event) => {
        for (const fn of canvasListeners.get(event.type) || []) {
          fn(event);
        }
      },
      replaceWith: (next) => {
        replacedWith = next;
      },
      getContext: (type) => {
        // Mirror HTML Canvas spec: once bound to webgl/webgl2, getContext('2d') returns null.
        if ((type === 'webgl2' || type === 'webgl') && allowWebGL && webglMode !== 'none') {
          if (type === 'webgl2' && webglMode === 'webgl') return null;
          if (!boundContextType) {
            boundContextType = type;
            canvas._gl = createMockWebGLContext(glOptions);
          }
          return boundContextType === type ? canvas._gl : null;
        }
        if (type === '2d') {
          if (boundContextType && boundContextType !== '2d') {
            return null;
          }
          boundContextType = '2d';
          if (!canvas._ctx2d) {
            canvas._ctx2d = createMock2DContext();
          }
          return canvas._ctx2d;
        }
        return null;
      },
    };
    return canvas;
  }

  const visualEl = {
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 1280, height: 680 }),
  };

  const heroEl = {
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 1280, height: 680 }),
    addEventListener: (type, fn) => {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    },
    removeEventListener: (type, fn) => {
      listeners.get(type)?.delete(fn);
    },
  };

  const doc = {
    hidden: false,
    createElement: (tag) => {
      assert.equal(tag, 'canvas');
      return makeCanvas({ allowWebGL: false });
    },
    addEventListener: () => {},
    removeEventListener: () => {},
  };

  const win = {
    innerWidth: 1280,
    devicePixelRatio: 2,
    matchMedia: (query) => ({
      matches: query.includes('prefers-reduced-motion') ? reducedMotion : true,
      addEventListener: () => {},
      removeEventListener: () => {},
    }),
    requestAnimationFrame: () => {
      rafCount += 1;
      return rafCount;
    },
    cancelAnimationFrame: () => {},
    addEventListener: () => {},
    removeEventListener: () => {},
  };

  const initialCanvas = makeCanvas({ allowWebGL: true });

  return {
    initialCanvas,
    doc,
    win,
    getReplacedCanvas: () => replacedWith,
    getRafCount: () => rafCount,
  };
}

test('selectQualityPreset chooses conservative presets based on device capabilities', () => {
  assert.equal(selectQualityPreset({ isCoarsePointer: true, viewportWidth: 390 }).id, 'mobile');
  assert.equal(selectQualityPreset({ isCoarsePointer: false, viewportWidth: 700 }).id, 'mobile');
  assert.equal(selectQualityPreset({ isCoarsePointer: false, viewportWidth: 1280, hardwareConcurrency: 4 }).id, 'balanced');
  assert.equal(selectQualityPreset({ isCoarsePointer: false, viewportWidth: 1440, hardwareConcurrency: 8, deviceMemory: 8 }).id, 'standard');
  assert.ok(QUALITY_PRESETS.standard.initialScale <= 1.0, 'desktop initial scale must be conservative (<= 1.0)');
  assert.ok(QUALITY_PRESETS.mobile.initialScale <= 0.75, 'mobile initial scale must be conservative (<= 0.75)');
});

test('computeHeroFraming positions black hole at 66% on desktop and smoothly centers on smaller viewports', () => {
  const desktop = computeHeroFraming(1440, 680);
  const tablet = computeHeroFraming(800, 680);
  const mobile = computeHeroFraming(390, 620);

  assert.equal(Number(desktop.centerX.toFixed(2)), 0.66);
  assert.equal(Number(mobile.centerX.toFixed(2)), 0.5);
  assert.ok(tablet.centerX > 0.5 && tablet.centerX < 0.66, 'intermediate width should interpolate smoothly');
});

test('computeBufferDimensions enforces pixel ceiling on 5K ultrawide displays', () => {
  const dims = computeBufferDimensions(5120, 1440, 1.0, 2, QUALITY_PRESETS.standard);
  assert.ok(dims.width * dims.height <= QUALITY_PRESETS.standard.maxPixels + 4096);
});

test('stepCursorState smoothly converges and decays to neutral on leave', () => {
  const state = createCursorState();
  for (let i = 0; i < 40; i += 1) {
    stepCursorState(state, { x: 0.8, y: -0.4, inside: true }, 0.016);
  }
  assert.ok(state.x > 0.7 && state.y < -0.3 && state.active > 0.9);

  for (let i = 0; i < 120; i += 1) {
    stepCursorState(state, { x: 0.8, y: -0.4, inside: false }, 0.016);
  }
  assert.ok(Math.abs(state.x) < 0.02 && Math.abs(state.y) < 0.02 && state.active < 0.02);
});

test('AdaptiveScaleGovernor downgrades on sustained slow frames and caps upgrades', () => {
  const gov = new AdaptiveScaleGovernor(QUALITY_PRESETS.standard, { devicePixelRatio: 2, isDesktop: true });
  let now = 0;
  // Warmup frames
  for (let i = 0; i < 32; i += 1) {
    now += 16.6;
    assert.equal(gov.recordFrame(16.6, now).changed, false);
  }
  // Sustained slow frames (> 20.5ms)
  let downgraded = false;
  for (let i = 0; i < 60; i += 1) {
    now += 28;
    const res = gov.recordFrame(28, now);
    if (res.changed) {
      downgraded = true;
      break;
    }
  }
  assert.equal(downgraded, true);
  assert.ok(gov.scale < QUALITY_PRESETS.standard.initialScale);
  assert.ok(gov.scale >= QUALITY_PRESETS.standard.minScale);
});

test('generateNoiseTextureData is deterministic, right-sized, and populated across all channels', () => {
  const a = generateNoiseTextureData(NOISE_TEXTURE_SIZE);
  const b = generateNoiseTextureData(NOISE_TEXTURE_SIZE);
  assert.equal(a.length, NOISE_TEXTURE_SIZE * NOISE_TEXTURE_SIZE * 4);
  assert.deepEqual(a, b);

  let minVal = 255;
  let maxVal = 0;
  for (let i = 0; i < a.length; i += 1) {
    if (a[i] < minVal) minVal = a[i];
    if (a[i] > maxVal) maxVal = a[i];
  }
  assert.ok(minVal < 40 && maxVal > 200, 'noise channels should span a meaningful dynamic range');
});

test('shader sources build cleanly across all presets with GLSL ES 1.00 guards and safe pow()', () => {
  for (const preset of Object.values(QUALITY_PRESETS)) {
    const src = buildBlackHoleFragmentShader(preset);
    assert.match(src, /#ifdef GL_FRAGMENT_PRECISION_HIGH/);
    assert.match(src, new RegExp(`#define MAX_STEPS ${preset.maxSteps}`));
    assert.doesNotMatch(src, /pow\([^,]+,\s*2\.0\)/, 'must avoid pow(x, 2.0) NaN hazard in GLSL ES 1.00');
  }
  assert.match(FULLSCREEN_VERTEX_SHADER, /attribute vec2 aPosition/);
  assert.match(PARTICLES_VERTEX_SHADER, /precision highp float/);
  assert.match(PARTICLES_FRAGMENT_SHADER, /gl_PointCoord/);
});

test('fallback replaces tainted canvas element when WebGL shader compilation fails', () => {
  const env = createMockDOM({ webglMode: 'webgl2', glOptions: { compileOk: false } });
  const ctrl = initBlackHoleHero(env.initialCanvas, {
    document: env.doc,
    window: env.win,
  });

  assert.equal(ctrl.getMode(), 'fallback-2d');
  const replacement = env.getReplacedCanvas();
  assert.ok(replacement, 'original WebGL-bound canvas must be replaced with a fresh canvas');
  assert.notEqual(ctrl.getCanvas(), env.initialCanvas);
  assert.equal(ctrl.getCanvas(), replacement);
  assert.equal(replacement.className, 'constellation-canvas');
  assert.ok(replacement._ctx2d.calls.length > 0, '2D fallback must render onto the fresh replacement canvas');
  ctrl.destroy();
});

test('fallback swaps canvas when a software WebGL renderer is detected', () => {
  const env = createMockDOM({
    webglMode: 'webgl2',
    glOptions: { renderer: 'Google SwiftShader' },
  });
  const ctrl = initBlackHoleHero(env.initialCanvas, {
    document: env.doc,
    window: env.win,
  });

  assert.equal(ctrl.getMode(), 'fallback-2d');
  assert.ok(env.getReplacedCanvas(), 'software renderer bailout must replace the WebGL-bound canvas');
  ctrl.destroy();
});

test('fallback works cleanly when WebGL is completely unavailable', () => {
  const env = createMockDOM({ webglMode: 'none' });
  const ctrl = initBlackHoleHero(env.initialCanvas, {
    document: env.doc,
    window: env.win,
  });

  assert.equal(ctrl.getMode(), 'fallback-2d');
  assert.ok(env.initialCanvas._ctx2d.calls.length > 0);
  ctrl.destroy();
});

test('WebGL context loss pauses rendering and recovers cleanly on webglcontextrestored', () => {
  const env = createMockDOM({ webglMode: 'webgl2' });
  const ctrl = initBlackHoleHero(env.initialCanvas, {
    document: env.doc,
    window: env.win,
    recoveryTimeoutMs: 200,
  });

  assert.equal(ctrl.getMode(), 'webgl2');
  const gl = ctrl.getContext();
  const initialPrograms = gl._stats().programsCreated;

  let prevented = false;
  gl._setLost(true);
  env.initialCanvas.dispatchEvent({
    type: 'webglcontextlost',
    preventDefault: () => {
      prevented = true;
    },
  });

  assert.equal(prevented, true, 'webglcontextlost handler must call preventDefault()');
  assert.equal(ctrl.getMode(), 'context-lost');

  gl._setLost(false);
  env.initialCanvas.dispatchEvent({ type: 'webglcontextrestored' });

  assert.equal(ctrl.getMode(), 'webgl2');
  assert.ok(gl._stats().programsCreated > initialPrograms, 'programs must be rebuilt on restore');
  ctrl.destroy();
});

test('unrecovered WebGL context loss replaces canvas and falls back to Canvas 2D after timeout', async () => {
  const env = createMockDOM({ webglMode: 'webgl2' });
  const ctrl = initBlackHoleHero(env.initialCanvas, {
    document: env.doc,
    window: env.win,
    recoveryTimeoutMs: 40,
  });

  assert.equal(ctrl.getMode(), 'webgl2');
  ctrl.getContext()._setLost(true);
  env.initialCanvas.dispatchEvent({
    type: 'webglcontextlost',
    preventDefault: () => {},
  });
  assert.equal(ctrl.getMode(), 'context-lost');

  await new Promise((resolve) => setTimeout(resolve, 90));

  assert.equal(ctrl.getMode(), 'fallback-2d');
  const replacement = env.getReplacedCanvas();
  assert.ok(replacement, 'unrecovered context loss must replace DOM canvas');
  assert.ok(replacement._ctx2d.calls.length > 0, '2D fallback must paint onto replacement canvas');
  ctrl.destroy();
});

test('prefers-reduced-motion renders a single static frame and does not start RAF loop', () => {
  const env = createMockDOM({ webglMode: 'webgl2', reducedMotion: true });
  const ctrl = initBlackHoleHero(env.initialCanvas, {
    document: env.doc,
    window: env.win,
  });

  assert.equal(ctrl.getMode(), 'webgl2');
  assert.equal(env.getRafCount(), 0, 'reduced motion must not schedule continuous RAF');
  assert.equal(ctrl.getContext()._stats().drawCalls, 2, 'must render Pass 1 + Pass 2 once for static frame');
  ctrl.destroy();
});
