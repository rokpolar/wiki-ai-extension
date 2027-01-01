import * as THREE from 'three';
import { addReturn, cubic, estimate, fitSplice, QUARTER_ARC_HANDLE, turn, type Check } from './cableSplice';
import { bundleGuides } from './cableDressing';
import { SAMPLE_STEP, type CableClearanceChecker, type CableRoute } from './cableRouter3D';
import { pocketFold } from './cablePocket';

type V = THREE.Vector3;
export interface StorageRoute extends CableRoute {
  storage: 'back' | 'edge' | 'serpentine' | 'bow' | 'return' | 'pocket';
  /** Origin halfway between the two legs, local Z along the harness. */
  waist?: THREE.Matrix4;
  flatLead?: number;
}

/** Try supported folds first. A centre line can pass while a comb or the
 * flared wires still hit a panel. Resume only if the finished mesh fails. */
export function* foldCandidates(route: CableRoute, target: number, psu: THREE.Box3, box: THREE.Box3,
  others: CableRoute[], { clear, bounds }: CableClearanceChecker): Generator<StorageRoute> {
  const back = storageFold(route, psu, box, target, clear);
  if (back) yield back;
  const edge = outletFold(route, psu, box, target, clear, others);
  if (edge) yield edge;
  const span = spanFold(route, target, clear, psu);
  if (span) yield span;
  const pocket = pocketFold(route, bounds, target, clear);
  if (pocket) yield pocket;
}
const axes = ['x', 'y', 'z'] as const;

/**
 * Fit a return bend along the inward-facing side of a sandwich PSU.
 * The short axis of the PSU determines the side and its outlet determines
 * the insertion direction. Both existing connector takeoffs stay in place.
 * Distances are in metres. No model-specific waypoints.
 */
export function storageFold(
  route: CableRoute, psu: THREE.Box3, bounds: THREE.Box3, target: number, clear: Check,
): StorageRoute | undefined {
  const { radius, samples, curve } = route;
  const length = curve.getLength();
  if (!Number.isFinite(target) || length < .080 || psu.isEmpty() || target - length < .045 || radius < .003) return;
  const size = psu.getSize(new THREE.Vector3());
  const center = psu.getCenter(new THREE.Vector3());
  const port = route.ports[1];
  const depth = axes.find(axis => Math.abs(port.normal[axis]) >= .99);
  if (port.host !== 'psu' || !depth) return;
  const [side, along] = axes.filter(axis => axis !== depth).sort((a, b) => size[a] - size[b]);
  const into = new THREE.Vector3();
  into[depth] = -Math.sign(port.normal[depth]);
  const cross = new THREE.Vector3();
  cross[side] = Math.sign(bounds.getCenter(new THREE.Vector3())[side] - center[side]) || 1;
  const run = new THREE.Vector3();
  run[along] = Math.sign(port.position[along] - route.ports[0].position[along]) || 1;
  const out = cross.clone().negate(), back = into.clone().negate();
  const outlet = port.position;
  const R = Math.max(.012, radius * 1.65);
  const edge = center[side] + cross[side] * (size[side] / 2 + radius);
  const at = (d: number) => Math.round(d / length * (samples.length - 1));
  // Tight spaces need a shallow shoulder. A longer run can reach around
  // the far side of a socket and use the full height of the PSU.
  const profiles = [
    { reserve: .029, shoulder: Math.min(.022, radius + .010), offsets: [.0015, .00125, .00175, .001, .002, .0005, .003, .004, .007, .011] },
    // A sub-millimetre change in the gap can make a difference between two
    // opposing walls. Refine near the panel after trying the coarse positions.
    { reserve: .029, shoulder: Math.min(.022, radius + .010), offsets: [.0025, .0035, .0045, .0055], fine: true },
    { reserve: .024, shoulder: .030, offsets: [.007, .015, .025] },
    { reserve: .032, shoulder: .014, offsets: [.007, .015, .025] },
  ];
  for (const { reserve, shoulder, offsets, fine } of profiles) {
    const to = samples.length - 1 - at(reserve);
    const end = samples[to];
    const endT = samples[to + 1].clone().sub(samples[to - 1]).normalize();

    // Preserve at least 26 mm at the first connector. Search backwards from the
    // last straight section near the PSU, including long board-side drops.
    const first = Math.max(.026, length - .10);
    for (const offset of offsets) {
      const origin = outlet.clone().addScaledVector(into, -shoulder);
      origin[side] = edge + offset * cross[side];
      if (!bounds.containsPoint(origin)) continue;
      for (const pitch of [2 * R, Math.max(.022, radius * 3.2), 2.5 * R, 3 * R]) {
        for (const slide of fine ? [.034, .032, .036, .030, .028, .026, .024] : [.030, .036, .038, .024, .042, .018, -.018]) {
          const q = origin.clone().addScaledVector(run, -slide);
          const p = q.clone().addScaledVector(run, -pitch);
          const pLow = p.clone().addScaledVector(out, R);
          const qLow = q.clone().addScaledVector(out, R);
          const pHigh = p.clone().addScaledVector(into, R);
          const qHigh = q.clone().addScaledVector(into, R);
          if (!clear(pHigh, pHigh) || !clear(qHigh, qHigh)) continue;
          const reverse = endT.dot(out) < -.5;
          const leave = cubic(qLow, out, end, endT, qLow.distanceTo(end) * (reverse ? .65 : .48), reverse ? .018 : .009);
          if (![.25, .5, .75].every(t => { const p = leave.getPoint(t); return clear(p, p); })) continue;
          for (const s of [first, first + .010, first + .018, first + .025, first - .016, first - .032]) {
            if (s < .026) continue;
            const from = at(s);
            if (from + at(.018) >= to) continue;
            const start = samples[from];
            const startT = samples[from + 1].clone().sub(samples[from - 1]).normalize();
            const approach = cubic(start, startT, pLow, cross, .014, start.distanceTo(pLow) * .52);
            if (![.25, .5, .75].every(t => { const p = approach.getPoint(t); return clear(p, p); })) continue;
            const enter = cubic(pLow, cross, pHigh, into, QUARTER_ARC_HANDLE * R);
            const exit = cubic(qHigh, back, qLow, out, QUARTER_ARC_HANDLE * R);
            const turnR = pitch / 2;
            const fixed = s + reserve + approach.getLength() + leave.getLength()
              + enter.getLength() + exit.getLength() + Math.PI * turnR;
            const reach = Math.min((target - fixed) / 2, size[depth] + shoulder - R - turnR - radius);
            if (reach < .002 || fixed + 2 * reach < target - .003) continue;
            const tip = pHigh.clone().lerp(qHigh, .5).addScaledVector(into, reach + turnR);
            if (!clear(tip, tip)) continue;
            const middle = new THREE.CurvePath<V>();
            middle.add(approach);
            middle.add(enter);
            const waist = addReturn(middle, pHigh, qHigh, into, run, reach, radius);
            middle.add(exit);
            middle.add(leave);
            const fit = fitSplice(route, from, to, middle, target, Math.max(.008, 1.15 * radius), clear);
            if (!fit) continue;
            return { ...route, storage: 'back', curve: fit.path, samples: fit.points, waist };
          }
        }
      }
    }
  }
}

/**
 * Lay spare length across the outlet face or next to its edge. The plane is
 * chosen in the PSU frame, so the same search works for inverted mounts.
 * A pair of opposing half turns creates three lanes in a shallow pocket.
 * A single turn can use a longer, narrower gap. Keep the original takeoffs.
 */
export function outletFold(
  route: CableRoute, psu: THREE.Box3, bounds: THREE.Box3, target: number, clear: Check,
  neighbours: readonly CableRoute[] = [],
): StorageRoute | undefined {
  const { radius, samples, curve } = route;
  const length = curve.getLength();
  const slack = target - length;
  if (psu.isEmpty() || !Number.isFinite(target) || slack < .045 || length < .085 || radius < .003) return;
  const socket = route.ports[1];
  if (socket.host !== 'psu') return;
  const normal = socket.normal;
  const size = psu.getSize(new THREE.Vector3());
  const axis = axes.filter(a => Math.abs(normal[a]) < .01).sort((a, b) => size[b] - size[a])[0];
  if (!axis) return;
  const along = new THREE.Vector3();
  along[axis] = Math.sign(socket.position[axis] - route.ports[0].position[axis]) || 1;
  along.addScaledVector(normal, -along.dot(normal)).normalize();
  const across = normal.clone().cross(along).normalize();
  const at = (s: number) => Math.round(s / length * (samples.length - 1));
  const tangent = (i: number) => samples[i+1].clone().sub(samples[i-1]).normalize();
  const gap = Math.max(.009, radius*1.4);
  const limits = bounds.clone().expandByScalar(-radius);
  // Keep the whole front roll clear of the plug fan-out. Advance along the
  // old path if the board is high above the lower edge of the power supply.
  const guides = bundleGuides(neighbours);
  let best: StorageRoute | undefined;
  let bestCost = Infinity;
  const starts = new Set([at(.033), at(Math.max(.034, length-.105)), at(.048), at(Math.max(.033, length-.078))]);
  for (const double of [true, false]) {
    let accepted = 0;
    search: for (const i of starts) for (const end of [.034,.044,.027]) {
      const j = at(length-end);
      if (j-i < at(.020)) continue;
      const a = samples[i], b = samples[j], u = tangent(i), v = tangent(j);
      const budget = (j-i) * length/(samples.length-1) + slack;
      const mid = a.clone().lerp(b,.5);
      const face = mid.clone().addScaledVector(normal, socket.position.clone().sub(mid).dot(normal));
      for (const r of [.011,.014,.0095]) {
        if (r < gap || budget < (double ? 2 : 1) * Math.PI*r + .034) continue;
        const dirs = double ? [along] : [along, normal, across, across.clone().negate()];
        for (const f of dirs) for (const lateral of [normal, across, along]) {
          if (Math.abs(f.dot(lateral)) > .01) continue;
          for (const sign of [-1,1]) for (const drop of [.022,.036,.013,.050]) {
            const side = lateral.clone().multiplyScalar(sign), rev = f.clone().negate();
            const anchor = face.clone().addScaledVector(normal, drop);
            // Endpoints of the return run. Vary its reach without moving
            // either housing, or distorting the radius of a return bend.
            const start = anchor.clone().addScaledVector(side, double ? -2*r : -r);
            const finish = anchor.clone().addScaledVector(side, double ? 2*r : r);
            const build = (d: number) => {
              const p = start.clone().addScaledVector(f,d);
              const q = finish.clone().addScaledVector(f,double ? -d : d);
              const enter = cubic(a,u,p,f,a.distanceTo(p)*.43);
              const exit = cubic(q,double ? f : rev,b,v,q.distanceTo(b)*.43);
              return {p,q,enter,exit, length: estimate(enter)+estimate(exit)+(double ? 2*d+2*Math.PI*r : Math.PI*r)};
            };
            let lo = .003, hi = budget / (double ? 4 : 2);
            if (build(lo).length > budget+.001 || build(hi).length < budget-.001) continue;
            for (let n=0;n<8;n++) {
              const d = (lo+hi)/2;
              if (build(d).length < budget) lo=d; else hi=d;
            }
            const d = (lo+hi)/2;
            const {p,q,enter,exit} = build(d);
            const first = p.clone().addScaledVector(side,r);
            const last = q.clone().addScaledVector(side,-r);
            const probes = [p,q,first.clone().addScaledVector(f,r)];
            if (double) probes.push(last.clone().addScaledVector(rev,r));
            if (!probes.every(t=>limits.containsPoint(t) && clear(t,t))) continue;
            const inside = new THREE.CurvePath<V>();
            inside.add(enter);
            turn(inside,first,f,side,r);
            if (double) {
              inside.add(new THREE.LineCurve3(anchor.clone().addScaledVector(f,d),anchor.clone().addScaledVector(f,-d)));
              turn(inside,last,rev,side,r);
            }
            inside.add(exit);
            const splice = fitSplice(route, i, j, inside, target, gap, clear);
            if (!splice) continue;
            const { pts, path, points, len } = splice;
            const score = supportCost(pts, psu, guides) + Math.abs(len - target) + (double ? .006 : 0);
            if (score < bestCost) {
              bestCost = score;
              best = { ...route, storage: double ? 'serpentine' : 'edge', curve: path, samples: points };
            }
            if (++accepted >= 6) break search;
          }
        }
      }
    }
  }
  return best;
}

/** Prefer gentle bends near a supporting surface or an aligned power harness. */
function supportCost(points: V[], psu: THREE.Box3, guides: THREE.Line3[]) {
  const nearest = new THREE.Vector3(), axis = new THREE.Vector3();
  const step = Math.round(.006 / SAMPLE_STEP);
  let cost = 0, count = 0;
  for (let i = step; i + step < points.length; i += step) {
    const p = points[i];
    const a = p.clone().sub(points[i-step]).normalize();
    const b = points[i+step].clone().sub(p).normalize();
    let support = Math.min(.060, psu.distanceToPoint(p));
    for (const line of guides) {
      if (Math.abs(line.delta(axis).normalize().dot(a)) < .94) continue;
      support = Math.min(support, line.closestPointToPoint(p, true, nearest).distanceTo(p));
    }
    cost += support + .12 * (1 - a.dot(b));
    count++;
  }
  return cost / Math.max(count, 1);
}

/**
 * Look along the entire run when the outlet has no suitable pocket. Use the local
 * chord and its perpendicular plane, independent of the mounting orientation.
 * A shallow bow takes up small amounts of slack. For longer runs, extend the
 * legs of a U while keeping all four quarter circles at the same radius.
 */
export function spanFold(route: CableRoute, target: number, clear: Check, support?: THREE.Box3): StorageRoute | undefined {
  const { samples, curve, radius } = route;
  const length = curve.getLength(), slack = target - length;
  if (!Number.isFinite(slack) || slack <= .003 || length < .1 || radius <= 0) return;
  const at = (s: number) => Math.round(s / length * (samples.length - 1));
  const tangent = (i: number) => samples[i + 1].clone().sub(samples[i - 1]).normalize();
  const gap = Math.max(.009, radius * 1.4);
  const bow = slack < .045;
  const keep = at(.035);
  const step = at(.012);
  if (!step || keep < 12) return;
  for (const width of bow ? [.120, .086, .064] : [.052, .068, .044]) {
    const count = at(width);
    for (let j = samples.length - 1 - keep; j - count >= keep; j -= step) {
      const i = j - count;
      const a = samples[i], b = samples[j], u = tangent(i), v = tangent(j);
      const chord = a.distanceTo(b);
      if (chord < width * .93) continue;
      const along = b.clone().sub(a).normalize();
      if (Math.min(along.dot(u), along.dot(v)) < .86) continue;
      const mid = a.clone().lerp(b, .5);
      const budget = slack + count * length / (samples.length - 1);
      const r = chord / 4;
      const reach = (budget - 2 * Math.PI * r) / 2;
      if (!bow && (reach < 0 || r < gap)) continue;
      for (const axis of axes) for (const sign of [1, -1]) {
        const side = new THREE.Vector3();
        side[axis] = sign;
        side.addScaledVector(along, -side.dot(along));
        if (side.lengthSq() < .25) continue;
        side.normalize();
        const inside = new THREE.CurvePath<V>();
        if (bow) {
          const build = (d: number) => {
            const apex = mid.clone().addScaledVector(side, d);
            return [cubic(a, u, apex, along, chord / 6), cubic(apex, along, b, v, chord / 6)];
          };
          let lo = 0, hi = budget / 2;
          for (let n = 0; n < 9; n++) {
            const d = (lo + hi) / 2;
            const [p, q] = build(d);
            if (estimate(p) + estimate(q) < budget) lo = d;
            else hi = d;
          }
          const [p, q] = build((lo + hi) / 2);
          if (!clear(p.v3, p.v3)) continue;
          inside.add(p);
          inside.add(q);
        } else {
          const nose = mid.clone().addScaledVector(side, 2 * r + reach);
          const start = mid.clone().addScaledVector(side, r).addScaledVector(along, -r);
          const end = mid.clone().addScaledVector(side, r).addScaledVector(along, r);
          // A long fold can lean towards the PSU if its path is unobstructed.
          const offset = new THREE.Vector3();
          if (support && !support.isEmpty() && reach > .045) {
            support.clampPoint(nose, offset).sub(nose);
            offset.addScaledVector(side, -offset.dot(side)).clampLength(0, Math.min(.022, reach * .2));
          }
          for (const scale of offset.lengthSq() > 1e-6 ? [1, 0] : [0]) {
            const shift = offset.clone().multiplyScalar(scale);
            const apex = nose.clone().add(shift);
            if (!clear(apex, apex)) continue;
            const path = new THREE.CurvePath<V>();
            path.add(cubic(a, u, start, side, QUARTER_ARC_HANDLE * r));
            const waist = addReturn(path, start, end, side, along, reach, radius, shift);
            path.add(cubic(end, side.clone().negate(), b, v, QUARTER_ARC_HANDLE * r));
            const fit = fitSplice(route, i, j, path, target, gap, clear);
            if (fit) return { ...route, storage: 'return', curve: fit.path, samples: fit.points, waist };
          }
          continue;
        }
        const fit = fitSplice(route, i, j, inside, target, gap, clear);
        if (fit) return { ...route, storage: 'bow', curve: fit.path, samples: fit.points };
      }
    }
  }
}
