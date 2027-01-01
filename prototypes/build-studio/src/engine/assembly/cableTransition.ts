import * as THREE from 'three';
import { RetainedSpan, separated } from './cableSplice';
import { minBendRadiusOk, routeCableAvoidingObstacles, SAMPLE_STEP, type CableRoute,
  type CableObstacle, type CableClearanceChecker, type ChassisClearance } from './cableRouter3D';
import { foldCandidates, type StorageRoute } from './cableStorage';

/** Leave the previously validated low-profile ribbon flat at the socket.
 * Only gather the wires after clearing the wall. A tapered reservation keeps
 * subsequent leads outside the full strip as well as the compact tail. */
export function* flatFolds(route: CableRoute, target: number, stripRadius: number, radius: number,
  psu: THREE.Box3, box: THREE.Box3, obstacles: CableObstacle[], others: CableRoute[],
  tight: CableClearanceChecker, chassis?: ChassisClearance): Generator<StorageRoute> {
  const length = route.curve.getLength(), s = route.samples;
  for (const run of [.090, .060, .120]) {
    if (length - run < .090) continue;
    const at = Math.round(run / length * (s.length - 1));
    const entry = {
      host: 'ribbon', position: s[at],
      normal: s[at + 1].clone().sub(s[at - 1]).normalize(),
    };
    if (!tight.clear(entry.position, entry.position)) continue;
    const head = new RetainedSpan(s.slice(0, at + 1));
    const flatLead = head.getLength(), budget = target - flatLead;
    const tail = routeCableAvoidingObstacles([entry, route.ports[1]], box, obstacles, radius,
      others, .012, true, undefined, undefined, false, undefined, 0, chassis, budget);
    if (!tail || tail.curve.getLength() >= budget) continue;
    for (const fold of foldCandidates(tail, budget, psu, box, others, tight)) {
      const curve = new THREE.CurvePath<THREE.Vector3>();
      curve.add(head);
      for (const c of fold.curve.curves) curve.add(c);
      const len = curve.getLength();
      if (Math.abs(len - target) > .003) continue;
      const samples = curve.getSpacedPoints(Math.ceil(len / SAMPLE_STEP));
      if (!minBendRadiusOk(samples.slice(at - 12, at + 13), Math.max(.009, radius * 1.4)) ||
          !separated(samples, radius, at)) continue;
      // Euclidean distance is a lower bound on arc length, so this envelope
      // cannot narrow sooner than the mesh. Include the original strip width.
      const radiusAt = (p: THREE.Vector3) => THREE.MathUtils.lerp(stripRadius, radius,
        THREE.MathUtils.smoothstep(p.distanceTo(s[0]), flatLead - .024, flatLead));
      yield { ...fold, curve, samples, ports: route.ports, radius: stripRadius, radiusAt, flatLead };
    }
  }
}
