/**
 * GLSL ES 1.00 shader sources (compatible with both WebGL2 and WebGL1)
 * for the Skinfo AI physically inspired black-hole hero visualization.
 *
 * Pass 1: Fullscreen triangle raymarcher with analytic bounding-sphere entry,
 *         Schwarzschild-inspired null-geodesic bending, asymmetrical Doppler-inspired
 *         turbulent accretion disk (blue-white dominant + restrained gold highlights),
 *         pure dark event horizon, curved background starfield, ACES filmic tonemapping,
 *         and 8-bit dithering.
 * Pass 2: Additive 3D orbiting particle field projected through the exact same
 *         camera basis, with analytic event-horizon occlusion and cursor swirl.
 */

export const FULLSCREEN_VERTEX_SHADER = `
attribute vec2 aPosition;
varying vec2 vUv;

void main() {
  vUv = aPosition * 0.5 + 0.5;
  gl_Position = vec4(aPosition, 0.0, 1.0);
}
`;

export function buildBlackHoleFragmentShader({ maxSteps = 38, diskOctaves = 2 } = {}) {
  const safeSteps = Math.max(24, Math.min(56, Math.round(maxSteps)));
  const safeOctaves = Math.max(1, Math.min(3, Math.round(diskOctaves)));

  return `
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif

#define MAX_STEPS ${safeSteps}
#define DISK_OCTAVES ${safeOctaves}
#define PI 3.14159265
#define TWO_PI 6.28318530
#define BOUND_RADIUS 11.2

varying vec2 vUv;

uniform vec2 uResolution;
uniform float uTime;
uniform vec2 uCenterOffset;
uniform float uViewScale;
uniform float uCameraDist;
uniform vec2 uCursor;
uniform vec2 uCursorVel;
uniform float uCursorActive;
uniform sampler2D uNoiseTex;

float hash12(vec2 p) {
  vec3 p3 = fract(vec3(p.xyx) * 0.1031);
  p3 += dot(p3, p3.yzx + 33.33);
  return fract((p3.x + p3.y) * p3.z);
}

vec3 hash33(vec3 p3) {
  p3 = fract(p3 * vec3(0.1031, 0.1030, 0.0973));
  p3 += dot(p3, p3.yxz + 33.33);
  return fract((p3.xxy + p3.yxx) * p3.zyx);
}

// ACES Filmic tonemapping curve (Narkowicz approximation)
vec3 acesToneMap(vec3 x) {
  const float a = 2.51;
  const float b = 0.03;
  const float c = 2.43;
  const float d = 0.59;
  const float e = 0.14;
  return clamp((x * (a * x + b)) / (x * (c * x + d) + e), 0.0, 1.0);
}

// Deep-space starfield & faint midnight nebula sampled along the gravitationally bent ray
vec3 sampleStarfield(vec3 dir) {
  vec2 nebUv = vec2(atan(dir.z, dir.x + 0.00001) / TWO_PI + 0.5, dir.y * 0.5 + 0.5);
  vec4 nebNoise = texture2D(uNoiseTex, nebUv * vec2(2.0, 1.0));

  float band = exp(-abs(dir.y * 2.6 + dir.x * 0.35) * 2.4);
  vec3 col = vec3(0.005, 0.009, 0.024);
  col += vec3(0.015, 0.036, 0.092) * band * (0.4 + 0.7 * nebNoise.r);
  col += vec3(0.032, 0.022, 0.011) * band * smoothstep(0.64, 0.92, nebNoise.g) * 0.28;

  // Star layer 1: crisp distant stars
  vec3 grid1 = dir * 74.0;
  vec3 cell1 = floor(grid1);
  vec3 f1 = fract(grid1) - 0.5;
  vec3 rnd1 = hash33(cell1);
  if (rnd1.x > 0.885) {
    vec3 offset = (rnd1 - 0.5) * 0.6;
    float d = length(f1 - offset);
    float star = smoothstep(0.105, 0.012, d);
    float mag = (rnd1.x - 0.885) / 0.115;
    mag = mag * mag;
    vec3 starTint = mix(vec3(0.70, 0.86, 1.0), vec3(1.0, 0.86, 0.62), smoothstep(0.68, 0.95, rnd1.y));
    col += starTint * star * mag * 0.85;
  }

  // Star layer 2: finer distant micro-stars
  vec3 grid2 = dir * 138.0 + 17.3;
  vec3 cell2 = floor(grid2);
  vec3 f2 = fract(grid2) - 0.5;
  vec3 rnd2 = hash33(cell2);
  if (rnd2.x > 0.92) {
    vec3 offset2 = (rnd2 - 0.5) * 0.56;
    float d2 = length(f2 - offset2);
    float star2 = smoothstep(0.11, 0.015, d2);
    float mag2 = (rnd2.x - 0.92) / 0.08;
    mag2 = mag2 * mag2;
    col += vec3(0.78, 0.89, 1.0) * star2 * mag2 * 0.45;
  }

  return col;
}

// Asymmetrical, turbulent accretion disk emission & optical density
vec4 sampleAccretionDisk(vec3 p, vec3 rayDir, float radialRadius) {
  float rIn = 1.66;
  float rOut = 7.45;

  if (radialRadius < rIn || radialRadius > rOut) {
    return vec4(0.0);
  }

  float rNorm = clamp((radialRadius - rIn) / (rOut - rIn), 0.0, 1.0);

  // Crisp inner ISCO edge + long sweeping outer feather
  float innerEdge = smoothstep(0.0, 0.075, rNorm);
  float outerEdge = pow(max(1.0 - rNorm, 0.0001), 1.85);
  float radialProfile = innerEdge * outerEdge;

  // Seamless polar coordinates with Keplerian-inspired differential shear
  float phi = atan(p.z, p.x);
  float angularSpeed = 1.42 / pow(max(radialRadius, 1.0), 1.28);
  float shearTwist = 3.15 / pow(max(radialRadius, 1.0), 0.68);
  float uBase = (phi + shearTwist - angularSpeed * uTime * 0.48) / TWO_PI;

  // Sample 1: macro turbulent cloud structure & warp offset
  vec2 uv1 = vec2(uBase, radialRadius * 0.22 - uTime * 0.010);
  vec4 n1 = texture2D(uNoiseTex, uv1);

  // Sample 2: domain-warped spiral filaments & absorption rifts
  vec2 uv2 = vec2(
    uBase * 2.0 + (n1.a - 0.5) * 0.16,
    radialRadius * 0.52 + (n1.r - 0.5) * 0.24 - uTime * 0.018
  );
  vec4 n2 = texture2D(uNoiseTex, uv2);

  // High-contrast spiral rings + organic turbulent streaks
  float radialRing = 0.62 + 0.38 * sin(radialRadius * 4.4 + n1.a * 5.2 - uTime * 0.28);
  float turbulence = n1.r * 0.36 + n2.g * 0.34 + n2.b * 0.42;
#if DISK_OCTAVES >= 3
  vec2 uv3 = vec2(uBase * 3.0 - (n2.a - 0.5) * 0.1, radialRadius * 0.88 - uTime * 0.025);
  vec4 n3 = texture2D(uNoiseTex, uv3);
  turbulence = turbulence * 0.78 + n3.b * 0.30;
#endif

  float filaments = smoothstep(0.26, 0.86, turbulence) * radialRing;
  float fineWisps = pow(max(clamp(n2.b, 0.0, 1.0), 0.0001), 1.5);
  float dustLane = mix(0.28, 1.0, smoothstep(0.22, 0.62, n1.g * 0.62 + n2.r * 0.38));

  // Doppler-inspired brightness & chromatic asymmetry:
  // Counter-clockwise orbital tangent -> +X (right side) approaches camera (bright blue-white),
  // -X (left side behind hero copy) recedes smoothly (softer sapphire + restrained golden filaments).
  vec3 orbTangent = normalize(vec3(-p.z, 0.0, p.x));
  float doppler = dot(orbTangent, -rayDir);
  float orbitalBeta = clamp(0.46 / sqrt(max(radialRadius, 1.2)), 0.12, 0.40);
  float beaming = pow(clamp(1.0 + doppler * orbitalBeta * 1.48, 0.38, 1.82), 2.15);

  float heat = pow(max(1.0 - rNorm, 0.0001), 1.25) * (0.58 + 0.62 * fineWisps);

  // Palette: luminous blue-white dominant + restrained golden highlights
  vec3 deepSapphire = vec3(0.06, 0.18, 0.54);
  vec3 skinfoBlue = vec3(0.32, 0.64, 1.00);
  vec3 hotBlueWhite = vec3(0.86, 0.94, 1.00);
  vec3 skinfoGold = vec3(0.98, 0.76, 0.36);
  vec3 burnishedGold = vec3(0.82, 0.46, 0.14);

  vec3 baseColor = mix(deepSapphire, skinfoBlue, smoothstep(0.10, 0.64, heat + filaments * 0.28));
  baseColor = mix(baseColor, hotBlueWhite, smoothstep(0.58, 1.08, heat * (0.72 + 0.45 * beaming)));

  // Restrained molten-gold shear arcs along inner/mid filaments & warm receding edge
  float goldStream = smoothstep(0.32, 0.76, n2.b * 0.54 + n1.g * 0.46)
    * smoothstep(0.01, 0.14, rNorm)
    * smoothstep(0.90, 0.18, rNorm);
  float recedingWarmth = smoothstep(0.45, -0.35, doppler);
  float goldWeight = clamp(goldStream * (0.32 + 0.44 * recedingWarmth), 0.0, 0.68);
  vec3 goldTint = mix(skinfoGold, burnishedGold, recedingWarmth * 0.36);

  vec3 diskColor = mix(baseColor, goldTint, goldWeight);

  // Restrained golden specular filaments tracing the hot inner shear edge
  float rimDelta = (rNorm - 0.14) / 0.085;
  float innerGoldRim = exp(-(rimDelta * rimDelta)) * smoothstep(0.30, 0.78, n2.b) * 0.62;
  diskColor += skinfoGold * innerGoldRim;

  float density = radialProfile * (0.26 + 0.98 * filaments) * dustLane;
  float emissionStrength = (0.62 + 1.38 * heat) * beaming;

  return vec4(diskColor * emissionStrength, density);
}

void main() {
  float aspect = uResolution.x / max(uResolution.y, 1.0);
  vec2 p = (vUv - uCenterOffset) * vec2(aspect, 1.0) * uViewScale;

  // Camera basis with subtle cursor-driven perspective parallax
  float yaw = -uCursor.x * 0.115 * uCursorActive;
  float pitch = 0.225 + uCursor.y * 0.085 * uCursorActive;
  float roll = -0.175 + uCursor.x * 0.028 * uCursorActive;

  float cp = cos(pitch);
  float sp = sin(pitch);
  float cy = cos(yaw);
  float sy = sin(yaw);

  vec3 camPos = vec3(sy * cp, sp, cy * cp) * uCameraDist;
  vec3 forward = normalize(-camPos);
  vec3 right = normalize(cross(forward, vec3(0.0, 1.0, 0.0)));
  vec3 up = cross(right, forward);

  float cr = cos(roll);
  float sr = sin(roll);
  vec3 rRight = right * cr + up * sr;
  vec3 rUp = -right * sr + up * cr;

  float focalLen = 1.42;
  vec3 rayDir = normalize(rRight * p.x + rUp * p.y + forward * focalLen);

  // Analytic ray-sphere entry into BOUND_RADIUS:
  // Rays outside the gravitational/disk bounding sphere skip the march loop completely.
  float bProj = dot(camPos, rayDir);
  float cSph = dot(camPos, camPos) - BOUND_RADIUS * BOUND_RADIUS;
  float disc = bProj * bProj - cSph;

  vec3 color = vec3(0.0);
  float transmittance = 1.0;
  float minR = 100.0;
  float photonRingGlow = 0.0;
  bool hitHorizon = false;
  vec3 vel = rayDir;

  // Subtle cursor-driven localized lensing ripple (applied to outer background & halo,
  // preserving an unbroken circular event horizon silhouette from every cursor angle)
  vec2 cursorLocal = (uCursor * 0.5 + 0.5 - uCenterOffset) * vec2(aspect, 1.0) * uViewScale;
  vec2 toCursor = p - cursorLocal;
  float cursorDist2 = dot(toCursor, toCursor);
  float lensRipple = uCursorActive * exp(-cursorDist2 * 1.65);

  if (disc > 0.0) {
    float tEntry = max(0.0, -bProj - sqrt(disc));
    vec3 pos = camPos + rayDir * tEntry;

    vec3 hVec = cross(pos, vel);
    float h2 = dot(hVec, hVec);

    for (int i = 0; i < MAX_STEPS; i++) {
      float r = length(pos);
      minR = min(minR, r);

      if (r <= 1.02) {
        hitHorizon = true;
        break;
      }

      if (r > BOUND_RADIUS + 0.6 && dot(pos, vel) > 0.0) {
        break;
      }

      // Smooth adaptive step size (no discontinuous threshold jumps -> zero staircases)
      float stepSize = clamp((r - 0.88) * 0.185, 0.065, 0.62);

      // Schwarzschild-inspired null-geodesic bending: a = -1.5 * h^2 * pos / r^5
      float invR = 1.0 / max(r, 0.15);
      float invR2 = invR * invR;
      float invR5 = invR2 * invR2 * invR;
      vec3 acc = -1.5 * h2 * invR5 * pos;

      vec3 prevPos = pos;
      vel = normalize(vel + acc * stepSize);
      pos = prevPos + vel * stepSize;

      // Crisp grazing photon-ring accumulation near r_ph ~ 1.5
      float phDelta = (r - 1.50) / 0.20;
      photonRingGlow += exp(-(phDelta * phDelta)) * stepSize * 0.18;

      // Exact equatorial plane-crossing sample (crisp primary disk + warped upper/lower lensed arches)
      if (prevPos.y * pos.y <= 0.0) {
        float denom = pos.y - prevPos.y;
        float tCross = abs(denom) > 0.00001 ? clamp(-prevPos.y / denom, 0.0, 1.0) : 0.5;
        vec3 hitPos = mix(prevPos, pos, tCross);
        float hitRad = length(hitPos.xz);
        vec4 diskCore = sampleAccretionDisk(hitPos, vel, hitRad);
        if (diskCore.a > 0.001) {
          float grazingBoost = clamp(0.46 / (abs(vel.y) + 0.22), 0.78, 2.05);
          float alpha = clamp(diskCore.a * 0.82 * grazingBoost, 0.0, 0.96);
          color += transmittance * diskCore.rgb * alpha;
          transmittance *= (1.0 - alpha * 0.82);
        }
      }

      // Lightweight soft volumetric gas halo near the equatorial slab (no heavy double sampling)
      float slabH = 0.11 + 0.032 * r;
      if (abs(pos.y) < slabH * 2.0 && r > 1.72 && r < 6.8) {
        float yNorm = pos.y / slabH;
        float vGlow = exp(-(yNorm * yNorm));
        float rN = clamp((r - 1.72) / 5.08, 0.0, 1.0);
        float radialFade = smoothstep(0.0, 0.10, rN) * (1.0 - rN) * (1.0 - rN);
        vec3 orbT = normalize(vec3(-pos.z, 0.0, pos.x));
        float dop = dot(orbT, -vel);
        vec3 hazeTint = mix(vec3(0.24, 0.54, 0.98), vec3(0.92, 0.70, 0.34), smoothstep(0.25, -0.45, dop) * 0.42);
        float hazeA = clamp(vGlow * radialFade * stepSize * 0.24, 0.0, 0.28);
        color += transmittance * hazeTint * hazeA * (0.85 + 0.45 * max(dop, -0.4));
        transmittance *= (1.0 - hazeA * 0.38);
      }

      if (transmittance < 0.015) {
        break;
      }
    }
  } else {
    // Weak-field Einstein deflection even for outer rays just past BOUND_RADIUS
    float approxR = sqrt(max(cSph + bProj * bProj, 1.0));
    vec3 perp = normalize(camPos - rayDir * bProj);
    vel = normalize(rayDir - perp * (1.9 / (approxR * approxR)));
    minR = approxR;
  }

  if (hitHorizon) {
    // Pure, deep abyssal black event horizon core (#010207)
    color += transmittance * vec3(0.0012, 0.0022, 0.0055);
  } else {
    // Gravitationally lensed background starfield with subtle cursor-driven lens warp
    vec2 warpVec = toCursor * (lensRipple * 0.085) + uCursorVel * (lensRipple * 0.012);
    vec3 lensedDir = normalize(vel + rRight * warpVec.x + rUp * warpVec.y);
    vec3 sky = sampleStarfield(lensedDir);
    float einDelta = (minR - 1.62) / 0.52;
    float einsteinBoost = 1.0 + exp(-(einDelta * einDelta)) * 0.45;
    color += transmittance * sky * einsteinBoost;
  }

  // Subtle razor-crisp relativistic photon-ring boundary around the shadow silhouette
  float ringPulse = 0.95 + 0.05 * sin(uTime * 0.65);
  float boundaryRing = clamp(photonRingGlow, 0.0, 1.45) * ringPulse;
  vec3 photonTint = mix(vec3(0.46, 0.78, 1.0), vec3(0.98, 0.78, 0.44), 0.28);
  color += photonTint * pow(max(boundaryRing, 0.0001), 1.65) * (hitHorizon ? 0.12 : 0.65);

  // Soft outer gravitational atmosphere strictly outside the horizon silhouette
  // (smooth radial decay with no visible outer ring boundary)
  float coreScreenDist = length(p);
  float haloFalloff = max(coreScreenDist - 0.18, 0.0) * 1.65;
  float outerHalo = exp(-(haloFalloff * haloFalloff)) * 0.068 * (hitHorizon ? 0.0 : smoothstep(1.25, 2.2, minR));
  color += vec3(0.14, 0.36, 0.80) * outerHalo;

  // Seamless bottom transition into #090f20
  float bottomFade = smoothstep(0.0, 0.14, vUv.y);
  color = mix(vec3(0.005, 0.009, 0.022), color, 0.32 + 0.68 * bottomFade);

  // Filmic tonemapping + sRGB encoding
  color = acesToneMap(color * 1.18);
  color = pow(max(color, vec3(0.0001)), vec3(1.0 / 2.2));

  // Triangular-PDF 8-bit dithering to eliminate dark-space color banding
  float dither = (hash12(gl_FragCoord.xy) + hash12(gl_FragCoord.xy + 17.3) - 1.0) / 255.0;
  color = clamp(color + dither, 0.0, 1.0);

  gl_FragColor = vec4(color, 1.0);
}
`;
}

export const PARTICLES_VERTEX_SHADER = `
precision highp float;

attribute vec4 aOrbit;   // x: radius, y: inclination, z: initialPhase, w: angularSpeed
attribute vec3 aStyle;   // x: size, y: warmth (0=blue, 1=gold), z: seed

uniform vec2 uResolution;
uniform float uTime;
uniform vec2 uCenterOffset;
uniform float uViewScale;
uniform float uCameraDist;
uniform vec2 uCursor;
uniform float uCursorActive;
uniform float uPixelRatio;

varying float vWarmth;
varying float vAlpha;

void main() {
  float rad = aOrbit.x;
  float incl = aOrbit.y;
  float angle = aOrbit.z + uTime * aOrbit.w;

  // 3D tilted orbital position around the black hole
  float cx = cos(angle) * rad;
  float cz = sin(angle) * rad;
  float cy = sin(angle + aStyle.z * 6.28318) * rad * incl;
  vec3 worldPos = vec3(cx, cy, cz);

  // Match Pass 1 camera basis identically
  float yaw = -uCursor.x * 0.115 * uCursorActive;
  float pitch = 0.225 + uCursor.y * 0.085 * uCursorActive;
  float roll = -0.175 + uCursor.x * 0.028 * uCursorActive;

  float cp = cos(pitch);
  float sp = sin(pitch);
  float cyaw = cos(yaw);
  float syaw = sin(yaw);

  vec3 camPos = vec3(syaw * cp, sp, cyaw * cp) * uCameraDist;
  vec3 forward = normalize(-camPos);
  vec3 right = normalize(cross(forward, vec3(0.0, 1.0, 0.0)));
  vec3 up = cross(right, forward);

  float cr = cos(roll);
  float sr = sin(roll);
  vec3 rRight = right * cr + up * sr;
  vec3 rUp = -right * sr + up * cr;

  vec3 rel = worldPos - camPos;
  float depth = dot(rel, forward);
  if (depth <= 0.5) {
    gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
    gl_PointSize = 0.0;
    vAlpha = 0.0;
    vWarmth = aStyle.y;
    return;
  }

  float focalLen = 1.42;
  vec2 proj = vec2(dot(rel, rRight), dot(rel, rUp)) * (focalLen / depth);

  // Analytic event-horizon occlusion & subtle lensing bend for particles behind the shadow
  vec3 toBh = -camPos;
  float bhDepth = dot(toBh, forward);
  vec3 rayToPart = normalize(rel);
  float closestT = max(0.0, dot(toBh, rayToPart));
  float impactDist = length(toBh - rayToPart * closestT);

  float occlusion = 1.0;
  if (depth > bhDepth) {
    occlusion = smoothstep(2.45, 2.85, impactDist);
    float lensDelta = max(impactDist - 2.58, 0.0) * 1.15;
    float lensPush = exp(-(lensDelta * lensDelta)) * 0.065;
    proj += normalize(proj + vec2(0.0001)) * lensPush;
  }

  float aspect = uResolution.x / max(uResolution.y, 1.0);
  vec2 uv = uCenterOffset + (proj / uViewScale) / vec2(aspect, 1.0);

  // Subtle cursor-proximity swirl / gravitational nudge
  vec2 cursorUv = uCursor * 0.5 + 0.5;
  vec2 diff = (uv - cursorUv) * vec2(aspect, 1.0);
  float cursorDist = length(diff);
  if (uCursorActive > 0.001 && cursorDist < 0.34 && cursorDist > 0.0001) {
    float influence = (1.0 - cursorDist / 0.34);
    influence = influence * influence * uCursorActive * 0.032;
    vec2 radialDir = diff / cursorDist;
    vec2 swirlDir = vec2(-radialDir.y, radialDir.x);
    vec2 shift = (swirlDir * 0.72 - radialDir * 0.28) * influence;
    uv += shift / vec2(aspect, 1.0);
  }

  vec2 ndc = uv * 2.0 - 1.0;
  gl_Position = vec4(ndc, 0.0, 1.0);

  float perspectiveScale = clamp(15.5 / depth, 0.65, 1.45);
  float twinkle = 0.70 + 0.30 * sin(uTime * 0.95 + aStyle.z * 19.0);
  float edgeFade = smoothstep(0.0, 0.08, uv.x) * smoothstep(1.0, 0.92, uv.x)
    * smoothstep(0.0, 0.08, uv.y) * smoothstep(1.0, 0.92, uv.y);

  gl_PointSize = clamp(aStyle.x * perspectiveScale * uPixelRatio, 1.5, 7.5);
  vWarmth = aStyle.y;
  vAlpha = occlusion * twinkle * edgeFade * 0.58;
}
`;

export const PARTICLES_FRAGMENT_SHADER = `
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif

varying float vWarmth;
varying float vAlpha;

void main() {
  if (vAlpha <= 0.005) {
    discard;
  }

  vec2 d = gl_PointCoord - 0.5;
  float r2 = dot(d, d);
  if (r2 > 0.25) {
    discard;
  }

  float core = exp(-r2 * 22.0);
  float halo = exp(-r2 * 7.5) * 0.36;
  float intensity = core + halo;

  vec3 blueSpark = vec3(0.68, 0.87, 1.0);
  vec3 goldSpark = vec3(0.98, 0.78, 0.42);
  vec3 color = mix(blueSpark, goldSpark, vWarmth);

  gl_FragColor = vec4(color * intensity, intensity * vAlpha);
}
`;
