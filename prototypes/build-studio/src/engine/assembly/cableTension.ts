import * as THREE from 'three';
import { SAMPLE_STEP, minBendRadiusOk, type CableRoute } from './cableRouter3D';
import { separated, type Check } from './cableSplice';

type V = THREE.Vector3;

function distance(points: V[], first = 0, last = points.length - 1) {
  let length = 0;
  for (let i = first; i < last; i++) length += points[i].distanceTo(points[i + 1]);
  return length;
}

function straighten(points: V[], i: number, j: number, a: V, b: V) {
  for (let n = i + 1; n < j; n++) points[n].lerpVectors(a, b, (n - i) / (j - i));
}

/** Take up the detours left by the routing grid. Where a direct segment is
 * obstructed, try bypassing the corner on either side in the chassis frame. */
function pull(points: V[], bounds: THREE.Box3, clear: Check, reverse: boolean) {
  if (reverse) points.reverse();
  for (const width of [14, 10, 7, 4, 2]) {
    for (let i = 0; i < points.length - 2; i += Math.max(1, Math.floor(width / 3))) {
      const j = Math.min(points.length - 1, i + width);
      const a = points[i], b = points[j];
      let shortest = distance(points, i, j);
      if (a.distanceTo(b) + .00005 >= shortest) continue;
      if (clear(a, b)) {
        straighten(points, i, j, a, b);
        continue;
      }
      const mid = (i + j) >> 1;
      const goal = a.clone().lerp(b, (mid - i) / (j - i));
      let best: V | undefined;
      const tryCorner = (q: V) => {
        const d = a.distanceTo(q) + b.distanceTo(q);
        if (d < shortest - .00001 && bounds.containsPoint(q) && clear(q, q) && clear(q, a) && clear(q, b)) {
          shortest = d;
          best = q;
        }
      };
      for (const mix of [.75, .5, .25, 0]) {
        const p = points[mid].clone().lerp(goal, mix);
        tryCorner(p);
        for (const axis of ['x', 'y', 'z'] as const) for (const offset of [.005, -.005, .009, -.009, .014, -.014]) {
          const q = p.clone();
          q[axis] += offset;
          tryCorner(q);
        }
      }
      if (best) {
        points[mid].copy(best);
        straighten(points, i, mid, a, best);
        straighten(points, mid, j, best, b);
      }
    }
  }
  if (reverse) points.reverse();
}

/** Chaikin subdivision keeps a tensioned corner round without a spline overshoot. */
function roundCorners(points: V[]) {
  const result = [points[0]];
  for (let i = 1; i < points.length; i++) {
    const a = points[i - 1], b = points[i];
    result.push(a.clone().lerp(b, .25), a.clone().lerp(b, .75));
  }
  result.push(points[points.length - 1]);
  return result;
}

/** Shorten an overlong route between fixed strain reliefs. Preserve a little
 * clearance at corners by limiting the pull. Recheck the complete swept curve,
 * including the transition to each unchanged socket, after smoothing. */
export function tightenRoute(route: CableRoute, bounds: THREE.Box3, target: number, clear: Check): CableRoute | undefined {
  const { samples: s, radius } = route;
  const length = route.curve.getLength();
  if (!Number.isFinite(target) || target <= 0 || length <= target + .003 || length < .080 ||
    radius <= 0 || s.length < 50 || s[0].distanceTo(s[s.length - 1]) > target + .003) return;
  const at = (d: number) => Math.round(d * (s.length - 1) / length);
  const start = at(.023), join = at(.004);
  const gap = Math.max(.009, 1.4 * radius);
  for (const pitch of [.012, .016]) for (const reserve of [.027, .015, .035, .048]) {
    const stop = s.length - 1 - at(reserve);
    const fixed = length * (start + s.length - 1 - stop) / (s.length - 1);
    const step = at(pitch);
    if (start <= join || !step || stop <= start || fixed + s[start].distanceTo(s[stop]) > target + .003) continue;
    const original = [s[start]];
    for (let i = start + step; i < stop - at(pitch * .45); i += step) original.push(s[i]);
    original.push(s[stop]);
    const pulled = original.map(p => p.clone());
    for (const reverse of [false, true]) {
      pull(pulled, bounds, clear, reverse);
      if (distance(pulled) + fixed > target + .006) continue;
      const blend = (t: number) => original.map((p, i) => p.clone().lerp(pulled[i], t));
      let lo = 0, hi = 1;
      for (let n = 0; n < 10; n++) {
        const t = (lo + hi) / 2;
        if (distance(blend(t)) + fixed < target) hi = t;
        else lo = t;
      }
      // Keep a long sleeve when possible. A short sleeve uses a longer
      // transition so the last control segment still meets the exit smoothly.
      const from = start - join, to = stop + at(reserve > .020 ? .004 : .006);
      const middle = roundCorners(roundCorners([s[from], ...blend(hi * .95), s[to]]));
      const spline = new THREE.CatmullRomCurve3([...s.slice(0, from), ...middle, ...s.slice(to + 1)]);
      spline.arcLengthDivisions = s.length * 2;
      const curve = new THREE.CurvePath<V>();
      curve.add(spline);
      const len = curve.getLength();
      if (Math.abs(len - target) > .003) continue;
      const samples = curve.getSpacedPoints(Math.ceil(len / SAMPLE_STEP));
      const end = samples.length - (s.length - to);
      if (!minBendRadiusOk(samples.slice(from - join, end + join + 1), gap) ||
        !samples.every((p, i) => !i || clear(samples[i - 1], p)) ||
        !separated(samples, radius, from, end)) continue;
      return { ...route, curve, samples };
    }
  }
}
