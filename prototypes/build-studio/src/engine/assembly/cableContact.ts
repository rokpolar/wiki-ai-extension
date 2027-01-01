import * as THREE from 'three';
import type { CableRoute } from './cableRouter3D';
import type { ChassisSolid } from './chassisSolid';
import { CableCombGeometry } from './cableConnectors';

/**
 * Approximate local flattening on the wall-facing side of a sleeve.
 * Sample a common plane per cross section so adjacent strands don't buckle
 * independently. Leave the plugs and comb seats intact. Units are metres.
 */
export function compressAtPanel(
  ribbon: THREE.Group, route: CableRoute, solid: Pick<ChassisSolid, 'nearest'>,
  fits: (group: THREE.Group) => boolean,
): number {
  const length = route.curve.getLength();
  const gap = .0018;
  const seats = ribbon.children.filter(c => c instanceof THREE.Mesh && c.geometry instanceof CableCombGeometry);
  const planes: { axis: THREE.Vector3; plane: number; weight: number }[] = [];
  const point = new THREE.Vector3();
  const axis = new THREE.Vector3();
  for (let i = 0; i < route.samples.length; i++) {
    const p = route.samples[i];
    const d = Math.min(i, route.samples.length-1-i) / (route.samples.length-1) * length;
    if (d < .035 || !solid.nearest(p, route.radius + gap, point)) continue;
    axis.subVectors(p, point);
    if (axis.lengthSq() < 1e-10) continue;
    axis.normalize();
    let weight = THREE.MathUtils.smoothstep(d, .035, .046);
    for (const seat of seats) weight *= THREE.MathUtils.smoothstep(seat.position.distanceTo(p), .005, .014);
    if (weight > 0) planes[i] = { axis: axis.clone(), plane: axis.dot(point), weight };
  }
  if (!planes.length) return 0;
  const trial = new THREE.Group();
  const changes = new Map<THREE.TubeGeometry, THREE.BufferGeometry>();
  const n = new THREE.Vector3();
  let count = 0;
  for (const wire of ribbon.children) {
    if (!(wire instanceof THREE.Mesh && wire.geometry instanceof THREE.TubeGeometry)) continue;
    const old = wire.geometry;
    const step = old.parameters.radialSegments + 1;
    const pos = old.attributes.position;
    let geo: THREE.BufferGeometry | undefined;
    for (let i = 0; i < pos.count; i += step) {
      const section = planes[Math.round(i / (pos.count-step) * (route.samples.length-1))];
      if (!section) continue;
      const { axis, plane, weight } = section;
      for (let j = i; j < i+step; j++) {
        point.fromBufferAttribute(pos, j);
        const t = 1 - (point.dot(axis) - plane) / gap;
        if (t <= 0 || t > 1) continue;
        geo ??= new THREE.BufferGeometry().copy(old);
        point.addScaledVector(axis, .00028 * weight * t * t);
        geo.attributes.position.setXYZ(j, point.x, point.y, point.z);
        const derivative = 1 - .00056 * weight * t / gap;
        n.fromBufferAttribute(old.attributes.normal, j);
        n.addScaledVector(axis, (1 / derivative - 1) * n.dot(axis)).normalize();
        geo.attributes.normal.setXYZ(j, n.x, n.y, n.z);
        count++;
      }
    }
    if (geo) {
      geo.computeBoundingBox();
      geo.computeBoundingSphere();
      changes.set(old, geo);
      trial.add(new THREE.Mesh(geo, wire.material));
    }
  }
  if (!changes.size || !fits(trial)) return 0;
  for (const [old, geo] of changes) {
    old.setAttribute('position', geo.attributes.position);
    old.setAttribute('normal', geo.attributes.normal);
    old.computeBoundingBox();
    old.computeBoundingSphere();
  }
  return count;
}
