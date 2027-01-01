import * as THREE from 'three';
import { SAMPLE_STEP, type CableObstacle, type CableRoute } from './cableRouter3D';

type Vec = THREE.Vector3;
const axes = ['x', 'y', 'z'] as const;

/** Long edges of the PSU and board are supports. Ignore small details, fans and hot fin stacks. */
export function supportRails(obstacles: readonly CableObstacle[], bounds: THREE.Box3): THREE.Line3[] {
  const rails: THREE.Line3[] = [];
  for (const key of ['psu', 'mobo']) {
    const body = new THREE.Box3();
    for (const o of obstacles) if (o.key === key) body.union(o.box);
    if (body.isEmpty()) continue;
    for (const axis of axes) {
      if (body.max[axis] - body.min[axis] < .065) continue;
      const [u, v] = axes.filter(a => a !== axis);
      for (const a of [body.min, body.max]) for (const b of [body.min, body.max]) {
        const start = body.min.clone();
        start[u] = a[u];
        start[v] = b[v];
        const end = start.clone();
        end[axis] = body.max[axis];
        if (bounds.intersectsBox(new THREE.Box3(start, end))) rails.push(new THREE.Line3(start, end));
      }
    }
  }
  return rails;
}

/** Only follow other power bundles over parallel runs. Never draw a crossing toward its intersection. */
export function bundleGuides(others: readonly CableRoute[]): THREE.Line3[] {
  const guides: THREE.Line3[] = [];
  for (const route of others) {
    if (route.radiusAt || route.radius < .003) continue;
    const p = route.samples;
    const stride = Math.round(.016 / SAMPLE_STEP);
    for (let i = stride; i + stride * 2 < p.length; i += stride) guides.push(new THREE.Line3(p[i], p[i + stride]));
  }
  return guides;
}

/**
 * Relax the free span after routing. A short chain of elastic segments can settle
 * beside another harness or round a corner without pulling the ends out of their
 * housings. A moved segment must still clear both neighbours. The caller checks
 * the complete swept strands and combs before replacing the original.
 */
export function dressBundle(
  route: CableRoute, rails: THREE.Line3[], others: readonly CableRoute[],
  clear: (a: Vec, b: Vec) => boolean, gather = false,
): CableRoute | undefined {
  const length = route.curve.getLength();
  if (length < .09) return;
  const count = Math.ceil(length / .006);
  const original = route.curve.getSpacedPoints(count);
  const chain = original.map(p => p.clone());
  // A sustained parallel run can share a channel. Reserve the full radius
  // of both bundles, including the one already settled in this channel.
  const lanes = new Map<THREE.Line3, number>();
  const guides = others.flatMap(other => {
    const parts = bundleGuides([other]);
    if (gather) for (const line of parts) lanes.set(line, other.radius);
    return parts;
  });
  guides.push(...rails);
  const near = new THREE.Vector3();
  const direction = new THREE.Vector3();
  const bias = original.map((p, i) => {
    const delta = new THREE.Vector3();
    if (!i || i === count) return delta;
    const tangent = original[i+1].clone().sub(original[i-1]).normalize();
    let best = .032;
    for (const guide of guides) {
      const alignment = Math.abs(guide.delta(direction).normalize().dot(tangent));
      if (alignment < .74) continue;
      guide.closestPointToPoint(p, true, near);
      const distance = near.distanceTo(p);
      const adjacent = lanes.get(guide);
      if (adjacent && alignment < .92) continue;
      const score = distance + (1 - alignment) * .025 - (adjacent ? .010 : 0);
      if (score >= best) continue;
      best = score;
      delta.subVectors(near, p);
      delta.addScaledVector(tangent, -delta.dot(tangent));
      const spacing = route.radius + (adjacent ? adjacent + .0015 : .002);
      delta.setLength(Math.min(adjacent ? .019 : .012, Math.max(0, delta.length() - spacing)));
    }
    return delta;
  });
  const candidate = new THREE.Vector3();
  const pinned = Math.ceil(.025 * count / length);
  for (let pass = 0; pass < 16; pass++) {
    for (let j = pinned; j <= count - pinned; j++) {
      const i = pass % 2 ? count - j : j;
      const a = chain[i-1], b = chain[i+1], p = chain[i];
      // Tension smooths tight turns. The weak rest spring keeps the run in its chosen passage.
      candidate.lerpVectors(a, b, .5).lerp(original[i], .06).addScaledVector(bias[i], .11);
      candidate.lerp(p, .35);
      if (candidate.distanceToSquared(p) < 1e-10) continue;
      if (clear(a, candidate) && clear(candidate, b)) p.copy(candidate);
    }
  }
  // A spline can overshoot the last clear chord. Reduce the pull before giving up.
  // Keep dense controls at the plug ends to preserve short, angled takeoffs.
  const points = route.samples;
  const cut = Math.round((pinned - 1) / count * (points.length - 1));
  for (const scale of [1, .6, .3]) {
    const curve = new THREE.CurvePath<Vec>();
    const moved = chain.slice(pinned, count - pinned + 1).map((p, i) =>
      original[i + pinned].clone().lerp(p, scale));
    const controls = [...points.slice(0, cut + 1), ...moved, ...points.slice(-cut - 1)];
    const smooth = new THREE.CatmullRomCurve3(controls);
    smooth.arcLengthDivisions = Math.ceil(length / SAMPLE_STEP) * 2;
    curve.add(smooth);
    const newLength = curve.getLength();
    if (newLength > length * 1.05 || newLength < length * .90) continue;
    const samples = curve.getSpacedPoints(Math.ceil(newLength / SAMPLE_STEP));
    if (samples.every((p, i) => !i || clear(samples[i - 1], p))) return { ...route, curve, samples };
  }
}
