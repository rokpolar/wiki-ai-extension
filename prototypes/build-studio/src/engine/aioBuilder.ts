import { renderedRouteFits, collectCableObstacles, routeCableAvoidingObstacles, type CableObstacle, type CablePort, type CableRoute, type PowerCableSceneContext } from './cableRouter3D';
import * as THREE from 'three';
import type { PartFinishOverride } from './proceduralHardware';
import type { CableStyleId, HardwareCatalogItem } from './types';
import { CABLE_STYLES } from './powerCables';

export const AIO_PORT_BLOCK_1 = 'aio_port_block_1';
export const AIO_PORT_BLOCK_2 = 'aio_port_block_2';
export const AIO_PORT_RAD_1 = 'aio_port_rad_1';
export const AIO_PORT_RAD_2 = 'aio_port_rad_2';

export function isAioCooler(item: HardwareCatalogItem | null | undefined): boolean {
  if (!item || item.category !== 'cooler') return false;
  return (item.coolerStyle ?? item.specs.coolerStyle) === 'aio';
}

function stdMat(
  color: string,
  metalness = 0.3,
  roughness = 0.45,
  extra?: Partial<THREE.MeshStandardMaterialParameters>
): THREE.MeshStandardMaterial {
  return new THREE.MeshStandardMaterial({
    color,
    metalness,
    roughness,
    fog: false,
    ...extra,
  });
}

function addBox(
  parent: THREE.Object3D,
  w: number,
  h: number,
  d: number,
  x: number,
  y: number,
  z: number,
  mat: THREE.Material
): THREE.Mesh {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
  m.position.set(x, y, z);
  m.castShadow = true;
  m.receiveShadow = true;
  parent.add(m);
  return m;
}

export function createEpdmSleeveTexture(): THREE.CanvasTexture {
  const size = 64;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.fillStyle = '#c0c5ce';
    ctx.fillRect(0, 0, size, size);
    for (let y = 0; y < size; y++) {
      for (let x = 0; x < size; x++) {
        const d1 = Math.sin(((x + y) / size) * Math.PI * 20) * 0.5 + 0.5;
        const d2 = Math.sin(((x - y) / size) * Math.PI * 20) * 0.5 + 0.5;
        const weave = 0.62 + 0.38 * Math.max(d1, d2);
        const v = Math.round(weave * 255);
        ctx.fillStyle = `rgb(${v},${v},${v})`;
        ctx.fillRect(x, y, 1, 1);
      }
    }
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(28, 3);
  tex.colorSpace = THREE.NoColorSpace;
  return tex;
}

/**
 * Element 1: AIO CPU Pump / Waterblock mounted in `socket_cooler_cpu`.
 * Local -X = height extending out of CPU IHS; +Z = front (toward PSU & radiator end-tank).
 * Exposes `aio_port_block_1` and `aio_port_block_2` markers for dynamic braided tube routing.
 */
export function buildAioWaterblock(
  item: HardwareCatalogItem,
  rgbEnabled: boolean,
  fin: PartFinishOverride | null
): THREE.Group {
  const g = new THREE.Group();
  g.name = `hw_aio_block_${item.id}`;

  const pumpH = Math.max(0.032, Math.min(0.08, (item.specs.heightMm ?? 52) * 0.001));
  const bw = Math.max(0.068, Math.min(0.092, (item.specs.widthMm ?? 78) * 0.001));
  const bd = Math.max(0.068, Math.min(0.092, (item.specs.lengthMm ?? 78) * 0.001));

  const copperMat = stdMat('#b8683c', 0.9, 0.28);
  const bracketMat = stdMat('#8d96a4', 0.82, 0.32);
  const bodyMat = fin
    ? stdMat(fin.bodyHex, fin.metalness, fin.roughness)
    : stdMat('#191d24', 0.42, 0.44);
  const capMat = fin
    ? stdMat(fin.accentHex, fin.metalness, Math.max(0.18, fin.roughness - 0.14))
    : stdMat('#262c36', 0.68, 0.28);
  const fittingMat = stdMat('#2b313c', 0.85, 0.25);

  const ledHex = item.accentColor ?? '#38bdf8';
  const rgbMat = new THREE.MeshStandardMaterial({
    color: rgbEnabled ? ledHex : '#38414e',
    emissive: rgbEnabled ? ledHex : '#000000',
    emissiveIntensity: rgbEnabled ? 2.1 : 0,
    roughness: 0.22,
    metalness: 0.1,
    fog: false,
  });
  rgbMat.userData.isRgb = true;
  rgbMat.userData.rgbZone = 'cooler';
  rgbMat.userData.rgbColor = ledHex;
  rgbMat.userData.rgbIntensity = 2.1;

  // Copper coldplate flush on CPU IHS (local X = 0 .. -5mm)
  addBox(g, 0.005, 0.056, 0.056, -0.0025, 0, 0, copperMat);

  // Retention mounting arms (4-point AM5 bracket ears)
  addBox(g, 0.003, bw * 1.06, 0.014, -0.007, 0, -bd * 0.34, bracketMat);
  addBox(g, 0.003, bw * 1.06, 0.014, -0.007, 0, bd * 0.34, bracketMat);

  // Main CNC pump housing (chamfered octagonal cylinder or rounded block)
  const coreH = Math.max(0.02, pumpH - 0.012);
  const radius = Math.min(bw, bd) * 0.46;
  const housing = new THREE.Mesh(
    new THREE.CylinderGeometry(radius, radius * 1.04, coreH, 28),
    bodyMat
  );
  housing.rotation.z = Math.PI / 2;
  housing.position.set(-0.005 - coreH / 2, 0, 0);
  housing.castShadow = true;
  housing.receiveShadow = true;
  g.add(housing);

  // Upper decorative brushed cap facing side panel (-X)
  const capH = 0.007;
  const cap = new THREE.Mesh(
    new THREE.CylinderGeometry(radius * 0.92, radius * 0.96, capH, 28),
    capMat
  );
  cap.rotation.z = Math.PI / 2;
  cap.position.set(-pumpH + capH / 2, 0, 0);
  cap.castShadow = true;
  cap.receiveShadow = true;
  g.add(cap);

  // Subtle glowing infinity-mirror / accent LED ring on pump top
  const ring = new THREE.Mesh(new THREE.TorusGeometry(radius * 0.64, 0.0018, 10, 32), rgbMat);
  ring.rotation.y = Math.PI / 2;
  ring.position.set(-pumpH - 0.0005, 0, 0);
  g.add(ring);

  // Place the rotary fittings on the side opposite the fan stack.
  // Authored in the legacy block frame; the caller maps it to the cooler datum (Y = growth away from the IHS).
  const portX = -Math.min(pumpH * 0.6, pumpH - 0.01);
  const portYBase = radius * 0.96;
  const portNames = [AIO_PORT_BLOCK_1, AIO_PORT_BLOCK_2] as const;
  const zOffsets = [-0.011, 0.011];

  for (let i = 0; i < 2; i++) {
    const pz = zOffsets[i];
    const collar = new THREE.Mesh(new THREE.CylinderGeometry(0.0062, 0.0066, 0.014, 14), fittingMat);
    collar.position.set(portX, -portYBase - 0.005, pz);
    collar.castShadow = true;
    g.add(collar);

    const portMarker = new THREE.Object3D();
    portMarker.name = portNames[i];
    portMarker.position.set(portX, -portYBase - 0.012, pz);
    portMarker.rotation.x = Math.PI / 2;
    g.add(portMarker);
  }

  return g;
}

/**
 * Elements 2 & 3: Shared 120 / 240 / 280 / 360mm Radiator + Attached Fans
 * mounted in `socket_rad_top` (`rad.240.v1`).
 * Exposes `aio_port_rad_1` and `aio_port_rad_2` markers for dynamic braided tube routing.
 */
export function buildAioRadiatorStack(
  cooler: HardwareCatalogItem,
  fanItem: HardwareCatalogItem | null,
  coolerFin: PartFinishOverride | null,
  fanFin: PartFinishOverride | null,
  createFanFn: (sizeMm: number, thicknessMm: number, frameHex: string, bladeHex: string) => THREE.Group
): THREE.Group {
  const root = new THREE.Group();
  root.name = `hw_aio_rad_${cooler.id}`;

  const rawRadSize = cooler.specs.radiatorSizeMm ?? 120;
  const radSize = rawRadSize >= 360 ? 360 : rawRadSize >= 280 ? 280 : rawRadSize >= 240 ? 240 : rawRadSize === 140 ? 140 : 120;
  const fanCount = radSize >= 360 ? 3 : radSize >= 240 ? 2 : 1;
  const fanSizeMm = radSize === 280 || radSize === 140 ? 140 : 120;
  const radThkM = Math.max(0.018, Math.min(0.045, (cooler.specs.radiatorThicknessMm ?? 27) * 0.001));
  const fanThkMm = fanItem ? fanItem.specs.fanThicknessMm ?? fanItem.specs.heightMm ?? 25 : 25;
  const fanThkM = fanThkMm * 0.001;

  const widthM = fanSizeMm * 0.001;
  const coreLenM = fanCount * widthM;
  const rearTankM = 0.014;
  const frontTankM = 0.018;
  const totalLenM = coreLenM + rearTankM + frontTankM;

  const sideMat = coolerFin
    ? stdMat(coolerFin.bodyHex, coolerFin.metalness, coolerFin.roughness)
    : stdMat('#1a1f27', 0.55, 0.42);
  const tankMat = coolerFin
    ? stdMat(coolerFin.accentHex, coolerFin.metalness, coolerFin.roughness)
    : stdMat('#14181f', 0.45, 0.5);
  const finCoreMat = stdMat('#0e1116', 0.65, 0.58);
  const louverMat = stdMat('#202630', 0.72, 0.45);
  const fittingMat = stdMat('#2b313c', 0.85, 0.25);

  // Authoring frame: radiator core directly below the mount face (Y = 0), fans beneath the core and ports
  // pointing away from the mount face. `socket_rad_top` (`rad.240.v1`) maps this to the datum (+Y into the case).
  const radTopY = 0;
  const radCenterY = radTopY - radThkM / 2;
  const fanCenterY = radTopY - radThkM - fanThkM / 2;
  const zOffset = (frontTankM - rearTankM) / 2;

  // Recessed core block + dense louvered fin ribs along Z
  addBox(root, widthM - 0.007, radThkM * 0.82, coreLenM, 0, radCenterY, 0, finCoreMat);
  const louverCount = Math.min(34, fanCount * 14);
  for (let i = 0; i < louverCount; i++) {
    const lz = -coreLenM / 2 + ((i + 0.5) / louverCount) * coreLenM;
    addBox(root, widthM - 0.009, radThkM * 0.88, 0.0014, 0, radCenterY, lz, louverMat);
  }

  // Left/right machined side channels
  addBox(root, 0.0038, radThkM, totalLenM, -widthM / 2 + 0.0019, radCenterY, zOffset, sideMat);
  addBox(root, 0.0038, radThkM, totalLenM, widthM / 2 - 0.0019, radCenterY, zOffset, sideMat);

  // Rear & front header end-tanks
  addBox(root, widthM, radThkM, rearTankM, 0, radCenterY, -coreLenM / 2 - rearTankM / 2, tankMat);
  const frontTankZ = coreLenM / 2 + frontTankM / 2;
  addBox(root, widthM, radThkM, frontTankM, 0, radCenterY, frontTankZ, tankMat);

  // Two radiator compression fittings on front tank (+Z) facing into the chassis
  const portDirY = -1;
  const portBaseY = radTopY - radThkM;
  const portXs = [-0.016, 0.016];
  const radPortNames = [AIO_PORT_RAD_1, AIO_PORT_RAD_2] as const;

  for (let i = 0; i < 2; i++) {
    const px = portXs[i];
    const collar = new THREE.Mesh(new THREE.CylinderGeometry(0.0064, 0.0068, 0.012, 14), fittingMat);
    collar.position.set(px, portBaseY + portDirY * 0.005, frontTankZ);
    collar.castShadow = true;
    root.add(collar);

    const marker = new THREE.Object3D();
    marker.name = radPortNames[i];
    marker.position.set(px, portBaseY + portDirY * 0.011, frontTankZ);
    marker.rotation.x = -portDirY * Math.PI / 2;
    root.add(marker);
  }

  // Attached radiator fans (reusing selected top fan color/thickness or default matte black)
  const isBrown = Boolean(fanItem && (fanItem.id.includes('brown') || fanItem.id === 'nf-a14x25'));
  const frameHex = fanFin?.bodyHex ?? (isBrown ? '#cbb494' : '#1b2028');
  const bladeHex = fanFin?.accentHex ?? (isBrown ? '#6d412a' : '#2a303c');

  for (let i = 0; i < fanCount; i++) {
    const zPos = (i - (fanCount - 1) / 2) * widthM;
    const fan = createFanFn(fanSizeMm, fanThkMm, frameHex, bladeHex);
    fan.name = `hw_aio_fan_${i}`;
    fan.rotation.x = Math.PI / 2;
    fan.position.set(0, fanCenterY, zPos);
    root.add(fan);
  }

  return root;
}

const hoseRadius = .0056;
const barbRadius = .002;
const maxBarbReach = .08;
const mountPoses = new WeakMap<THREE.Object3D, { initial: THREE.Matrix4; adjusted: THREE.Matrix4 }>();

// Datum mounting planes are local XZ. Retain the mounting depth and try a
// lateral slide before turning the assembly end-for-end about its mount normal.
function* radiatorPoses(object: THREE.Object3D, context: PowerCableSceneContext, original: THREE.Matrix4) {
  const parent = context.caseRoot.matrixWorld.clone().invert().multiply(object.parent!.matrixWorld);
  const toCase = parent.clone().multiply(original);
  const normal = new THREE.Vector3(0, 1, 0).transformDirection(toCase);
  const lateral = new THREE.Vector3(1, 0, 0).transformDirection(toCase);
  const inverse = parent.clone().invert();
  const center = context.caseBox.getCenter(new THREE.Vector3());
  const pitch = 2 * hoseRadius + .0008;
  for (const flip of [false, true]) {
    const pose = toCase.clone();
    if (flip) pose.multiply(new THREE.Matrix4().makeRotationY(Math.PI));
    const offset = center.clone().sub(new THREE.Vector3().setFromMatrixPosition(pose)).projectOnPlane(normal);
    for (const slide of flip ? [0,-1,1,-2,2] : [-1,1,-2,2]) {
      const delta = lateral.clone().multiplyScalar(pitch * slide);
      if (flip) delta.add(offset);
      yield inverse.clone().multiply(new THREE.Matrix4().makeTranslation(delta.x, delta.y, delta.z)).multiply(pose);
    }
  }
}

function clearance(point: THREE.Vector3, host: string, obstacles: readonly CableObstacle[]) {
  let gap = Infinity;
  for (const obstacle of obstacles) {
    if (obstacle.key !== host) gap = Math.min(gap, obstacle.box.distanceToPoint(point));
  }
  return gap;
}

function swivel(port: CablePort, obstacles: readonly CableObstacle[], bounds: THREE.Box3): CablePort {
  const tangent = new THREE.Vector3(Math.abs(port.normal.x) < .8 ? 1 : 0,
    Math.abs(port.normal.x) < .8 ? 0 : 1, 0).cross(port.normal).normalize();
  let best = -Infinity;
  let normal = port.normal;
  for (let i = -1; i < 12; i++) {
    const axis = i < 0 ? port.normal : tangent.clone().applyAxisAngle(port.normal, i * Math.PI / 6);
    let score = 0;
    for (let step = 1; step <= 14; step++) {
      const p = port.position.clone().addScaledVector(axis, step * .001);
      const wall = p.clone().sub(bounds.min).min(bounds.max.clone().sub(p));
      const gap = Math.min(wall.x, wall.y, wall.z, clearance(p, port.host, obstacles));
      if (gap < barbRadius + .0003 || obstacles.some(o => o.key === port.host && o.box.containsPoint(p))) break;
      score += Math.min(hoseRadius, gap);
    }
    if (score > best) {
      best = score;
      normal = axis;
    }
  }
  return { ...port, normal };
}

function routeHose(pair: [CablePort, CablePort], bounds: THREE.Box3, obstacles: readonly CableObstacle[],
  previous: readonly CableRoute[]) {
  const tight = pair.map(port => clearance(port.position, port.host, obstacles) < hoseRadius + .0005);
  if (!tight.some(Boolean)) {
    const direct = routeCableAvoidingObstacles(pair, bounds, obstacles, hoseRadius, previous, .021);
    if (direct) return direct;
  }
  const rotated: [CablePort, CablePort] = [swivel(pair[0], obstacles, bounds), swivel(pair[1], obstacles, bounds)];
  // Start with a short barb. A long adjacent heat spreader can require a
  // longer reduced section before the hose can expand to its full diameter.
  for (const length of [.014, .04, maxBarbReach]) {
    const radiusAt = (point: THREE.Vector3) => {
      const distance = Math.min(tight[0] ? point.distanceTo(pair[0].position) : Infinity,
        tight[1] ? point.distanceTo(pair[1].position) : Infinity);
      return THREE.MathUtils.lerp(barbRadius, hoseRadius, THREE.MathUtils.smoothstep(distance, length - .01, length));
    };
    for (const ports of [rotated, pair]) {
      const route = routeCableAvoidingObstacles(ports, bounds, obstacles, hoseRadius, previous, .021, false, radiusAt);
      if (route) return route;
      if (pair.every((port, i) => port.normal.equals(rotated[i].normal))) break;
    }
    if (!tight.some(Boolean)) break;
  }
}

// Grow the search profile wherever the routed barb has spare space. Bound
// adjacent ring slopes so a passing fin cannot produce a sudden diameter step.
function flareBarb(route: CableRoute, obstacles: readonly CableObstacle[], others: CableRoute[]) {
  const minimum = route.radiusAt;
  if (!minimum) return;
  const ends = route.ports.filter(port => minimum(port.position) < hoseRadius);
  if (!ends.length) return;
  const distance = (p: THREE.Vector3) => Math.min(p.distanceTo(ends[0].position),
    ends[1] ? p.distanceTo(ends[1].position) : Infinity);
  const pitch = .001;
  const limits = new Float64Array(Math.ceil(maxBarbReach / pitch) + 2).fill(hoseRadius);
  for (const p of route.samples) {
    if (minimum(p) >= hoseRadius) continue;
    const bin = Math.floor(distance(p) / pitch);
    let gap = hoseRadius + .0006;
    for (const obstacle of obstacles) gap = Math.min(gap, obstacle.box.distanceToPoint(p));
    for (const other of others) {
      for (const q of other.samples) {
        if (p.distanceToSquared(q) < (gap + other.radius) ** 2) {
          gap = Math.min(gap, p.distanceTo(q) - (other.radiusAt?.(q) ?? other.radius));
        }
      }
    }
    const limit = Math.max(barbRadius, gap - .0006);
    limits[bin] = Math.min(limits[bin], limit);
    limits[bin + 1] = Math.min(limits[bin + 1], limit);
  }
  limits.fill(barbRadius, 0, 5);
  for (let i = 1; i < limits.length; i++) limits[i] = Math.min(limits[i], limits[i-1] + .0004);
  for (let i = limits.length-2; i >= 0; i--) limits[i] = Math.min(limits[i], limits[i+1] + .0004);
  route.radiusAt = p => {
    const t = distance(p) / pitch;
    const i = Math.floor(t);
    if (i >= limits.length - 1) return hoseRadius;
    return Math.max(minimum(p), THREE.MathUtils.lerp(limits[i], limits[i+1], t-i));
  };
}

function hoseGeometry(route: CableRoute) {
  const geometry = new THREE.TubeGeometry(route.curve, route.samples.length - 1, route.radius, 16);
  // TubeGeometry remaps CurvePath through its own arc-length cache. Anchor
  // each ring to the exact center validated and reserved by the router.
  const normals = geometry.getAttribute('normal');
  const vertices = geometry.getAttribute('position');
  const point = new THREE.Vector3();
  route.samples.forEach((center, i) => {
    const radius = route.radiusAt?.(center) ?? route.radius;
    for (let j = 0; j <= 16; j++) {
      const index = i * 17 + j;
      point.fromBufferAttribute(normals, index).normalize().multiplyScalar(radius).add(center);
      vertices.setXYZ(index, point.x, point.y, point.z);
    }
  });
  geometry.computeVertexNormals();
  return geometry;
}

export function buildAioCoolantTubes(
  context: PowerCableSceneContext,
  styleId: CableStyleId = 'carbon-black',
  sharedWeaveTex?: THREE.CanvasTexture,
  whiteSleeve = false
): THREE.Group {
  const root = new THREE.Group();
  root.name = 'aio_coolant_tubes_root';

  context.caseRoot.updateWorldMatrix(true, true);
  const radiator = [...context.mountedHardware].find(([,object]) =>
    object.getObjectByName('port_rad_1') || object.getObjectByName(AIO_PORT_RAD_1));
  const options = { styleId, sharedWeaveTex, whiteSleeve };
  if (!radiator) return root;
  if (!radiator[1].parent) return connectHoses(context, context.obstacles ?? collectCableObstacles(context), options);
  const [key, object] = radiator;
  const restore = (pose: THREE.Matrix4) => {
    pose.decompose(object.position, object.quaternion, object.scale);
    object.updateMatrix();
    object.updateWorldMatrix(true, true);
  };
  const previous = mountPoses.get(object);
  const initial = previous && previous.adjusted.equals(object.matrix) ? previous.initial : object.matrix.clone();
  if (previous) {
    restore(initial);
    mountPoses.delete(object);
    context.obstacles = collectCableObstacles(context);
  }
  const obstacles = context.obstacles ?? collectCableObstacles(context);
  const inverse = context.caseRoot.matrixWorld.clone().invert();
  const ports = [1, 2].map(index => object.getObjectByName('port_rad_' + index)
    ?? object.getObjectByName('aio_port_rad_' + index));
  const gap = () => Math.min(...ports.map(marker => marker
    ? clearance(marker.getWorldPosition(new THREE.Vector3()).applyMatrix4(inverse), key, obstacles) : Infinity));
  if (gap() >= barbRadius + .00035) return connectHoses(context, obstacles, options);
  const fixed = obstacles.filter(o => o.key !== key);
  const initialBoxes = obstacles.filter(o => o.key === key);
  const touching = new Set(fixed.filter(o => initialBoxes.some(r => r.box.intersectsBox(o.box))).map(o => o.key));
  for (const pose of radiatorPoses(object, context, initial)) {
    restore(pose);
    if (gap() < hoseRadius + .0005) continue;
    const moving = { ...context, mountedHardware: new Map([radiator]) };
    let moved = collectCableObstacles(moving);
    const occupied = new THREE.Box3();
    for (const part of moved) occupied.union(part.box);
    // The mounting face itself sits in the wall allowance. Only constrain
    // the footprint in the mounting plane.
    const normal = new THREE.Vector3(0,1,0).transformDirection(inverse.clone().multiply(object.matrixWorld));
    const overhang = occupied.max.clone().sub(context.caseBox.max).max(context.caseBox.min.clone().sub(occupied.min));
    if (overhang.toArray().some((value, i) => value > .0001 && Math.abs(normal.getComponent(i)) < .999)) continue;
    // Keep the slide along the long axis as short as the case allows.
    const originalCenter = new THREE.Vector3().setFromMatrixPosition(object.parent!.matrixWorld.clone().multiply(initial)).applyMatrix4(inverse);
    const frame = inverse.clone().multiply(object.matrixWorld);
    const longitudinal = new THREE.Vector3(0,0,1).transformDirection(frame);
    const travel = originalCenter.sub(new THREE.Vector3().setFromMatrixPosition(frame)).dot(longitudinal);
    if (Math.abs(travel) > .0001) {
      const shift = longitudinal.multiplyScalar(travel).clamp(
        context.caseBox.min.clone().sub(occupied.min), context.caseBox.max.clone().sub(occupied.max)
      ).projectOnPlane(normal);
      const parentFrame = inverse.clone().multiply(object.parent!.matrixWorld);
      const delta = shift.clone().applyMatrix3(new THREE.Matrix3().setFromMatrix4(parentFrame).invert());
      restore(new THREE.Matrix4().makeTranslation(delta.x, delta.y, delta.z).multiply(pose));
      if (gap() < hoseRadius + .0005) restore(pose);
      else moved = collectCableObstacles(moving);
    }
    // Never slide the stack into a previously clear mounted component.
    if (fixed.some(o => !touching.has(o.key) && moved.some(r => r.box.intersectsBox(o.box)))) continue;
    const candidate = [...fixed, ...moved];
    const tubes = connectHoses(context, candidate, options);
    if (!tubes.children.length) continue;
    context.obstacles = candidate;
    mountPoses.set(object, { initial, adjusted: object.matrix.clone() });
    return tubes;
  }
  restore(initial);
  return root;
}

function connectHoses(context: PowerCableSceneContext, obstacles: readonly CableObstacle[],
  { styleId, sharedWeaveTex, whiteSleeve }: { styleId: CableStyleId; sharedWeaveTex?: THREE.CanvasTexture; whiteSleeve: boolean }) {
  const root = new THREE.Group();
  root.name = 'aio_coolant_tubes_root';
  context.caseRoot.updateWorldMatrix(true, true);
  const inverse = context.caseRoot.matrixWorld.clone().invert();
  const resolve = (kind: 'block' | 'rad', index: number): CablePort | undefined => {
    for (const [host, object] of context.mountedHardware) {
      const marker = object.getObjectByName('port_' + (kind === 'block' ? 'tube' : 'rad') + '_' + index)
        ?? object.getObjectByName('aio_port_' + kind + '_' + index);
      if (!marker) continue;
      const frame = inverse.clone().multiply(marker.matrixWorld);
      const position = new THREE.Vector3().setFromMatrixPosition(frame);
      const normal = new THREE.Vector3(0, 0, 1).transformDirection(frame);
      if (Math.abs(marker.quaternion.w) > .999999) {
        const body = new THREE.Box3();
        for (const obstacle of obstacles) if (obstacle.key === host) body.union(obstacle.box);
        const outward = position.clone().sub(body.getCenter(new THREE.Vector3())).normalize();
        if (normal.dot(outward) <= 0 && outward.lengthSq()) normal.copy(outward);
      }
      return { host, position, normal };
    }
  };
  const a = resolve('block', 1), b = resolve('block', 2);
  const c = resolve('rad', 1), d = resolve('rad', 2);
  if (!a || !b || !c || !d) return root;
  const distance = (p: CablePort, q: CablePort) => p.position.distanceTo(q.position);
  const choices = [[c, d], [d, c]].sort(([p,q], [r,s]) =>
    distance(a,p) + distance(b,q) - distance(a,r) - distance(b,s));

  const routes: CableRoute[] = [];
  for (const [p,q] of choices) {
    const pairs: [CablePort, CablePort][] = [[a,p], [b,q]];
    for (const order of [pairs, pairs.slice().reverse()]) {
      const first = routeHose(order[0], context.caseBox, obstacles, context.previous ?? []);
      if (!first) continue;
      const second = routeHose(order[1], context.caseBox, obstacles, [...(context.previous ?? []), first]);
      if (second) {
        routes.push(first, second);
        break;
      }
    }
    if (routes.length) break;
  }
  if (!routes.length) return root;
  for (const route of routes) {
    flareBarb(route, obstacles, [...(context.previous ?? []), ...routes.filter(other => other !== route)]);
  }
  const weaveTex = sharedWeaveTex ?? (typeof document === 'undefined' ? null : createEpdmSleeveTexture());
  const style = CABLE_STYLES[styleId];
  const tubeMat = new THREE.MeshStandardMaterial({
    color: whiteSleeve ? '#dce0e8' : styleId === 'titanium-grey' ? '#3a404c' : '#15181e',
    roughness: 0.84,
    metalness: 0.06,
    bumpMap: weaveTex,
    bumpScale: 0.00065,
    fog: false,
  });
  const collarMat = new THREE.MeshStandardMaterial({
    color: whiteSleeve ? '#c6ccd6' : styleId === 'black-vermilion' ? style.accentHex : '#2c3340',
    roughness: 0.3,
    metalness: 0.82,
    fog: false,
  });

  for (const route of routes) {
    const mesh = new THREE.Mesh(hoseGeometry(route), tubeMat);
    mesh.userData.route = route;
    mesh.castShadow = mesh.receiveShadow = true;
    const assembly = new THREE.Group();
    assembly.add(mesh);
    for (const port of route.ports) {
      const fitting = new THREE.Group();
      fitting.name = 'compression_fitting';
      fitting.position.copy(port.position);
      fitting.quaternion.setFromUnitVectors(new THREE.Vector3(0,1,0), port.normal);
      // Limit the machined lip to the actual space around the first 6 mm.
      let clearance = Math.min(.0066, (route.radiusAt?.(port.position) ?? hoseRadius) + .00055);
      const lengthScale = Math.min(1, route.curve.curves
        .at(port === route.ports[0] ? 0 : -1)!.getLength() / .006);
      for (let i = 0; i <= 30; i++) {
        const point = port.position.clone().addScaledVector(port.normal, i * .0002 * lengthScale);
        const delta = point.clone().sub(context.caseBox.min).min(context.caseBox.max.clone().sub(point));
        clearance = Math.min(clearance, delta.x - .0001, delta.y - .0001, delta.z - .0001);
        for (const obstacle of obstacles) {
          if (obstacle.key !== port.host) clearance = Math.min(clearance, obstacle.box.distanceToPoint(point) - .00015);
        }
      }
      for (const [offset, length, outer] of [[.003,.006,.006], [.001,.002,.0066], [.005,.001,.0064]]) {
        const lip = Math.min(outer, clearance);
        const ring = new THREE.Mesh(new THREE.CylinderGeometry(lip, lip, length * lengthScale, 24), collarMat);
        ring.position.y = offset * lengthScale;
        fitting.add(ring);
      }
      assembly.add(fitting);
    }
    if (!renderedRouteFits(assembly, route, context.caseBox, obstacles,
      [...(context.previous ?? []), ...routes.filter(other => other !== route)])) {
      root.clear();
      return root;
    }
    root.add(...assembly.children.slice());
  }
  return root;
}
