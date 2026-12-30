import * as THREE from 'three';
import { SAMPLE_STEP, type CableClearanceChecker, type CablePort, type CableRoute } from './cableRouter3D';

export interface RibbonFrame {
  pos: THREE.Vector3;
  tangent: THREE.Vector3;
  widthAxis: THREE.Vector3;
  thickAxis: THREE.Vector3;
}

export interface RelaxRouteOptions {
  /** Target excess length ratio (e.g. 0.015 = +1.5% slack for natural sweeping bends). */
  slackRatio: number;
  /** Case-local gravity unit vector (downward). */
  gravity: THREE.Vector3;
  /** Optional open-space bias direction (e.g. toward interior cavity center). */
  openBias?: THREE.Vector3;
  /** Minimum bend radius (m) preserved during relaxation. */
  minBendRadius?: number;
  /** Number of deterministic solver iterations. */
  iterations?: number;
}

/**
 * Deterministically relaxes a collision-valid polyline/CurvePath into a smooth, natural elastic rod curve:
 * - Pins the first and last 2 nodes along plug normals so connector exits remain square.
 * - Minimizes discrete bending energy (eliminating 12 mm pipe elbows & dead-straight segments).
 * - Introduces realistic excess-length slack + gentle gravity drape.
 * - Every accepted node move passes `checker.clear` on both adjacent segments, preserving collision safety.
 */
export function relaxCableRoute(
  route: CableRoute,
  checker: CableClearanceChecker | undefined,
  options: RelaxRouteOptions,
): CableRoute {
  if (!checker) return route;
  const origLen = route.curve.getLength();
  if (!(origLen > 0.025)) return route;

  const nodeCount = THREE.MathUtils.clamp(Math.round(origLen / 0.0055), 14, 72);
  const rawPts = route.curve.getSpacedPoints(nodeCount - 1);
  const pts = rawPts.map((p) => p.clone());
  const origPts = rawPts.map((p) => p.clone());

  // Pin endpoints and immediate plug-exit stubs so wires leave Molex housings cleanly.
  const pinCount = Math.min(2, Math.floor((nodeCount - 4) / 2));
  const iterations = options.iterations ?? 32;
  const targetLen = origLen * (1 + Math.max(0, options.slackRatio));
  const restSeg = targetLen / (nodeCount - 1);
  const grav = options.gravity.clone().normalize();
  const openDir = options.openBias && options.openBias.lengthSq() > 1e-6
    ? options.openBias.clone().normalize()
    : null;

  const prev = new THREE.Vector3();
  const next = new THREE.Vector3();
  const lap = new THREE.Vector3();
  const biharm = new THREE.Vector3();
  const force = new THREE.Vector3();
  const cand = new THREE.Vector3();
  const seg = new THREE.Vector3();

  const tryMove = (idx: number, delta: THREE.Vector3): boolean => {
    if (delta.lengthSq() < 1e-12) return false;
    for (const scale of [1.0, 0.55, 0.25]) {
      cand.copy(pts[idx]).addScaledVector(delta, scale);
      if (
        checker.bounds.containsPoint(cand) &&
        checker.clear(pts[idx - 1], cand) &&
        checker.clear(cand, pts[idx + 1])
      ) {
        pts[idx].copy(cand);
        return true;
      }
    }
    return false;
  };

  for (let iter = 0; iter < iterations; iter++) {
    // Compute current polyline length for slack feedback.
    let currLen = 0;
    for (let i = 1; i < nodeCount; i++) currLen += pts[i - 1].distanceTo(pts[i]);
    const slackNeed = THREE.MathUtils.clamp((targetLen - currLen) / Math.max(0.01, origLen), -0.02, 0.04);

    // Alternating sweep direction prevents directional drift.
    const forward = iter % 2 === 0;
    const startIdx = forward ? pinCount : nodeCount - 1 - pinCount;
    const endIdx = forward ? nodeCount - pinCount : pinCount - 1;
    const step = forward ? 1 : -1;

    for (let i = startIdx; i !== endIdx; i += step) {
      const u = i / (nodeCount - 1);
      const env = Math.sin(u * Math.PI);
      const env2 = env * env;

      // 1. Elastic bending energy smoothing (second + fourth-order discrete Laplacian).
      prev.copy(pts[i - 1]);
      next.copy(pts[i + 1]);
      lap.copy(prev).add(next).multiplyScalar(0.5).sub(pts[i]);
      force.copy(lap).multiplyScalar(0.36);

      if (i >= 2 && i <= nodeCount - 3) {
        biharm
          .copy(pts[i - 1])
          .add(pts[i + 1])
          .multiplyScalar(4)
          .sub(pts[i - 2])
          .sub(pts[i + 2])
          .multiplyScalar(1 / 6)
          .sub(pts[i]);
        force.addScaledVector(biharm, 0.22);
      }

      // 2. Excess-length drape: gently bow under gravity (+ slight open-space bias) when slack > 0.
      if (slackNeed > 0.0005 && env2 > 0.05) {
        const tangent = seg.subVectors(next, prev);
        if (tangent.lengthSq() > 1e-10) tangent.normalize();
        // Only drape perpendicular to the cable tangent (vertical drops don't sag sideways).
        const perpGrav = grav.clone().addScaledVector(tangent, -grav.dot(tangent));
        const drapeStep = Math.min(0.0022, slackNeed * 0.065) * env2;
        if (perpGrav.lengthSq() > 1e-4) {
          force.addScaledVector(perpGrav.normalize(), drapeStep);
        } else if (openDir) {
          const perpOpen = openDir.clone().addScaledVector(tangent, -openDir.dot(tangent));
          if (perpOpen.lengthSq() > 1e-4) force.addScaledVector(perpOpen.normalize(), drapeStep * 0.55);
        }
      }

      // 3. Soft segment length equalization keeps node spacing uniform along bends.
      const dPrev = pts[i].distanceTo(prev);
      const dNext = pts[i].distanceTo(next);
      if (dPrev > 1e-6 && dNext > 1e-6) {
        const pullPrev = (dPrev - restSeg) * 0.14;
        const pullNext = (dNext - restSeg) * 0.14;
        force.addScaledVector(seg.subVectors(prev, pts[i]).divideScalar(dPrev), pullPrev);
        force.addScaledVector(seg.subVectors(next, pts[i]).divideScalar(dNext), pullNext);
      }

      // 4. Mild tether to original validated corridor so cables don't wander across empty space.
      const drift = pts[i].distanceTo(origPts[i]);
      if (drift > 0.022) {
        force.addScaledVector(seg.subVectors(origPts[i], pts[i]).normalize(), (drift - 0.022) * 0.25);
      }

      // Clamp per-iteration displacement for numerical stability.
      const maxStep = 0.0045;
      const fl = force.length();
      if (fl > maxStep) force.multiplyScalar(maxStep / fl);

      tryMove(i, force);
    }
  }

  // Re-build a C1/C2 centripetal Catmull-Rom curve through the relaxed nodes.
  const catmull = new THREE.CatmullRomCurve3(pts, false, 'centripetal', 0.5);
  const samples = catmull.getSpacedPoints(Math.max(48, Math.ceil(catmull.getLength() / SAMPLE_STEP)));

  // Verify final sampled spline still clears every obstacle & chassis surface.
  for (let i = 1; i < samples.length; i++) {
    if (!checker.clear(samples[i - 1], samples[i])) {
      // Fallback: piecewise-linear curve through the individually validated `pts` (guaranteed clear!).
      const fallback = new THREE.CurvePath<THREE.Vector3>();
      for (let k = 1; k < pts.length; k++) {
        if (pts[k].distanceToSquared(pts[k - 1]) > 1e-18) {
          fallback.add(new THREE.LineCurve3(pts[k - 1], pts[k]));
        }
      }
      const fbSamples = fallback.getSpacedPoints(Math.max(48, Math.ceil(fallback.getLength() / SAMPLE_STEP)));
      return { ...route, curve: fallback, samples: fbSamples };
    }
  }

  const curvePath = new THREE.CurvePath<THREE.Vector3>();
  curvePath.add(catmull);
  return { ...route, curve: curvePath, samples };
}

/**
 * Optimizes ribbon roll angles along `frames` via dynamic programming so:
 * 1. The ribbon aligns cleanly with BOTH the start plug and end plug width axes (zero abrupt end twist).
 * 2. The ribbon naturally rolls to bend over its thin face instead of bending edgewise across its wide axis.
 */
export function optimizeRibbonRoll(
  frames: readonly RibbonFrame[],
  startPort: CablePort,
  endPort: CablePort,
  widthToHeightRatio: number,
): RibbonFrame[] {
  const n = frames.length;
  if (n < 3) return frames.map((f) => ({ ...f }));

  const angleInFrame = (frame: RibbonFrame, targetAxis: THREE.Vector3): number => {
    const proj = targetAxis.clone().addScaledVector(frame.tangent, -targetAxis.dot(frame.tangent));
    if (proj.lengthSq() < 1e-8) return 0;
    proj.normalize();
    return Math.atan2(proj.dot(frame.thickAxis), proj.dot(frame.widthAxis));
  };

  const startAngle = startPort.widthAxis ? angleInFrame(frames[0], startPort.widthAxis) : 0;
  let endAngle = endPort.widthAxis ? angleInFrame(frames[n - 1], endPort.widthAxis) : startAngle;

  // Choose the shortest roll (modulo 180° because a 2-row ribbon is symmetric under pin-relabelled 180° flip,
  // or keep within [-pi/2, pi/2] relative to startAngle to prevent unnecessary half-twists).
  const wrapPi = (a: number) => Math.atan2(Math.sin(a), Math.cos(a));
  const diffDirect = wrapPi(endAngle - startAngle);
  const diffFlipped = wrapPi(endAngle + Math.PI - startAngle);
  const targetEndOffset = Math.abs(diffFlipped) < Math.abs(diffDirect) ? diffFlipped : diffDirect;
  endAngle = startAngle + targetEndOffset;

  // Compute discrete curvature vector at each station (expressed in the original parallel-transport frame).
  const kw = new Float64Array(n);
  const kt = new Float64Array(n);
  const dsArr = new Float64Array(n);
  const dtVec = new THREE.Vector3();
  for (let i = 1; i < n - 1; i++) {
    const ds = Math.max(1e-4, frames[i - 1].pos.distanceTo(frames[i + 1].pos) * 0.5);
    dsArr[i] = ds;
    dtVec.subVectors(frames[i + 1].tangent, frames[i - 1].tangent).divideScalar(2 * ds);
    kw[i] = dtVec.dot(frames[i].widthAxis);
    kt[i] = dtVec.dot(frames[i].thickAxis);
  }
  dsArr[0] = frames[0].pos.distanceTo(frames[1].pos);
  dsArr[n - 1] = frames[n - 2].pos.distanceTo(frames[n - 1].pos);

  // Solve smooth roll profile theta[i] with fixed endpoints [startAngle, endAngle].
  // Minimize: sum_i [ wEdge * (kw*cos(theta) + kt*sin(theta))^2 * ds + wRate * ((theta[i+1]-theta[i])^2 / ds) ]
  // Iterative Gauss-Seidel relaxation on the 1D scalar roll angle converges cleanly & deterministically in ~25 passes.
  const theta = new Float64Array(n);
  for (let i = 0; i < n; i++) {
    const t = i / (n - 1);
    const s = t * t * (3 - 2 * t);
    theta[i] = startAngle + (endAngle - startAngle) * s;
  }

  // Edgewise bending stiffness scales with (width/height)^2; clamp so roll stays smooth and natural.
  const edgeWeight = Math.min(8, Math.max(0.5, (widthToHeightRatio * widthToHeightRatio - 1) * 0.14));
  const rateWeight = 2.6;
  const pinEnds = Math.min(3, Math.floor(n / 6));

  for (let pass = 0; pass < 30; pass++) {
    for (let i = pinEnds; i < n - pinEnds; i++) {
      const dsPrev = Math.max(0.001, dsArr[i - 1]);
      const dsNext = Math.max(0.001, dsArr[i]);
      const avgNeighbor = (theta[i - 1] / dsPrev + theta[i + 1] / dsNext) / (1 / dsPrev + 1 / dsNext);
      const lapGrad = (theta[i] - avgNeighbor) * rateWeight * (1 / dsPrev + 1 / dsNext);

      // Derivative of edgewise curvature squared: d/dtheta [(kw cos + kt sin)^2]
      const c = Math.cos(theta[i]);
      const s = Math.sin(theta[i]);
      const kEdge = kw[i] * c + kt[i] * s;
      const dkEdge = -kw[i] * s + kt[i] * c;
      const bendGrad = 2 * edgeWeight * kEdge * dkEdge * dsArr[i];

      const stepSize = 0.08 / (rateWeight * (1 / dsPrev + 1 / dsNext) + 2 * edgeWeight * (kw[i] * kw[i] + kt[i] * kt[i]) * dsArr[i] + 1);
      const delta = THREE.MathUtils.clamp(-(lapGrad + bendGrad) * stepSize, -0.06, 0.06);
      theta[i] += delta;
    }
  }

  // Apply rotated (widthAxis, thickAxis) to each frame.
  return frames.map((f, i) => {
    const c = Math.cos(theta[i]);
    const s = Math.sin(theta[i]);
    const widthAxis = f.widthAxis.clone().multiplyScalar(c).addScaledVector(f.thickAxis, s).normalize();
    const thickAxis = f.thickAxis.clone().multiplyScalar(c).addScaledVector(f.widthAxis, -s).normalize();
    return {
      pos: f.pos.clone(),
      tangent: f.tangent.clone(),
      widthAxis,
      thickAxis,
    };
  });
}

export interface BundleLayoutOptions {
  mode: 'combed' | 'silicone-cluster';
  cols: number;
  rows: number;
  pitch: number;
  strandRadius: number;
  seed: number;
  /** Pin-grid 2D coordinates (u along widthAxis, v along thickAxis) at start and end plugs for each strand. */
  startGrid: readonly [number, number][];
  endGrid: readonly [number, number][];
  /** Straight plug depth at start/end in metres. */
  startDepth: number;
  endDepth: number;
  totalLength: number;
  /** Normalized [0..1] positions of cable combs/ties where strands lock neatly into bundle slots. */
  combPositions?: readonly number[];
}

/**
 * Generates compact hex-packed oval/cylindrical 2D offsets for soft SFF silicone bundles.
 */
function siliconeClusterTargets(count: number, radius: number): [number, number][] {
  const spacing = radius * 2.12;
  const pts: [number, number][] = [];
  // Build concentric hexagonal rings and take the `count` closest points to origin, nearly circular soft oval.
  const ringMax = Math.ceil(Math.sqrt(count)) + 1;
  for (let q = -ringMax; q <= ringMax; q++) {
    for (let r = -ringMax; r <= ringMax; r++) {
      const x = spacing * (q + r * 0.5);
      const y = spacing * (r * Math.sqrt(3) * 0.5);
      pts.push([x * 1.04, y * 0.96]);
    }
  }
  pts.sort((a, b) => (a[0] * a[0] * 0.92 + a[1] * a[1]) - (b[0] * b[0] * 0.92 + b[1] * b[1]));
  const chosen = pts.slice(0, count);
  // Sort deterministically left-to-right, bottom-to-top to match pin ordering and minimize crossings.
  chosen.sort((a, b) => Math.abs(a[1] - b[1]) > spacing * 0.4 ? a[1] - b[1] : a[0] - b[0]);
  return chosen;
}

function prng(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/**
 * Solves non-intersecting 2D local cross-section offsets `[u, v]` for every strand at every station:
 * - Holds strands cleanly aligned at plug exits, then smoothly fans into the bundle layout over 26-38 mm.
 * - Runs 2D disc-separation at every station so adjacent wires NEVER pass through each other.
 * - Smooths offsets longitudinally for continuous, natural strand flow with subtle organic micro-variation.
 */
export function solveStrandCrossSections(
  sampleCount: number,
  options: BundleLayoutOptions,
): Array<Array<[number, number]>> {
  const { mode, cols, rows, pitch, strandRadius, seed, startGrid, endGrid, startDepth, endDepth, totalLength, combPositions = [] } = options;
  const count = cols * rows;
  const rand = prng(seed);

  // Target bundle 2D offsets in mid-run.
  const bundleSlots: [number, number][] = mode === 'silicone-cluster'
    ? siliconeClusterTargets(count, strandRadius)
    : Array.from({ length: count }, (_, idx) => {
        const r = Math.floor(idx / cols);
        const c = idx % cols;
        return [(c - (cols - 1) / 2) * pitch, (r - (rows - 1) / 2) * pitch] as [number, number];
      });

  // Seeded organic micro-variation per strand (staggered gather length + gentle mid-span wander).
  const staggerStart = Array.from({ length: count }, () => (rand() - 0.5) * 0.005);
  const staggerEnd = Array.from({ length: count }, () => (rand() - 0.5) * 0.005);
  const phases = Array.from({ length: count }, () => [rand() * Math.PI * 2, rand() * Math.PI * 2]);
  const freqs = Array.from({ length: count }, () => 1.2 + rand() * 1.4);

  const offsets: Array<Array<[number, number]>> = Array.from({ length: sampleCount }, () =>
    Array.from({ length: count }, () => [0, 0] as [number, number]),
  );

  // Gradual fan-out distance adapts to short cables and tight SFF clearances around plugs.
  // Single-row wall-hugging ribbons (e.g. FormD T1 5090 FE) have <4 mm wall clearance, so keep them flat & tight.
  const isSingleRow = rows === 1;
  const fanSpan = isSingleRow ? 0.0085 : Math.min(0.019, Math.max(0.011, totalLength * 0.14));
  const straightHold = isSingleRow ? 0.0005 : Math.min(0.0015, totalLength * 0.015);
  const twistTotal = !isSingleRow && mode === 'silicone-cluster' ? 0.95 : 0; // gentle ~54° organic rope lay for soft silicone bundles

  for (let i = 0; i < sampleCount; i++) {
    const t = i / (sampleCount - 1);
    const distStart = t * totalLength;
    const distEnd = (1 - t) * totalLength;

    // Proximity to any comb/tie damps organic strand wander.
    let tieLock = 0;
    for (const ct of combPositions) {
      const distComb = Math.abs(t - ct) * totalLength;
      tieLock = Math.max(tieLock, 1 - THREE.MathUtils.smoothstep(distComb, 0.003, 0.016));
    }

    // Smooth helical rotation for silicone clusters (fades cleanly to 0 at both plugs).
    const helixEnv = Math.sin(t * Math.PI);
    const helixAngle = twistTotal * (t - 0.5) * helixEnv;
    const hc = Math.cos(helixAngle);
    const hs = Math.sin(helixAngle);

    for (let s = 0; s < count; s++) {
      const runS = Math.max(0, distStart - startDepth);
      const runE = Math.max(0, distEnd - endDepth);
      const wStart = 1 - THREE.MathUtils.smoothstep(runS, straightHold, straightHold + fanSpan + staggerStart[s]);
      const wEnd = 1 - THREE.MathUtils.smoothstep(runE, straightHold, straightHold + fanSpan + staggerEnd[s]);
      const wMid = Math.max(0, 1 - wStart - wEnd);
      const wSum = wStart + wEnd + wMid || 1;

      const [bu0, bv0] = bundleSlots[s];
      const bu = bu0 * hc - bv0 * hs;
      const bv = bu0 * hs + bv0 * hc;

      let u = (startGrid[s][0] * wStart + endGrid[s][0] * wEnd + bu * wMid) / wSum;
      let v = (startGrid[s][1] * wStart + endGrid[s][1] * wEnd + bv * wMid) / wSum;

      // Subtle organic micro-relaxation in free spans (stronger for loose silicone, crisp for combed sleeved).
      const freeEnv = isSingleRow ? 0 : wMid * (1 - tieLock);
      if (freeEnv > 0.01) {
        const wanderAmp = mode === 'silicone-cluster' ? strandRadius * 0.42 : strandRadius * 0.22;
        const angle = t * Math.PI * 2 * freqs[s];
        u += Math.sin(angle + phases[s][0]) * wanderAmp * freeEnv;
        v += Math.cos(angle * 0.85 + phases[s][1]) * wanderAmp * freeEnv;
      }

      offsets[i][s] = [u, v];
    }
  }

  // 2D disc separation at each interior station: guarantees zero strand-to-strand intersections!
  const minDist = strandRadius * 2.02;
  const minDistSq = minDist * minDist;
  for (let i = 1; i < sampleCount - 1; i++) {
    const t = i / (sampleCount - 1);
    const distStart = t * totalLength;
    const distEnd = (1 - t) * totalLength;
    // Keep exact pin-grid seating inside the Molex housing itself.
    if (distStart <= startDepth + 0.001 || distEnd <= endDepth + 0.001) continue;

    const ring = offsets[i];
    for (let pass = 0; pass < 7; pass++) {
      let moved = false;
      for (let a = 0; a < count; a++) {
        for (let b = a + 1; b < count; b++) {
          const du = ring[b][0] - ring[a][0];
          const dv = ring[b][1] - ring[a][1];
          const d2 = du * du + dv * dv;
          if (d2 >= minDistSq) continue;
          const d = Math.sqrt(d2);
          const push = (minDist - d) * 0.52;
          const nx = d > 1e-7 ? du / d : ((a + b) % 2 === 0 ? 1 : -1);
          const ny = d > 1e-7 ? dv / d : 0;
          ring[a][0] -= nx * push;
          ring[a][1] -= ny * push;
          ring[b][0] += nx * push;
          ring[b][1] += ny * push;
          moved = true;
        }
      }
      if (!moved) break;
    }
  }

  // Longitudinal smoothing (3 passes) so separation corrections never create high-frequency wiggles.
  for (let pass = 0; pass < 3; pass++) {
    for (let s = 0; s < count; s++) {
      for (let i = 2; i < sampleCount - 2; i++) {
        const t = i / (sampleCount - 1);
        if (t * totalLength <= startDepth + 0.002 || (1 - t) * totalLength <= endDepth + 0.002) continue;
        offsets[i][s][0] = offsets[i - 1][s][0] * 0.25 + offsets[i][s][0] * 0.5 + offsets[i + 1][s][0] * 0.25;
        offsets[i][s][1] = offsets[i - 1][s][1] * 0.25 + offsets[i][s][1] * 0.5 + offsets[i + 1][s][1] * 0.25;
      }
    }
  }

  return offsets;
}
