import { Vector2 } from 'three';

// Monotone chain. Interior vertices cannot constrain the enclosing circle.
function hull(points: Vector2[]) {
  const sorted = points.slice().sort((a,b) => a.x - b.x || a.y - b.y);
  function chain(input: Vector2[]) {
    const edge: Vector2[] = [];
    for (const p of input) {
      while (edge.length >= 2) {
        const a = edge[edge.length - 2], b = edge[edge.length - 1];
        if ((b.x-a.x)*(p.y-a.y) > (b.y-a.y)*(p.x-a.x)) break;
        edge.pop();
      }
      edge.push(p);
    }
    edge.pop();
    return edge;
  }
  return chain(sorted).concat(chain(sorted.reverse()));
}

/** Iterative Welzl in 2D. Each nested loop fixes another point on the boundary. */
export function enclosingCenter(points: Vector2[]): Vector2 {
  if (!points.length) throw new Error('Empty rotor projection');
  const boundary = hull(points);
  // Reproducible Fisher-Yates shuffle avoids quadratic walks around sorted rims.
  let seed = 42;
  for (let i = boundary.length - 1; i > 0; i--) {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    const j = Math.floor((seed / 2 ** 32) * (i + 1));
    [boundary[i], boundary[j]] = [boundary[j], boundary[i]];
  }
  const center = points[0].clone();
  let radiusSq = -1;
  const inside = (p: Vector2) => p.distanceToSquared(center) <= radiusSq * (1 + 1e-12);
  for (let i = 0; i < boundary.length; i++) {
    const a = boundary[i];
    if (inside(a)) continue;
    center.copy(a);
    radiusSq = 0;
    for (let j = 0; j < i; j++) {
      const b = boundary[j];
      if (inside(b)) continue;
      center.lerpVectors(a, b, .5);
      radiusSq = center.distanceToSquared(a);
      for (let k = 0; k < j; k++) {
        const c = boundary[k];
        if (inside(c)) continue;
        const u = b.clone().sub(a), v = c.clone().sub(a);
        const det = 2 * u.cross(v);
        if (!det) continue; // Collinear interior points were discarded by the hull.
        center.set(u.lengthSq()*v.y - v.lengthSq()*u.y, v.lengthSq()*u.x - u.lengthSq()*v.x)
          .divideScalar(det).add(a);
        radiusSq = center.distanceToSquared(a);
      }
    }
  }
  return center;
}
