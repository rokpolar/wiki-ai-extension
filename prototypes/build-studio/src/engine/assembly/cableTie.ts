import * as THREE from 'three';
import { MeshBVH } from 'three-mesh-bvh';
import { CableCombGeometry, boxPart, mergeParts } from './cableConnectors';

const band = .0036;
const wall = .00065;
const halfBand = band / 2;
const shoulder = .013;

function outline<T extends THREE.Path>(path: T, x: number, y: number, r: number) {
  path.moveTo(-x + r, -y);
  path.lineTo(x - r, -y);
  path.absarc(x - r, -y + r, r, -Math.PI / 2, 0);
  path.lineTo(x, y - r);
  path.absarc(x - r, y - r, r, 0, Math.PI / 2);
  path.lineTo(-x + r, y);
  path.absarc(-x + r, y - r, r, Math.PI / 2, Math.PI);
  path.lineTo(-x, -y + r);
  path.absarc(-x + r, -y + r, r, Math.PI, Math.PI * 1.5);
  return path;
}

/** A closed nylon strap with a ratchet head and a flush-cut tail. */
function strap(x: number, y: number, r: number, sign: number) {
  const shape = outline(new THREE.Shape(), x + wall, y + wall, r + wall);
  shape.holes.push(outline(new THREE.Path(), x, y, r));
  const body = new THREE.ExtrudeGeometry(shape, {
    depth: band, curveSegments: 5, bevelEnabled: false,
  }).translate(0, 0, -halfBand);
  const cy = sign * (y + wall);
  return mergeParts([
    body,
    boxPart(.0042, .0023, .0046, 0, cy + sign * .001, 0),
    boxPart(.005, wall, .0034, .0009, cy + sign * .00225, 0),
    ...[-1, 0, 1].map(i => boxPart(.00025, .0002, .003, .00055 * i, cy + sign * .0026, 0)),
  ]);
}

type Strand = THREE.Mesh<THREE.TubeGeometry>;

/**
 * Deform both wire spacing and jacket surfaces in the tie's local cross section.
 * Use one continuous mapping for the whole bundle. A crossing outside the
 * supported span must never be pinched by a nearby tie.
 */
function pinch(strand: Strand, frame: THREE.Matrix4, inverse: THREE.Matrix4, reach: number, scale: number, paired: boolean) {
  const geo = new THREE.BufferGeometry().copy(strand.geometry);
  const { position, normal } = geo.attributes;
  const local = new THREE.Vector3(), n = new THREE.Vector3();
  // Locate the ring at the support. Nearby return legs can pass through
  // the same plane again and must retain their original cross section.
  const { radialSegments } = strand.geometry.parameters;
  const step = radialSegments + 1;
  const visited = new Set<number>();
  let spanX = 0, spanY = 0;
  for (const side of paired ? [-1, 1] : [0]) {
    let nearest = Infinity, ring = -1;
    for (let i = 0; i < position.count; i += step) {
      local.fromBufferAttribute(position, i).applyMatrix4(inverse);
      // Another run in a multi-lane fold can cross this plane behind
      // the two selected legs. Keep it outside the pinch region.
      if (side * local.x < 0 || (paired && Math.abs(local.y) > .008)) continue;
      if (Math.abs(local.z) < nearest && Math.hypot(local.x, local.y) < reach) {
        nearest = Math.abs(local.z);
        ring = i;
      }
    }
    if (nearest > halfBand) { geo.dispose(); return; }
    for (const dir of [-1, 1]) {
      for (let i = dir < 0 ? ring : ring + step; i >= 0 && i < position.count; i += dir * step) {
        if (visited.has(i)) break;
        visited.add(i);
        let active = false;
        for (let j = i; j <= i + radialSegments; j++) {
          local.fromBufferAttribute(position, j).applyMatrix4(inverse);
          if (Math.abs(local.z) >= shoulder || local.x ** 2 + local.y ** 2 > reach ** 2) continue;
          active = true;
          const u = THREE.MathUtils.clamp((Math.abs(local.z) - halfBand) / (shoulder - halfBand), 0, 1);
          const factor = scale + (1 - scale) * u * u * (3 - 2 * u);
          const slope = (1 - scale) * 6 * u * (1 - u) * Math.sign(local.z) / (shoulder - halfBand);
          // Inverse transpose of (x f(z), y f(z), z). Preserve the UV seam normals.
          n.fromBufferAttribute(normal, j).transformDirection(inverse);
          n.z = factor * n.z - slope * (local.x * n.x + local.y * n.y);
          n.transformDirection(frame);
          normal.setXYZ(j, n.x, n.y, n.z);
          local.x *= factor;
          local.y *= factor;
          if (Math.abs(local.z) <= halfBand + .00065) {
            spanX = Math.max(spanX, Math.abs(local.x));
            spanY = Math.max(spanY, Math.abs(local.y));
          }
          local.applyMatrix4(frame);
          position.setXYZ(j, local.x, local.y, local.z);
        }
        if (!active) break;
      }
    }
  }
  geo.computeBoundingBox();
  geo.computeBoundingSphere();
  return { geo, spanX, spanY };
}

/** The obstacle index intentionally excludes the lead being dressed. Compare
 * the strap to the actual jacket triangles, including any neighbouring return
 * through this plane. Only send triangles near the strap to the BVH. */
function cutsJacket(tie: THREE.Mesh, wires: THREE.Mesh[]) {
  tie.geometry.computeBoundingBox();
  const box = tie.geometry.boundingBox!.clone().applyMatrix4(tie.matrix);
  const { min, max } = box;
  const positions: number[] = [];
  for (const wire of wires) {
    const { index, attributes } = wire.geometry;
    const pos = attributes.position;
    const count = index?.count ?? pos.count;
    // A face is wholly outside the box if its three vertices lie beyond
    // the same plane. Each jacket vertex is shared by several faces.
    const outside = new Uint8Array(pos.count);
    for (let i = 0; i < pos.count; i++) {
      const x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
      outside[i] = (x < min.x ? 1 : x > max.x ? 2 : 0) |
        (y < min.y ? 4 : y > max.y ? 8 : 0) | (z < min.z ? 16 : z > max.z ? 32 : 0);
    }
    for (let i = 0; i < count; i += 3) {
      const a = index?.getX(i) ?? i, b = index?.getX(i + 1) ?? i + 1, c = index?.getX(i + 2) ?? i + 2;
      if (outside[a] & outside[b] & outside[c]) continue;
      for (const j of [a, b, c]) positions.push(pos.getX(j), pos.getY(j), pos.getZ(j));
    }
  }
  if (!positions.length) return false;
  const local = new THREE.BufferGeometry();
  local.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  const tree = new MeshBVH(local);
  // With only one tree, every nearby jacket face is compared to the entire
  // strap, including the teeth. The trial geometry is private to this tie.
  const bandShape = tie.geometry as THREE.BufferGeometry & { boundsTree?: MeshBVH };
  bandShape.boundsTree = new MeshBVH(bandShape);
  const cut = tree.intersectsGeometry(tie.geometry, tie.matrix);
  delete bandShape.boundsTree;
  local.dispose();
  return cut;
}

interface LooseBundle {
  cols: number;
  rows: number;
  strandPitch: number;
  strandRadius: number;
  combMat: THREE.Material;
  flatLead?: number;
}

/** A flexible harness has no comb to replace. Sample all strands at the same
 * control station so their different arc lengths don't skew the cross section. */
function looseSeats(strands: Strand[], bundle: LooseBundle) {
  const paths = strands.map(s => s.geometry.parameters.path);
  const length = paths[0].getLength();
  const frames: THREE.Matrix4[] = [];
  if (length < .075 || bundle.cols < 2) return frames;
  const dt = .006 / length;
  for (const t of [.50, .32, .68, .22, .78, .42, .58]) {
    if (t * length < (bundle.flatLead ?? 0) + shoulder || (1 - t) * length < .035) continue;
    const at = (u: number) => paths.reduce((p, path) => p.add(path.getPoint(u)), new THREE.Vector3()).divideScalar(paths.length);
    const center = at(t);
    const forward = at(t + dt).sub(center).normalize();
    const behind = center.clone().sub(at(t - dt)).normalize();
    if (forward.dot(behind) < .985) continue;
    const z = forward.add(behind).normalize();
    const across = paths[bundle.cols - 1].getPoint(t).sub(paths[0].getPoint(t));
    const y = z.clone().cross(across);
    if (y.length() < .5 * (bundle.cols - 1) * bundle.strandPitch) continue;
    y.normalize();
    frames.push(new THREE.Matrix4().makeBasis(y.clone().cross(z), y, z).setPosition(center));
  }
  return frames;
}

/** Fit a strap in free space or replace a rigid support once the pinched wires clear the scene. */
export function tieBundle(ribbon: THREE.Group, fits: (group: THREE.Group) => boolean,
  waist?: THREE.Matrix4, loose?: LooseBundle): boolean {
  const strands = ribbon.children.filter((node): node is Strand =>
    node instanceof THREE.Mesh && node.geometry instanceof THREE.TubeGeometry);
  if (!strands.length) return false;
  const supports = ribbon.children.filter((node): node is THREE.Mesh<CableCombGeometry> =>
    node instanceof THREE.Mesh && node.geometry instanceof CableCombGeometry);
  const envelope = supports[0]?.geometry.parameters ?? (loose && {
    width: loose.cols * loose.strandPitch + .0016, height: loose.rows * loose.strandPitch + .0016,
    strandRadius: loose.strandRadius, rows: loose.rows,
  });
  const material = supports[0]?.material ?? loose?.combMat;
  if (!envelope || !material || envelope.rows === 1 || envelope.width < .008) return false;
  const { width, height, strandRadius } = envelope;
  // A nearby crossing or the latch may obstruct one seat on the parallel
  // legs. Try seats either side before falling back to a single run.
  const seats: { comb?: typeof supports[number]; frame: THREE.Matrix4; paired: boolean }[] = [];
  if (waist) {
    for (const slide of [0, -.006, .006, -.012, .012, -.018, .018]) {
      const pair = waist.clone().multiply(new THREE.Matrix4().makeTranslation(0, 0, slide));
      const center = new THREE.Vector3().setFromMatrixPosition(pair);
      if (supports.every(c => c.position.distanceTo(center) > shoulder + band)) {
        seats.push({ comb: supports.at(-1), frame: pair, paired: true });
      }
    }
  }
  for (const comb of supports) {
    comb.updateMatrix();
    seats.push({ comb, frame: comb.matrix, paired: false });
  }
  if (loose && !supports.length) {
    for (const frame of looseSeats(strands, loose)) seats.push({ frame, paired: false });
  }
  for (const { comb, frame, paired } of seats) {
    const path = strands[0].geometry.parameters.path;
    const support = new THREE.Vector3().setFromMatrixPosition(frame);
    if ([0, 1].some(t => path.getPoint(t).distanceTo(support) < .035)) continue;
    const inverse = frame.clone().invert();
    const reach = paired ? .022 : Math.hypot(width, height) * .85;
    const trial = new THREE.Group();
    const scale = .935;
    let x = 0, y = 0;
    for (const strand of strands) {
      const pinched = pinch(strand, frame, inverse, reach, scale, paired);
      if (!pinched) break;
      x = Math.max(x, pinched.spanX);
      y = Math.max(y, pinched.spanY);
      trial.add(new THREE.Mesh(pinched.geo, strand.material));
    }
    const trialWires = trial.children.slice() as THREE.Mesh[];
    if (trialWires.length === strands.length && x > .002 && y > .001 && x < (paired ? .019 : width / 2) && y < (paired ? .008 : height / 2)) {
      for (const sign of [1, -1]) {
        const tie = new THREE.Mesh(strap(x + .0001, y + .0001, strandRadius * .65, sign), material);
        tie.name = 'cable_tie';
        tie.applyMatrix4(frame);
        tie.userData.paired = paired;
        tie.castShadow = tie.receiveShadow = true;
        trial.add(tie);
        if (!cutsJacket(tie, trialWires) && fits(trial)) {
          strands.forEach((strand, i) => {
            for (const key of ['position', 'normal']) strand.geometry.setAttribute(key, trialWires[i].geometry.getAttribute(key));
            strand.geometry.computeBoundingBox();
            strand.geometry.computeBoundingSphere();
          });
          if (comb) {
            ribbon.remove(comb);
            if (!ribbon.children.some(o => o instanceof THREE.Mesh && o.geometry === comb.geometry)) comb.geometry.dispose();
          }
          ribbon.add(tie);
          return true;
        }
        trial.remove(tie);
        tie.geometry.dispose();
      }
    }
    trialWires.forEach(wire => wire.geometry.dispose());
  }
  return false;
}
