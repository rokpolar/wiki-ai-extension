import * as THREE from 'three';
import { addReturn, cubic, estimate, fitSplice, turn, type Check } from './cableSplice';
import type { StorageRoute } from './cableStorage';
import type { CableRoute } from './cableRouter3D';

type V = THREE.Vector3;
const axes = ['x', 'y', 'z'] as const;
const directions = axes.flatMap(axis => {
  const v = new THREE.Vector3();
  v[axis] = 1;
  return [v, v.clone().negate()];
});

/** Fit one to three turns. The distance between adjacent turns can
 * change without shrinking a bend. For three lanes the two turns straddle
 * the origin. For four, two turns share the far edge of the pocket. */
function lanes(a: V, u: V, b: V, v: V, origin: V, f: V, side: V, r: number, count: 1 | 2 | 3,
  budget: number, bounds: THREE.Box3, clear: Check, radius: number) {
  const back = f.clone().negate();
  const exit = count === 2 ? f : back;
  const outer = origin.clone().addScaledVector(side, 2 * count * r);
  if (count > 1 && (!bounds.containsPoint(origin) || !bounds.containsPoint(outer))) return;
  const arcs = count * Math.PI * r;
  const build = (d: number) => {
    const p = origin.clone().addScaledVector(f, d);
    const q = outer.clone().addScaledVector(exit, -d);
    const enter = cubic(a, u, p, f, a.distanceTo(p) * .4);
    const leave = cubic(q, exit, b, v, q.distanceTo(b) * .4);
    return { enter, leave, length: arcs + (count === 1 ? 0 : 2 * d) + estimate(enter) + estimate(leave) };
  };
  let lo = .006, hi = (budget - arcs) / 2;
  if (lo >= hi || build(lo).length > budget) return;
  for (let n = 0; n < 10; n++) {
    const d = (lo + hi) / 2;
    if (build(d).length < budget) lo = d;
    else hi = d;
  }
  const d = (lo + hi) / 2;
  const { enter, leave } = build(d);
  if (!clear(enter.v3, enter.v3) || !clear(leave.v0, leave.v0)) return;
  const centers = [];
  for (let i = 0; i < count; i++) {
    const offset = i === 1 ? (count === 2 ? -d : 0) : d;
    const center = origin.clone().addScaledVector(side, (1 + 2 * i) * r).addScaledVector(f, offset);
    const nose = center.clone().addScaledVector(f, i === 1 ? -r : r);
    if (!clear(nose, nose)) return;
    centers.push(center);
  }
  for (const c of [enter, leave]) for (const t of [.5, .25, .75, .1, .9]) {
    const p = c.getPoint(t);
    if (!clear(p, p)) return;
  }
  const path = new THREE.CurvePath<V>();
  path.add(enter);
  turn(path, centers[0], f, side, r);
  const start = centers[0].clone().addScaledVector(side, r);
  let waist: THREE.Matrix4 | undefined;
  if (count === 3) {
    // The two inside runs are opposite and can share a strap. Pull them
    // together and let them bow slightly towards the nearest panel.
    const end = centers[2].clone().addScaledVector(side, -r);
    const lateral = f.clone().cross(side);
    const toward = origin.clone().sub(bounds.getCenter(new THREE.Vector3())).dot(lateral);
    const offset = lateral.multiplyScalar(Math.sign(toward) * Math.min(.005, d * .06));
    waist = addReturn(path, start, end, back, side, d, radius, offset);
    turn(path, centers[2], f, side, r);
  } else if (count === 2) {
    path.add(new THREE.LineCurve3(start, centers[1].clone().addScaledVector(side, -r)));
    turn(path, centers[1], back, side, r);
  }
  path.add(leave);
  return { path, waist };
}

/** A diagonal turn can bridge two short takeoffs even when there is no
 * straight section long enough for the transverse return in spanFold. */
const diagonals: V[] = [];
for (const x of [-1, 0, 1]) for (const y of [-1, 0, 1]) for (const z of [-1, 0, 1]) {
  if (x*x + y*y + z*z > 1) diagonals.push(new THREE.Vector3(x, y, z).normalize());
}

interface Placement {
  origin: V;
  forward: V;
  side: V;
  r: number;
}

function* placements(a: V, b: V, u: V, v: V, turns: 1 | 2 | 3, gap: number): Generator<Placement> {
  const chord = b.clone().sub(a);
  const axes = turns === 1 ? [...directions, ...diagonals] : directions.slice();
  axes.sort((f, g) => g.dot(u) - f.dot(u));
  for (const forward of axes) {
    if (u.dot(forward) < -.72 || v.dot(forward) * (turns === 2 ? 1 : -1) < -.8) continue;
    if (turns === 1) {
      const center = a.clone().lerp(b, .5);
      const across = chord.clone().addScaledVector(forward, -forward.dot(chord)).normalize();
      if (across.lengthSq() < .99) continue;
      for (const r of [.018, .026, .012]) for (const roll of [0, Math.PI / 2, -Math.PI / 2]) {
        if (r < gap) continue;
        const side = across.clone().applyAxisAngle(forward, roll);
        yield { origin: center.clone().addScaledVector(side, -r), forward, side, r };
      }
      continue;
    }
    const center = turns === 3 ? a : a.clone().addScaledVector(forward, chord.dot(forward) / 2);
    for (const r of [.012, .010, .015]) for (const side of directions) {
      if (r < gap || forward.dot(side) !== 0) continue;
      const normal = forward.clone().cross(side);
      for (const offset of [.028, -.028, .014, -.014, 0]) for (const drift of [0, -r, r]) {
        const anchor = center.clone().addScaledVector(normal, offset).addScaledVector(side, drift);
        for (const advance of turns === 3 ? [0, .015] : [0, .020, -.020]) {
          yield { origin: anchor.clone().addScaledVector(forward, advance), forward, side, r };
        }
      }
    }
  }
}

/** Prefer a clear seat for a strap. A third strand near the waist can trap
 * the latch even when the two centre lines themselves are well separated. */
function waistClearance(waist: THREE.Matrix4, points: V[]) {
  const inverse = waist.clone().invert(), p = new THREE.Vector3();
  let gap = .040;
  for (let i = 0; i < points.length; i += 4) {
    p.copy(points[i]).applyMatrix4(inverse);
    if (Math.abs(p.z) > .010 || (Math.abs(p.y) < .005 && Math.abs(p.x) < .016)) continue;
    gap = Math.min(gap, Math.hypot(p.x, p.y));
  }
  return gap;
}

/** Search beside the original lead when the PSU face and a transverse U
 * cannot take up the slack. Bound work by checks, never wall time, so the
 * result does not change between the browser and an offline export. */
export function pocketFold(route: CableRoute, bounds: THREE.Box3, target: number, clear: Check): StorageRoute | undefined {
  const { samples: s, radius } = route;
  const length = route.curve.getLength(), slack = target - length;
  if (!Number.isFinite(slack) || slack < .080 || length < .090 || radius < .003 || bounds.isEmpty()) return;
  const at = (d: number) => Math.round(d * (s.length - 1) / length);
  if (at(.026) < 12) return;
  const tangent = (i: number) => s[i + 1].clone().sub(s[i - 1]).normalize();
  const gap = Math.max(.009, radius * 1.4);
  const order: (1 | 2 | 3)[] = slack > .35 ? [3, 2] : slack > .20 ? [2, 1, 3] : [1, 2, 3];
  for (const count of order) {
    let trials = 0, detailed = 0, accepted = 0, bestScore = -Infinity;
    let best: StorageRoute | undefined;
    const starts = count === 1 ? [.026, .033, .048, length / 2] :
      count === 2 ? [.048, .033, .060] : [.033, .048, .060];
    const ends = count === 1 ? [.026, .085, .048] : [.085, .060, .035, .10];
    search: for (const start of starts) for (const end of ends) {
      const i = at(start), j = s.length - 1 - at(end);
      if (j - i < at(.018)) continue;
      const a = s[i], b = s[j], u = tangent(i), v = tangent(j);
      const budget = slack + length * (j - i) / (s.length - 1);
      for (const { origin, forward, side, r } of placements(a, b, u, v, count, gap)) {
        if (++trials > 3600 || detailed >= 100) break search;
        const form = lanes(a, u, b, v, origin, forward, side, r, count, budget, bounds, clear, radius);
        if (!form) continue;
        detailed++;
        const fit = fitSplice(route, i, j, form.path, target, gap, clear);
        if (!fit) continue;
        const score = (form.waist ? waistClearance(form.waist, fit.points) : 0) - Math.abs(fit.len - target);
        if (score > bestScore) {
          best = { ...route, storage: count === 1 ? 'return' : 'pocket', curve: fit.path, samples: fit.points, waist: form.waist };
          bestScore = score;
        }
        if (count !== 3 || ++accepted >= 4 || score > .029) break search;
      }
    }
    if (best) return best;
  }
}
