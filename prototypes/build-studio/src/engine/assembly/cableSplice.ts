import * as THREE from 'three';
import { SAMPLE_STEP, checkBendRadius, type CableRoute } from './cableRouter3D';

type V = THREE.Vector3;
export type Check = (a: V, b: V) => boolean;
export const QUARTER_ARC_HANDLE = 4 / 3 * Math.tan(Math.PI / 8);

export function cubic(a: V, u: V, b: V, v: V, ha: number, hb = ha) {
  return new THREE.CubicBezierCurve3(a, a.clone().addScaledVector(u, ha), b.clone().addScaledVector(v, -hb), b);
}

/** Check non-neighbour portions of the same harness, which aren't in the obstacle index. */
export function separated(points: V[], radius: number, start = 0, end = points.length-1) {
  const stride = Math.max(1, Math.floor(radius * .2 / SAMPLE_STEP));
  const gap = 2 * radius + stride * SAMPLE_STEP;
  const skip = Math.ceil(Math.PI * radius / SAMPLE_STEP);
  for (let i = skip; i < points.length; i += stride) {
    for (let j = 0; j <= i - skip; j += stride) {
      // Do not retest a tight socket elbow wholly within an unchanged end.
      // The splice and all comparisons between new and retained portions remain active.
      if (i <= start || j >= end) continue;
      if (points[i].distanceToSquared(points[j]) < gap * gap) return false;
    }
  }
  return true;
}

/** Approximate the length for the one-dimensional search only. */
export function estimate(curve: THREE.CubicBezierCurve3) {
  let d = 0;
  const p = curve.v0.clone(), q = new THREE.Vector3();
  for (let i = 1; i <= 10; i++) {
    curve.getPoint(i / 10, q);
    d += p.distanceTo(q);
    p.copy(q);
  }
  return d;
}

/** One half turn, approximated by two tangent quarter circles. */
export function turn(path: THREE.CurvePath<V>, center: V, forward: V, across: V, r: number) {
  const nose = center.clone().addScaledVector(forward, r);
  path.add(cubic(center.clone().addScaledVector(across, -r), forward, nose, across, QUARTER_ARC_HANDLE * r));
  path.add(cubic(nose, across, center.clone().addScaledVector(across, r), forward.clone().negate(), QUARTER_ARC_HANDLE * r));
}

/** Gather the two legs of a return at a tie. The perpendicular offset carries
 * both legs towards a support, vanishes at their roots and stops at the nose.
 * Solve the axial length again after adding the bends. */
export function addReturn(path: THREE.CurvePath<V>, start: V, end: V, forward: V, across: V,
  reach: number, radius: number, offset = new THREE.Vector3()) {
  const r = start.distanceTo(end) / 2;
  const pull = reach > .030 ? Math.max(0, Math.min(.004, reach * .1, r - 1.25 * radius)) : 0;
  const mid = start.clone().lerp(end, .5);
  const back = forward.clone().negate();
  const build = (length: number) => {
    const tip = mid.clone().addScaledVector(forward, length).add(offset);
    const waist = mid.clone().lerp(tip, .5);
    const tangent = forward.clone().addScaledVector(offset, 1.5 / length).normalize();
    const outward = start.clone().addScaledVector(forward, length).add(offset);
    const inward = end.clone().addScaledVector(forward, length).add(offset);
    const left = waist.clone().addScaledVector(across, pull - r);
    const right = waist.clone().addScaledVector(across, r - pull);
    const handle = length / 6;
    const legs = [
      cubic(start, forward, left, tangent, handle),
      cubic(left, tangent, outward, forward, handle),
      cubic(inward, back, right, tangent.clone().negate(), handle),
      cubic(right, tangent.clone().negate(), end, back, handle),
    ];
    return { tip, waist, tangent, legs };
  };
  if (pull === 0) {
    path.add(new THREE.LineCurve3(start, start.clone().addScaledVector(forward, reach)));
    turn(path, mid.addScaledVector(forward, reach), forward, across, r);
    path.add(new THREE.LineCurve3(end.clone().addScaledVector(forward, reach), end));
    return;
  }
  let length = reach;
  for (let n = 0; n < 2; n++) {
    const total = build(length).legs.reduce((sum, c) => sum + estimate(c), 0);
    length += reach - total / 2;
  }
  const { tip, waist, tangent, legs } = build(length);
  path.add(legs[0]);
  path.add(legs[1]);
  turn(path, tip, forward, across, r);
  path.add(legs[2]);
  path.add(legs[3]);
  const y = tangent.clone().cross(across).normalize();
  return new THREE.Matrix4().makeBasis(y.clone().cross(tangent), y, tangent).setPosition(waist);
}

/** Keep the original, densely validated segments at the two ends. Fitting
 * another spline here can overshoot a flush segment into a closed panel. */
export class RetainedSpan extends THREE.Curve<V> {
  constructor(private readonly points: V[]) {
    super();
    this.arcLengthDivisions = points.length - 1;
  }
  getPoint(t: number, out = new THREE.Vector3()) {
    const u = t * (this.points.length - 1);
    const i = Math.min(Math.floor(u), this.points.length - 2);
    return out.lerpVectors(this.points[i], this.points[i + 1], u - i);
  }
}

/** Validate the joins, the swept replacement, and its separation from the retained ends. */
export function fitSplice(route: CableRoute, i: number, j: number, inside: THREE.CurvePath<V>,
  target: number, gap: number, clear: Check) {
  const { samples, radius } = route;
  const steps = Math.ceil(inside.getLength() / SAMPLE_STEP);
  if (!(steps > 0) || i < 12 || j + 12 >= samples.length) return;
  const pts: V[] = [];
  const insidePoint = (n: number) => pts[n] ??= inside.getPoint(n / steps);
  // The two 12-sample shoulders include the existing bends on either
  // side of the splice. Evaluate exactly the same stations as the final sweep.
  if (!checkBendRadius(steps + 25, index => {
    const n = index - 12;
    return n < 0 ? samples[i + n] : n > steps ? samples[j + n - steps] : insidePoint(n);
  }, gap)) return;
  for (let n = 1; n <= steps; n++) if (!clear(insidePoint(n - 1), insidePoint(n))) return;
  const path = new THREE.CurvePath<V>();
  path.add(new RetainedSpan(samples.slice(0, i + 1)));
  for (const c of inside.curves) path.add(c);
  path.add(new RetainedSpan(samples.slice(j)));
  const len = path.getLength();
  if (Math.abs(len - target) > .003) return;
  const points = path.getSpacedPoints(Math.ceil(len / SAMPLE_STEP));
  if (!separated(points, radius, i - 2, points.length - (samples.length - j) + 2)) return;
  if (!points.every((pt, n) => !n || clear(points[n - 1], pt))) return;
  return { pts, path, points, len };
}
