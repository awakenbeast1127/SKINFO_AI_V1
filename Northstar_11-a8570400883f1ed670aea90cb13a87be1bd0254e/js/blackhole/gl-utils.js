/**
 * Minimal WebGL2 / WebGL1 utility helpers:
 * - Context acquisition (powerPreference: 'default' to avoid forcing discrete GPUs)
 * - Best-effort software renderer detection
 * - Shader & program compilation with timing and error diagnostics
 * - Fullscreen triangle VBO, particle VBO, and seamless noise texture upload
 * - Explicit GPU resource teardown
 */

const SOFTWARE_RENDERER_PATTERN = /(swiftshader|llvmpipe|software\s*rasterizer|basic\s*render\s*driver|mesa\s*offscreen)/i;

export function createWebGLContext(canvas) {
  const attrs = {
    alpha: false,
    antialias: false,
    depth: false,
    stencil: false,
    preserveDrawingBuffer: false,
    powerPreference: 'default',
    failIfMajorPerformanceCaveat: false,
  };

  let gl = null;
  let version = null;

  try {
    gl = canvas.getContext('webgl2', attrs);
    if (gl) {
      version = 'webgl2';
    }
  } catch {
    gl = null;
  }

  if (!gl) {
    try {
      gl = canvas.getContext('webgl', attrs) || canvas.getContext('experimental-webgl', attrs);
      if (gl) {
        version = 'webgl';
      }
    } catch {
      gl = null;
    }
  }

  return { gl, version };
}

export function inspectRendererInfo(gl) {
  let renderer = '';
  try {
    const debugInfo = gl.getExtension('WEBGL_debug_renderer_info');
    if (debugInfo) {
      renderer = String(gl.getParameter(debugInfo.UNMASKED_RENDERER_WEBGL) || '');
    } else {
      renderer = String(gl.getParameter(gl.RENDERER) || '');
    }
  } catch {
    renderer = '';
  }

  return {
    renderer,
    isSoftware: SOFTWARE_RENDERER_PATTERN.test(renderer),
  };
}

export function compileShader(gl, type, source) {
  const shader = gl.createShader(type);
  if (!shader) {
    return { ok: false, shader: null, error: 'Failed to allocate WebGLShader' };
  }

  gl.shaderSource(shader, source);
  gl.compileShader(shader);

  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    const log = gl.getShaderInfoLog(shader) || 'Unknown shader compile error';
    gl.deleteShader(shader);
    return { ok: false, shader: null, error: log };
  }

  return { ok: true, shader, error: null };
}

export function createProgram(gl, vertexSource, fragmentSource) {
  const start = typeof performance !== 'undefined' ? performance.now() : 0;

  const vs = compileShader(gl, gl.VERTEX_SHADER, vertexSource);
  if (!vs.ok) {
    return { ok: false, program: null, compileMs: 0, error: `Vertex shader: ${vs.error}` };
  }

  const fs = compileShader(gl, gl.FRAGMENT_SHADER, fragmentSource);
  if (!fs.ok) {
    gl.deleteShader(vs.shader);
    return { ok: false, program: null, compileMs: 0, error: `Fragment shader: ${fs.error}` };
  }

  const program = gl.createProgram();
  if (!program) {
    gl.deleteShader(vs.shader);
    gl.deleteShader(fs.shader);
    return { ok: false, program: null, compileMs: 0, error: 'Failed to allocate WebGLProgram' };
  }

  gl.attachShader(program, vs.shader);
  gl.attachShader(program, fs.shader);
  gl.linkProgram(program);

  // Shaders are no longer needed once linked into the program.
  gl.deleteShader(vs.shader);
  gl.deleteShader(fs.shader);

  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    const log = gl.getProgramInfoLog(program) || 'Unknown program link error';
    gl.deleteProgram(program);
    return { ok: false, program: null, compileMs: 0, error: `Program link: ${log}` };
  }

  const compileMs = typeof performance !== 'undefined'
    ? Number((performance.now() - start).toFixed(2))
    : 0;

  return { ok: true, program, compileMs, error: null };
}

export function createFullscreenTriangleBuffer(gl) {
  const buffer = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  // Single oversized clip-space triangle covering [-1, 1]^2 cleanly with zero seam.
  gl.bufferData(
    gl.ARRAY_BUFFER,
    new Float32Array([-1, -1, 3, -1, -1, 3]),
    gl.STATIC_DRAW
  );
  return buffer;
}

/**
 * Deterministic LCG for visually balanced orbital particles across sessions.
 */
function createRng(seed) {
  let s = seed >>> 0;
  return () => {
    s = (Math.imul(1664525, s) + 1013904223) >>> 0;
    return s / 4294967296;
  };
}

/**
 * Generates packed interleaved particle orbital attributes:
 * [radius, inclination, initialPhase, angularSpeed, size, warmth, seed] (7 floats / particle)
 */
export function createParticleBuffer(gl, count) {
  const rand = createRng(42071);
  const strideFloats = 7;
  const data = new Float32Array(count * strideFloats);

  for (let i = 0; i < count; i += 1) {
    const base = i * strideFloats;
    // Concentrate subtly near the outer disk & halo while keeping natural spatial scatter
    const radius = 2.15 + Math.pow(rand(), 1.35) * 4.75;
    const inclination = (rand() - 0.5) * 0.44;
    const initialPhase = rand() * Math.PI * 2;
    const keplerSpeed = (0.34 / Math.pow(radius, 1.35)) * (0.85 + rand() * 0.35);
    const size = 2.0 + Math.pow(rand(), 1.8) * 3.6;
    const warmth = rand() > 0.78 ? 0.72 + rand() * 0.28 : rand() * 0.18;
    const seed = rand();

    data[base] = radius;
    data[base + 1] = inclination;
    data[base + 2] = initialPhase;
    data[base + 3] = keplerSpeed;
    data[base + 4] = size;
    data[base + 5] = warmth;
    data[base + 6] = seed;
  }

  const buffer = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);

  return {
    buffer,
    count,
    strideBytes: strideFloats * 4,
  };
}

export function createNoiseTexture(gl, rgbaData, size) {
  const texture = gl.createTexture();
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.texImage2D(
    gl.TEXTURE_2D,
    0,
    gl.RGBA,
    size,
    size,
    0,
    gl.RGBA,
    gl.UNSIGNED_BYTE,
    rgbaData
  );
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.REPEAT);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.generateMipmap(gl.TEXTURE_2D);
  gl.bindTexture(gl.TEXTURE_2D, null);
  return texture;
}

export function disposeWebGLResources(gl, resources) {
  if (!gl || !resources) return;
  try {
    if (resources.bhProgram) gl.deleteProgram(resources.bhProgram);
    if (resources.particleProgram) gl.deleteProgram(resources.particleProgram);
    if (resources.fullscreenBuffer) gl.deleteBuffer(resources.fullscreenBuffer);
    if (resources.particleBuffer) gl.deleteBuffer(resources.particleBuffer);
    if (resources.noiseTexture) gl.deleteTexture(resources.noiseTexture);
  } catch {
    // Ignore errors when context is already lost.
  }
}
