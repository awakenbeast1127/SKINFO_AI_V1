/**
 * Deterministic seamless 256x256 RGBA procedural noise texture generator.
 * Precomputing periodic multi-octave noise into a power-of-two texture replaces
 * expensive analytical 3D noise ALU instructions inside the raymarch loop with
 * hardware-filtered texture2D lookups (compatible with WebGL1 and WebGL2).
 *
 * Channel layout:
 * - R: Low-frequency periodic clouds (macro accretion density variation)
 * - G: Mid-frequency periodic fBm (turbulent plasma streams)
 * - B: High-frequency ridged filaments (fine luminous wisps & dust lanes)
 * - A: Periodic phase-shifted warp field (domain warping)
 */

export const NOISE_TEXTURE_SIZE = 256;

function hash2D(ix, iy, period, seed) {
  const wx = ((ix % period) + period) % period;
  const wy = ((iy % period) + period) % period;
  let h = (wx * 374761393 + wy * 668265263 + seed * 1442695041) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  h = h ^ (h >>> 16);
  return (h >>> 0) / 4294967295;
}

function fade(t) {
  return t * t * t * (t * (t * 6 - 15) + 10);
}

function tileableValueNoise(u, v, period, seed) {
  const x = u * period;
  const y = v * period;
  const x0 = Math.floor(x);
  const y0 = Math.floor(y);
  const fx = fade(x - x0);
  const fy = fade(y - y0);

  const v00 = hash2D(x0, y0, period, seed);
  const v10 = hash2D(x0 + 1, y0, period, seed);
  const v01 = hash2D(x0, y0 + 1, period, seed);
  const v11 = hash2D(x0 + 1, y0 + 1, period, seed);

  const nx0 = v00 + (v10 - v00) * fx;
  const nx1 = v01 + (v11 - v01) * fx;
  return nx0 + (nx1 - nx0) * fy;
}

function tileableFbm(u, v, basePeriod, octaves, seed) {
  let sum = 0;
  let amp = 0.5;
  let norm = 0;
  let period = basePeriod;

  for (let i = 0; i < octaves; i += 1) {
    sum += tileableValueNoise(u, v, period, seed + i * 31) * amp;
    norm += amp;
    amp *= 0.5;
    period *= 2;
  }

  return sum / norm;
}

function tileableRidged(u, v, basePeriod, octaves, seed) {
  let sum = 0;
  let amp = 0.55;
  let norm = 0;
  let period = basePeriod;

  for (let i = 0; i < octaves; i += 1) {
    const n = tileableValueNoise(u, v, period, seed + i * 47);
    const ridge = 1 - Math.abs(n * 2 - 1);
    sum += ridge * ridge * amp;
    norm += amp;
    amp *= 0.5;
    period *= 2;
  }

  return sum / norm;
}

function toByte(value) {
  return Math.max(0, Math.min(255, Math.round(value * 255)));
}

export function generateNoiseTextureData(size = NOISE_TEXTURE_SIZE) {
  const data = new Uint8Array(size * size * 4);
  const invSize = 1 / size;

  for (let y = 0; y < size; y += 1) {
    const v = y * invSize;
    for (let x = 0; x < size; x += 1) {
      const u = x * invSize;
      const idx = (y * size + x) * 4;

      const r = tileableFbm(u, v, 4, 3, 11);
      const g = tileableFbm(u, v, 8, 4, 103);
      const b = tileableRidged(u, v, 12, 3, 211);
      const a = tileableFbm(u + 0.37, v + 0.61, 6, 3, 307);

      data[idx] = toByte(r);
      data[idx + 1] = toByte(g);
      data[idx + 2] = toByte(b);
      data[idx + 3] = toByte(a);
    }
  }

  return data;
}
