import { SAMPLE_STEP, createCableClearanceChecker, renderedRouteFits, caseLocalGeometryBounds, collectCableObstacles, routeCableAvoidingObstacles, type CableObstacle, type CablePort, type CableRoute, type PowerCableSceneContext } from './cableRouter3D';
export * from './cableRouter3D';
import { CABLE_STYLES, createCableMaterials, disposeUnusedCableMaterials, type CableMaterials } from './cableStyles';
export { CABLE_STYLES, type CableStyleDef } from './cableStyles';
import { CableCombGeometry, MolexHousingGeometry } from './cableConnectors';
import { getCatalogItem } from '../domain/hardwareCatalog';
import * as THREE from 'three';
import type { BuildSelection, CableDensity, CableStyleId, CaseId } from '../domain/types';

/**
 * Computes twist-free parallel-transport frames along a sampled 3D curve so a flat
 * combed bundle of parallel strands bends smoothly without sudden Frenet flips.
 */
export function computeParallelRibbonFrames(
  curve: THREE.Curve<THREE.Vector3>,
  samples: number,
  initialWidthAxis: THREE.Vector3
): Array<{
  pos: THREE.Vector3;
  tangent: THREE.Vector3;
  widthAxis: THREE.Vector3;
  thickAxis: THREE.Vector3;
}> {
  const frames: Array<{
    pos: THREE.Vector3;
    tangent: THREE.Vector3;
    widthAxis: THREE.Vector3;
    thickAxis: THREE.Vector3;
  }> = [];

  let prevTangent = curve.getTangentAt(0).normalize();
  // Project initialWidthAxis perpendicular to initial tangent
  let widthAxis = initialWidthAxis
    .clone()
    .addScaledVector(prevTangent, -initialWidthAxis.dot(prevTangent));
  if (widthAxis.lengthSq() < 1e-6) {
    widthAxis = new THREE.Vector3(0, 1, 0).addScaledVector(prevTangent, -prevTangent.y);
  }
  widthAxis.normalize();

  for (let i = 0; i <= samples; i++) {
    const t = i / samples;
    const pos = curve.getPointAt(t);
    const tangent = curve.getTangentAt(t).normalize();

    if (i > 0) {
      const rot = new THREE.Quaternion().setFromUnitVectors(prevTangent, tangent);
      widthAxis = widthAxis.clone().applyQuaternion(rot).normalize();
      // Re-orthogonalize to prevent numerical drift
      widthAxis.addScaledVector(tangent, -widthAxis.dot(tangent)).normalize();
    }

    const thickAxis = new THREE.Vector3().crossVectors(tangent, widthAxis).normalize();
    frames.push({ pos, tangent, widthAxis, thickAxis });
    prevTangent = tangent;
  }

  return frames;
}

interface Terminal {
  port: CablePort;
  depth: number;
  columns: number;
  pitch: number;
}

interface RibbonBundleParams {
  terminals: Terminal[];
  /** Deterministic seed for the per-strand variation. */
  seed: number;
  /** Case-local gravity; omit to keep the routed line. */
  gravity?: THREE.Vector3;
  fitsComb: (comb: THREE.Mesh) => boolean;
  curve: THREE.Curve<THREE.Vector3>;
  initialWidthAxis: THREE.Vector3;
  cols: number;
  rows: number;
  strandRadius: number;
  strandPitch: number;
  combTs: number[];
  primaryMat: THREE.Material;
  accentMat: THREE.Material;
  combMat: THREE.Material;
  accentCols?: Set<number>;
}

/** Small deterministic PRNG so the same build always renders the same strands. */
export function mulberry32(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Lateral wander of one strand. Stays inside the 0.3 mm the bundle envelope reserves around the strands. */
export const STRAND_WANDER_M = 0.00016;
const MAX_SAG_M = 0.0045;
/** Straight run kept at each plug and comb. */
const SAG_LEAD_M = 0.024;

/** Mid-span droop of a lead held at both ends: grows with the square of the span, like a shallow catenary. */
export function spanSag(spanM: number): number {
  return spanM < 0.045 ? 0 : Math.min(MAX_SAG_M, 0.22 * spanM * spanM);
}

/**
 * Droop along the curve between fixed supports (arc positions in metres). The lobe leaves and meets each support
 * tangentially, so combs and plugs stay square to the bundle.
 */
function sagProfile(supports: readonly number[], position: number): number {
  for (let i = 1; i < supports.length; i++) {
    const [a, b] = [supports[i - 1], supports[i]];
    if (position < a || position > b) continue;
    const span = b - a;
    return span > 0 ? spanSag(span) * Math.sin(Math.PI * (position - a) / span) ** 2 : 0;
  }
  return 0;
}

/**
 * Builds a realistic multi-strand combed sleeved cable bundle + cable combs.
 */
function buildCombedRibbonCable(params: RibbonBundleParams): THREE.Group {
  const group = new THREE.Group();
  const curve = params.curve;
  const samples = Math.max(44, Math.ceil(curve.getLength() / 0.001));
  const frames = computeParallelRibbonFrames(curve, samples, params.initialWidthAxis);
  const [start, end, split] = params.terminals;
  const half = params.rows * params.cols / 2;
  const length = curve.getLength();
  // Allocate adjacent lanes to adjacent pins, including when the bundle
  // folds into four rows. The two socket faces look in opposite directions.
  const pinOrder = (terminal: Terminal, frame: typeof frames[number]) => {
    const across = terminal.port.widthAxis!;
    const up = terminal.port.normal.clone().cross(across);
    const offsets = Array.from({length: half*2}, (_,i) =>
      frame.widthAxis.clone().multiplyScalar(i % params.cols)
        .addScaledVector(frame.thickAxis, Math.floor(i / params.cols)));
    const order = offsets.map((_,i)=>i).sort((a,b)=>offsets[a].dot(across)-offsets[b].dot(across));
    const pins: number[] = [];
    for (let i=0; i<half; i++) {
      const [a,b] = order.slice(2*i,2*i+2).sort((a,b)=>offsets[a].dot(up)-offsets[b].dot(up));
      pins[a] = i;
      pins[b] = i+half;
    }
    return pins;
  };
  const startPins = params.rows === 1 ? Array.from({length: half*2}, (_,i)=>i) : pinOrder(start, frames[0]);
  const endPins = pinOrder(end, frames[samples]);

  const strandPath = (r: number, c: number, offset?: (sample: number, target: THREE.Vector3) => void) => {
      const rowOff = (r - (params.rows - 1) / 2) * params.strandPitch;
      const colOff = (c - (params.cols - 1) / 2) * params.strandPitch;
      const pts: THREE.Vector3[] = [];
      const index = r * params.cols + c;
      const shift = new THREE.Vector3();
      // Use the pin grid at the backshell, then blend into the transported ribbon.
      for (let i = 0; i <= samples; i++) {
        const f = frames[i];
        const fromStart = i <= samples / 2;
        const pinIndex = (fromStart ? startPins : endPins)[index];
        const column = pinIndex % half;
        const terminal = fromStart ? start : split && column >= end.columns ? split : end;
        const d = length * (fromStart ? i : samples - i) / samples;
        const { port, depth, columns, pitch } = terminal;
        if (d < depth && i !== 0 && i !== samples) continue;
        const p = f.pos.clone().addScaledVector(params.rows === 1 ? params.initialWidthAxis : f.widthAxis, colOff)
          .addScaledVector(f.thickAxis, rowOff);
        const run = Math.max(0, d - depth);
        const transition = half === 12 ? (fromStart ? .018 : .022) : half === 4 ? .007 : .009;
        // Preserve an axial takeoff even under a close panel. Beyond that
        // first millimetre the low-profile plug turns into the flat run.
        const spread = THREE.MathUtils.smoothstep(run, .001, transition);
        if (spread < 1) {
          const across = port.widthAxis!;
          const up = port.normal.clone().cross(across);
          const lane = column - (terminal === split ? end.columns : 0);
          const pin = port.position.clone().addScaledVector(port.normal, depth + (depth < .007 ? Math.min(.001, run) : run))
            .addScaledVector(across, (lane - (columns - 1) / 2) * pitch)
            .addScaledVector(up, (Math.floor(pinIndex / half) - .5) * pitch);
          p.lerp(pin, 1 - spread);
        }
        if (offset) {
          offset(i, shift.set(0, 0, 0));
          p.add(shift);
        }
        pts.push(p);
      }
      return new THREE.CatmullRomCurve3(pts, false, 'centripetal', 0.5);
  };
  const tube = (path: THREE.Curve<THREE.Vector3>) => new THREE.TubeGeometry(path, samples, params.strandRadius, 6, false);
  for (let r = 0; r < params.rows; r++) {
    for (let c = 0; c < params.cols; c++) {
      const geo = tube(strandPath(r, c));
      const useAccent = params.accentCols?.has(c) ?? false;
      const mesh = new THREE.Mesh(geo, useAccent ? params.accentMat : params.primaryMat);
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      group.add(mesh);
    }
  }

  // Add machined cable combs at specified curve parameters
  const combW = params.cols * params.strandPitch + 0.0016;
  const combH = params.rows * params.strandPitch + 0.0016;
  const combLen = 0.0036;
  const combGeo = new CableCombGeometry(params.cols, params.rows, params.strandPitch, params.strandRadius, combLen);

  // A comb needs a straight, fully gathered run. Test the swept sleeves
  // in the comb frame, since a bend can bring a second section alongside.
  const strands = group.children.slice() as THREE.Mesh<THREE.TubeGeometry>[];
  const local = new THREE.Vector3();
  const inverse = new THREE.Matrix4();
  const reach = Math.hypot(combW, combH, combLen) * .6;
  const encloses = (strand: THREE.Mesh<THREE.TubeGeometry>) => {
    const positions = strand.geometry.attributes.position;
    let crosses = false;
    for (let i = 0; i < positions.count; i++) {
      local.fromBufferAttribute(positions, i).applyMatrix4(inverse);
      if (Math.abs(local.z) > combLen / 2 || local.lengthSq() > reach ** 2) continue;
      if (Math.abs(local.x) >= combW/2 - .0001 || Math.abs(local.y) >= combH/2 - .0001) return false;
      crosses = true;
    }
    return crosses;
  };
  const chosen: THREE.Vector3[] = [];
  const combSamples: number[] = [];
  for (const t of params.combTs) {
    const comb = new THREE.Mesh(combGeo, params.combMat);
    const target = Math.round(t * samples);
    const candidates = frames.map((_,i) => i).filter(i => i > 4 && i < samples - 4)
      .sort((a,b) => Math.abs(a-target) - Math.abs(b-target));
    for (const idx of candidates) {
      const f = frames[idx];
      if (chosen.some(p => p.distanceTo(f.pos) < .012)) continue;
      if (frames[idx-4].tangent.dot(frames[idx+4].tangent) < .98) continue;
      comb.position.copy(f.pos);
      const across = params.rows === 1 ? params.initialWidthAxis : f.widthAxis;
      const up = f.tangent.clone().cross(across).normalize();
      comb.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(across, up, across.clone().cross(up)));
      comb.updateMatrix();
      inverse.copy(comb.matrix).invert();
      if (!strands.every(encloses) || !params.fitsComb(comb)) continue;
      chosen.push(f.pos);
      combSamples.push(idx);
      comb.castShadow = comb.receiveShadow = true;
      group.add(comb);
      break;
    }
  }

  // Let the free spans hang and the strands wander once the combs have fixed the bundle in place.
  const supports = [0, ...combSamples.map(i => length * i / samples).sort((a, b) => a - b), length];
  const held = supports.flatMap((s, i) => i === 0 ? [SAG_LEAD_M] : i === supports.length - 1 ? [length - SAG_LEAD_M]
    : [s - combLen, s + combLen]);
  const sagAt = (sample: number) => {
    const { gravity } = params;
    const position = length * sample / samples;
    let droop = 0;
    for (let i = 0; i + 1 < held.length; i += 2) droop = Math.max(droop, sagProfile([held[i], held[i + 1]], position));
    if (!gravity || !droop) return new THREE.Vector3();
    // Slack only shows across the run. A vertical drop has nothing to sag.
    const { tangent } = frames[sample];
    return gravity.clone().addScaledVector(tangent, -gravity.dot(tangent)).multiplyScalar(droop);
  };
  const natural = (scale: number): CableDynamics => {
    const random = mulberry32(params.seed);
    const sag = frames.map((_, i) => sagAt(i).multiplyScalar(scale));
    const geometries = strands.map((_, index) => {
      const phase = [random(), random(), random(), random()].map(v => v * Math.PI * 2);
      const waves = 1.5 + random() * 1.5;
      const amplitude = STRAND_WANDER_M * (.45 + .55 * random());
      return tube(strandPath(Math.floor(index / params.cols), index % params.cols, (sample, target) => {
        const position = length * sample / samples;
        const fixed = Math.min(...supports.map((s, i) =>
          Math.abs(position - s) - (i === 0 || i === supports.length - 1 ? SAG_LEAD_M : combLen)));
        const free = THREE.MathUtils.smoothstep(fixed, 0, .012);
        target.copy(sag[sample]);
        if (!free) return;
        const u = position / length * Math.PI * 2;
        // Two unit-bounded sines per axis, scaled so the combined offset never exceeds the amplitude.
        target.addScaledVector(frames[sample].widthAxis,
          amplitude * free * Math.SQRT1_2 * Math.sin(u * waves + phase[0]) * Math.cos(u * .5 + phase[1]))
          .addScaledVector(frames[sample].thickAxis,
            amplitude * free * Math.SQRT1_2 * Math.sin(u * (waves + 1) + phase[2]) * Math.cos(u * .5 + phase[3]));
      }));
    });
    return { geometries, center: frames.map((f, i) => f.pos.clone().add(sag[i])), maxSag: Math.max(...sag.map(v => v.length())) };
  };
  group.userData.strands = strands;
  group.userData.natural = natural;
  return group;
}

interface CableDynamics {
  geometries: THREE.TubeGeometry[];
  /** Bundle centre line after sagging. */
  center: THREE.Vector3[];
  maxSag: number;
}

/** Releases the geometry of a rejected attempt. Materials are shared by every bundle and stay alive. */
function disposeAttempt(group: THREE.Object3D) {
  group.traverse(node => { if (node instanceof THREE.Mesh) node.geometry.dispose(); });
}

/** A sagged centre line sampled as finely as the router's own routes. */
function routeThrough(center: readonly THREE.Vector3[], route: CableRoute): CableRoute {
  const curve = new THREE.CurvePath<THREE.Vector3>();
  for (let i = 1; i < center.length; i++) {
    if (center[i].distanceToSquared(center[i - 1]) > 1e-18) curve.add(new THREE.LineCurve3(center[i - 1], center[i]));
  }
  return { ...route, curve, samples: curve.getSpacedPoints(Math.ceil(curve.getLength() / SAMPLE_STEP)) };
}

export function buildPowerCables(
  selection: BuildSelection,
  styleId: CableStyleId,
  _mountedSockets?: ReadonlySet<string>,
  _caseId?: CaseId,
  _spineDeltaX = 0,
  context?: PowerCableSceneContext,
  density: CableDensity = 'essential',
  materials?: CableMaterials,
): THREE.Group {
  return context && density !== 'off' ? buildScenePowerCables(styleId, context, selection, density, materials) : new THREE.Group();
}

type Axis = 'x' | 'y' | 'z';
const axes: Axis[] = ['x', 'y', 'z'];

function axisNormal(axis: Axis, sign: number): THREE.Vector3 {
  const normal = new THREE.Vector3();
  normal[axis] = sign;
  return normal;
}

function facingAxis(normal: THREE.Vector3): Axis {
  return axes.reduce((best, axis) => Math.abs(normal[axis]) > Math.abs(normal[best]) ? axis : best);
}

function facePosition(box: THREE.Box3, normal: THREE.Vector3, position: THREE.Vector3) {
  const axis = facingAxis(normal);
  position[axis] = normal[axis] < 0 ? box.min[axis] : box.max[axis];
  return position;
}

interface ResolvedCablePorts {
  split?: CablePort;
  atx?: [CablePort, CablePort];
  gpu?: [CablePort, CablePort];
  alternateGpu?: [CablePort, CablePort];
  /** CPU header, and every PSU socket the lead may use in order of preference. */
  eps?: { board: CablePort; psu: CablePort[] };
}

/** EPS header of a datum v2 board without a marker: the rear end of the top edge, in board space (metres). */
const EPS_FALLBACK = new THREE.Vector3(.0074, .0143, .012);

export function resolveCablePorts(
  context: PowerCableSceneContext,
  obstacles = context.obstacles ?? collectCableObstacles(context),
  gpuType?: string,
): ResolvedCablePorts {
  context.caseRoot.updateWorldMatrix(true, true);
  const inverse = context.caseRoot.matrixWorld.clone().invert();
  const port = (host: string, standard: RegExp, legacy: RegExp, namedOnly = false): CablePort | undefined => {
    const object = context.mountedHardware.get(host);
    const body = new THREE.Box3();
    for (const obstacle of obstacles) if (obstacle.key === host) body.union(obstacle.box);
    if (!object || body.isEmpty()) return undefined;

    let marker: THREE.Object3D | undefined;
    const bank = new THREE.Box3();
    const modularPanel = new THREE.Box3();
    let legacyNode: THREE.Object3D | undefined;
    object.traverse(node => {
      const name = node.name.toLowerCase().replace(/[^a-z0-9]/g, '');
      if (standard.test(name)) marker ??= node;
      if (host === 'psu' && (name === 'dcmodularpanel' || name.startsWith('p05type5'))) modularPanel.union(caseLocalGeometryBounds(node, inverse));
      if (legacy.test(name)) {
        legacyNode ??= node;
        bank.union(caseLocalGeometryBounds(node, inverse));
      }
    });
    // A modular panel can expose several banks in arbitrary traversal order.
    if (host === 'psu' && standard.test('portgpupwr') && gpuType) {
      marker = object.getObjectByName('port_' + gpuType)
        ?? object.getObjectByName('port_' + gpuType + '_1')
        ?? object.getObjectByName('port_gpu_pwr') ?? marker;
    }
    if (namedOnly && !marker && bank.isEmpty()) return undefined;
    const bodyCenter = body.getCenter(new THREE.Vector3());
    const center = marker
      ? new THREE.Vector3().setFromMatrixPosition(marker.matrixWorld).applyMatrix4(inverse)
      : bank.isEmpty() ? bodyCenter.clone() : bank.getCenter(new THREE.Vector3());
    let normal: THREE.Vector3;
    if (marker) {
      // Standard connector Empties use local +Z for the mating direction.
      normal = new THREE.Vector3(0, 0, 1).transformDirection(marker.matrixWorld).transformDirection(inverse);
      // Datum v2 boards author `port_atx24` +Z along the component-side PCB normal, so it is authoritative;
      // other parts' markers are only trusted to point away from the body.
      if (host !== 'mobo' && normal.dot(center.clone().sub(bodyCenter)) < 0) normal.negate();
    } else if (host === 'mobo') {
      // Mechanical Datum Contract v2: the mounted board's local +Y is the component-side PCB normal.
      normal = new THREE.Vector3(0, 1, 0).transformDirection(object.matrixWorld).transformDirection(inverse);
      if (legacyNode) {
        // A pre-v2 board's PCB front is +Y in model space as well.
        normal.set(0, 1, 0).transformDirection(legacyNode.matrixWorld).transformDirection(inverse);
      } else {
        const axis = axes.reduce((best, a) => body.max[a] - body.min[a] < body.max[best] - body.min[best] ? a : best);
        normal = axisNormal(axis, Math.sign(normal[axis]) || -1);
        if (axis !== 'z') center.z = body.min.z + 0.9 * (body.max.z - body.min.z);
      }
    } else if (host === 'gpu' && legacyNode) {
      normal = new THREE.Vector3(0, 0, 1).transformDirection(legacyNode.matrixWorld).transformDirection(inverse);
      if (normal.dot(center.clone().sub(bodyCenter)) < 0) normal.negate();
    } else if (host === 'psu') {
      const faceCenter = !bank.isEmpty() ? center : modularPanel.getCenter(new THREE.Vector3());
      if (bank.isEmpty() && !modularPanel.isEmpty()) center.copy(faceCenter);
      normal = axisNormal('y', -1);
      if (!bank.isEmpty() || !modularPanel.isEmpty()) {
        const axis = axes.reduce((best, a) => {
          const wallDistance = (b: Axis) => Math.min(faceCenter[b] - body.min[b], body.max[b] - faceCenter[b]);
          return wallDistance(a) < wallDistance(best) ? a : best;
        }, 'y');
        normal = axisNormal(axis, faceCenter[axis] > bodyCenter[axis] ? 1 : -1);
      }
      if (bank.isEmpty()) {
        const face = modularPanel.isEmpty() ? body : modularPanel;
        const faceAxes = axes.filter(axis => axis !== facingAxis(normal));
        const [a, b] = faceAxes;
        const axis = face.max[b] - face.min[b] > face.max[a] - face.min[a] ? b : a;
        center[axis] += (face.max[axis] - face.min[axis]) * (standard.test('portatx24') ? -0.23 : 0.23);
      }
    } else {
      const axis = body.max.x - body.min.x > body.max.y - body.min.y ? 'x' : 'y';
      normal = axisNormal(axis, bodyCenter[axis] > context.caseBox.getCenter(new THREE.Vector3())[axis] ? -1 : 1);
    }
    if (!marker) facePosition(bank.isEmpty() ? body : bank, normal, center);
    if (host === 'psu' && !bank.isEmpty() && object.getObjectByName('D10_ATX_18P')) {
      // The inserts are recessed behind the modular panel lip.
      if (!modularPanel.isEmpty()) facePosition(modularPanel, normal, center);
    }
    const size = (bank.isEmpty() ? body : bank).getSize(new THREE.Vector3());
    const longest = axes.filter(a => a !== facingAxis(normal)).sort((a,b) => size[b] - size[a])[0];
    const widthAxis = marker ? new THREE.Vector3(1,0,0).transformDirection(marker.matrixWorld).transformDirection(inverse)
      : axisNormal(longest, 1);
    if (!marker && bank.isEmpty()) widthAxis.cross(normal);
    widthAxis.addScaledVector(normal, -widthAxis.dot(normal)).normalize();
    return { host, position: center, normal, widthAxis, bankWidth: bank.isEmpty() ? undefined : size[longest] };
  };

  const board = port('mobo', /^portatx24$/, /^12atx24pin$/);
  const card = port('gpu', /^port(?:12v2x6|pcie8\d*)$/, /^1912v2x6$/);
  const loki = context.mountedHardware.get('psu')?.getObjectByName('Socket001');
  const split = port('psu', /^portatx10$/, loki ? /^socket$/ : /^d11atx10p$/, true);
  const psuAtx = port('psu', /^portatx24$/, /^(?:d10atx18p|socket001)$/);
  if (split?.bankWidth && psuAtx?.bankWidth && split.position.clone().sub(psuAtx.position).dot(psuAtx.widthAxis!) < 0) {
    // Number both modular banks in the direction of the branch.
    psuAtx.widthAxis!.negate();
    split.widthAxis!.negate();
  }
  const psuGpu = port('psu', /^port(?:gpupwr|12v2x6|pcie8)\d*$/, /^(?:d02(?:pciecpu8p|12v2x6)|socket006)$/);
  const alternate = port('psu', /^port(?:gpupwr|12v2x6|pcie8)\d*$/, /^(?:d03(?:pciecpu8p|12v2x6)|socket004)$/, true);

  let epsBoard = port('mobo', /^porteps8\d*$/, /^(?!)/, true);
  const boardObject = context.mountedHardware.get('mobo');
  if (!epsBoard && boardObject) {
    const frame = inverse.clone().multiply(boardObject.matrixWorld);
    epsBoard = {
      host: 'mobo',
      position: EPS_FALLBACK.clone().applyMatrix4(frame),
      normal: new THREE.Vector3(0, 1, 0).transformDirection(frame),
      widthAxis: new THREE.Vector3(0, 0, 1).transformDirection(frame),
    };
  }
  const taken = [psuGpu, alternate].flatMap(p => p ? [p.position] : []);
  const epsPsu = [
    port('psu', /^port(?:eps8|cpu8|epspwr|cpupwr)\d*$/, /^(?!)/, true),
    // Shared CPU/PCIe sockets of a modular bank, nearest the GPU leads last.
    ...['01', '04', '05', '06', '03'].map(n => port('psu', /^(?!)/, new RegExp('^d' + n + 'pciecpu8p$'), true)),
    ...(loki ? ['005', '004'].map(n => port('psu', /^(?!)/, new RegExp('^socket' + n + '$'), true)) : []),
    port('psu', /^portpcie8\d*$/, /^(?!)/, true),
  ].filter((p): p is CablePort => Boolean(p) && !taken.some(q => q.distanceTo(p!.position) < .004));
  if (!epsPsu.length && psuGpu) {
    // Panels without individual sockets: the neighbouring 8-pin positions around the GPU outlet.
    const body = new THREE.Box3();
    for (const obstacle of obstacles) if (obstacle.key === 'psu') body.union(obstacle.box);
    const across = psuGpu.widthAxis!;
    const up = psuGpu.normal.clone().cross(across);
    for (const [x, y] of [[.0225, 0], [-.0225, 0], [0, -.0165], [0, .0165], [.0225, -.0165], [-.0225, -.0165]]) {
      const position = psuGpu.position.clone().addScaledVector(across, x).addScaledVector(up, y);
      const inset = position.clone().addScaledVector(psuGpu.normal, -.006);
      const reach = across.clone().multiplyScalar(.0095).add(up.clone().multiplyScalar(.0055));
      if (body.containsPoint(inset.clone().add(reach)) && body.containsPoint(inset.sub(reach))) {
        epsPsu.push({ ...psuGpu, position, bankWidth: undefined });
      }
    }
  }
  return {
    split,
    eps: epsBoard && epsPsu.length ? { board: epsBoard, psu: epsPsu } : undefined,
    atx: board && psuAtx ? [board, psuAtx] : undefined,
    gpu: card && psuGpu ? [card, psuGpu] : undefined,
    alternateGpu: card && alternate && !alternate.position.equals(psuGpu?.position ?? card.position)
      ? [card, alternate] : undefined,
  };
}

interface GpuPowerSpec {
  name?: string;
  tdpW?: number;
  recommendedPsuW?: number;
  specs?: { tdpW?: number; recommendedPsuW?: number };
}

export function gpuPowerPlan(gpu: THREE.Object3D, spec?: GpuPowerSpec | null) {
  let modern = false;
  let legacy = 0;
  gpu.traverse(node => {
    modern ||= /^port_12v2x6/i.test(node.name);
    if (/^port_pcie8/i.test(node.name)) legacy++;
  });
  const watts = spec?.tdpW ?? spec?.specs?.tdpW;
  if (watts !== undefined && watts <= 70) return { type: 'pcie8', count: 0 };
  if (modern || (!legacy && /12v(?:hpwr|2[x×]6)|RTX\s*[45]0[89]0/i.test(spec?.name ?? gpu.name))) {
    return { type: '12v2x6', count: 1 };
  }
  const demand = watts ?? ((spec?.recommendedPsuW ?? spec?.specs?.recommendedPsuW ?? 0) >= 750 ? 250 : 150);
  return { type: 'pcie8', count: Math.max(legacy, demand < 75 ? 0 : demand <= 150 ? 1 : demand <= 300 ? 2 : 3) };
}

function reserveTerminations(group: THREE.Group, ribbon: THREE.Group, obstacles: CableObstacle[]) {
  // The cylindrical route reservation covers the gathered run. Reserve
  // the wider backshells, combs and individual flared ends as well.
  group.traverse(node => {
    if (!(node instanceof THREE.Mesh)) return;
    if (node.geometry instanceof MolexHousingGeometry || node.geometry instanceof CableCombGeometry) {
      if (node.parent === group || node.parent === ribbon) {
        obstacles.push({ key: group.name, box: new THREE.Box3().setFromObject(node) });
      }
      return;
    }
    if (!(node.geometry instanceof THREE.TubeGeometry)) return;
    const { tubularSegments, radialSegments } = node.geometry.parameters;
    const positions = node.geometry.attributes.position;
    const vertex = new THREE.Vector3();
    for (const start of [0, Math.max(0,tubularSegments-44)]) {
      const end = Math.min(tubularSegments,start+44);
      for (let i = start; i < end; i += 6) {
        const box = new THREE.Box3();
        for (let k = i*(radialSegments+1); k < (Math.min(end,i+6)+1)*(radialSegments+1); k++) {
          box.expandByPoint(vertex.fromBufferAttribute(positions,k));
        }
        obstacles.push({ key: group.name, box });
      }
    }
  });
}

function buildScenePowerCables(
  styleId: CableStyleId,
  context: PowerCableSceneContext,
  selection: BuildSelection,
  density: CableDensity,
  sharedMaterials?: CableMaterials,
) {
  const root = new THREE.Group();
  root.name = 'power_cables_root';
  const obstacles = [...(context.obstacles ?? collectCableObstacles(context))];
  const style = CABLE_STYLES[styleId];
  const materials = sharedMaterials ?? createCableMaterials(styleId);
  const previous: CableRoute[] = [...(context.previous ?? [])];
  const solid = context.chassis;
  const chassis = solid ? { solid } : undefined;
  /** Final word on the finished meshes: hardware, other leads and the real sheet metal. */
  const fits = (object: THREE.Object3D, route: CableRoute, surroundings: readonly CableObstacle[], others: readonly CableRoute[]) =>
    renderedRouteFits(object, route, context.caseBox, surroundings, others) && (!solid || solid.clears(object));
  const gravity = new THREE.Vector3(0, -1, 0)
    .transformDirection(context.caseRoot.matrixWorld.clone().invert());
  const gpu = context.mountedHardware.get('gpu');
  const plan = gpu && gpuPowerPlan(gpu, getCatalogItem(selection.gpu));

  const ports = resolveCablePorts(context, obstacles, plan?.type);

  /** Placed bundles (with their index in `previous`) that may still settle. */
  const loose: { group: THREE.Group; ribbon: THREE.Group; slot: number }[] = [];

  function bundle(name: string, pairs: [CablePort, CablePort][], pins: number, splitAt?: number) {
    // Fold the 24-wire ribbon into shorter rows in narrow SFF passages.
    for (const [cols, pitch] of pins === 24 ? [[12, .00185], [8, .0025], [6, .0028], [6, .002], [6, .0018]]
      : [[pins / 2, .0036], [pins / 2, .0032], [pins / 2, .0028], [pins / 2, .0022], [pins / 2, .0018], [4, .0018], [pins, .0018]]) {
      const rows = pins / cols;
      const width = cols * pitch;
      const height = rows * pitch;
      const radius = rows === 1 ? .0015 : Math.hypot(width + .0006, height + .0006, .002) / 2;
      for (const pair of pairs) {
        let route = routeCableAvoidingObstacles(pair, context.caseBox, obstacles, radius, previous, .012, true,
          undefined, undefined, false, undefined, 0, solid ? { solid, passage: rows === 1 ? .003 : 0 } : undefined);
        if (!route) continue;
        const widthAxis = rows === 1
          ? pair[0].normal.clone().cross(route.curve.getPointAt(.08).sub(pair[0].position)).normalize()
          : pair[0].widthAxis!;
        if (rows === 1) {
          // Lay the ribbon flat against the nearest wall after the angled plug.
          widthAxis[facingAxis(pair[0].normal)] = 0;
          widthAxis.normalize();
          // For a flat ribbon the radius covers thickness. Sweep the full
          // width separately along a fixed axis, including through turns.
          if (widthAxis.lengthSq() < .99) continue;
          const extent = widthAxis.clone().multiplyScalar(width / 2);
          extent.set(Math.abs(extent.x), Math.abs(extent.y), Math.abs(extent.z));
          const swept = obstacles.map(({key, box}) => ({key, box: box.clone().expandByVector(extent)}));
          const reserved = previous.map(r => ({ ...r, radius: r.radius + width / 2 }));
          route = routeCableAvoidingObstacles(pair, context.caseBox.clone().expandByVector(extent.negate()),
            swept, radius, reserved, undefined, false, undefined, undefined, false, undefined, 0, solid ? {
              solid, offsets: [-.5, -.25, .25, .5].map(t => widthAxis.clone().multiplyScalar(t * width)),
            } : undefined);
          if (!route) continue;
        }
        const group = new THREE.Group();
        group.name = name;
        group.userData.route = route;
        const terminals: Terminal[] = [];
        const split = pins === 24 && ports.split;
        for (const port of split ? [...pair, split] : pair) {
          const bank = split && port !== pair[0];
          const plugWidth = bank ? port.bankWidth ?? (port === split ? .0212 : .038)
            : pins === 24 ? .0516 : pins === 12 ? .0189 : .0184;
          const plugHeight = pins === 12 ? .0076 : .0102;
          const axis = port.widthAxis!;
          const up = port.normal.clone().cross(axis);
          const depth = Math.min(.013, ...axes.map(a => {
            const n = port.normal[a];
            const edge = n > 0 ? context.caseBox.max[a] : context.caseBox.min[a];
            // Project both edges onto the wall normal. Leave space for the
            // first sleeve bend at the angled high-current connector.
            const extent = (Math.abs(axis[a])*plugWidth + Math.abs(up[a])*plugHeight)/2;
            return Math.abs(n) < 1e-6 ? Infinity : ((edge-port.position[a])*Math.sign(n)-extent-(pins === 12 ? .0024 : .0004))/Math.abs(n);
          }));
          if (depth <= 0) break;
          const columns = bank ? port === split ? 4 : 8 : pins / 2;
          const pinPitch = Math.min(pins === 12 ? .003 : .0042, plugWidth / columns);
          terminals.push({ port, depth, columns, pitch: pinPitch });
          const plug = new THREE.Mesh(new MolexHousingGeometry({
            width: plugWidth, height: plugHeight, depth, columns, pitch: pinPitch,
            series: pins === 12 ? 'micro-fit' : 'mini-fit', splitAt,
          }), materials.plastic);
          plug.position.copy(port.position).addScaledVector(port.normal, depth / 2 + .00001);
          plug.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(axis, up, port.normal));
          plug.userData.matedHost = port.host;
          plug.castShadow = true;
          if (pins === 12) {
            for (let sense = 0; sense < 4; sense++) {
              const pin = new THREE.Mesh(new THREE.BoxGeometry(plugWidth * .065, .0005, depth * .15), materials.metal);
              pin.name = 'sense_pin';
              pin.position.set((sense - 1.5) * plugWidth * .1, plugHeight / 2 - .0004, depth * .425 + .000001);
              plug.add(pin);
            }
          }
          group.add(plug);
        }
        if (terminals.length !== (split ? 3 : 2)) { disposeAttempt(group); continue; }
        const validatedRoute = route;
        const ribbon = buildCombedRibbonCable({
          fitsComb: comb => fits(comb, validatedRoute, obstacles, previous),
          terminals, curve: route.curve, initialWidthAxis: widthAxis,
          cols, rows, strandRadius: (pitch / 2 - .000025) * (style.strandScale ?? 1), strandPitch: pitch,
          seed: [...name].reduce((hash, char) => Math.imul(hash ^ char.charCodeAt(0), 16777619), 2166136261),
          gravity,
          combTs: rows === 1 ? [.24, .48] : [.24, .72], primaryMat: materials.sleeve, accentMat: materials.accent,
          combMat: materials.plastic, accentCols: styleId === 'black-vermilion' ? new Set([cols / 2 - 1, cols / 2]) : undefined,
        });
        group.add(ribbon);
        if (ribbon.children.length !== pins + 2 || !fits(group, route, obstacles, previous)) {
          disposeAttempt(group);
          continue;
        }
        if (rows === 1) {
          // Reserve the entire strip for subsequent leads.
          for (let i = 0; i < cols; i++) {
            const offset = (i - (cols - 1) / 2) * pitch;
            previous.push({ ...route, samples: validatedRoute.samples.map(p => p.clone().addScaledVector(widthAxis, offset)) });
          }
        } else {
          loose.push({ group, ribbon, slot: previous.length });
          previous.push(route);
        }
        reserveTerminations(group, ribbon, obstacles);
        root.add(group);
        return;
      }
    }
  }

  /**
   * Hangs the free spans and loosens the strands, keeping the result only where it still clears everything.
   * Runs after every bundle is placed, so slack never takes the room another lead needs.
   */
  function settle({ group, ribbon, slot }: typeof loose[number]) {
    const route = previous[slot];
    const others = previous.filter((_, i) => i !== slot);
    const surroundings = obstacles.filter(obstacle => obstacle.key !== group.name);
    const strands = ribbon.userData.strands as THREE.Mesh<THREE.TubeGeometry>[];
    const natural = ribbon.userData.natural as (scale: number) => CableDynamics;
    const original = strands.map(strand => strand.geometry);
    const checker = createCableClearanceChecker(route.ports, context.caseBox, surroundings, route.radius, others, .00025, true,
      undefined, undefined, chassis);
    ribbon.userData.sagM = 0;
    for (const scale of [1, .5, 0]) {
      const dynamics = natural(scale);
      const sagged = scale ? routeThrough(dynamics.center, route) : route;
      const clear = !scale || sagged.samples.every((p, i) => checker?.clear(sagged.samples[Math.max(0, i - 1)], p));
      strands.forEach((strand, i) => { strand.geometry = dynamics.geometries[i]; });
      if (clear && fits(group, sagged, surroundings, others)) {
        original.forEach(geometry => geometry.dispose());
        ribbon.userData.sagM = dynamics.maxSag;
        group.userData.route = previous[slot] = sagged;
        obstacles.splice(0, obstacles.length, ...surroundings);
        reserveTerminations(group, ribbon, obstacles);
        return;
      }
      dynamics.geometries.forEach(geometry => geometry.dispose());
      strands.forEach((strand, i) => { strand.geometry = original[i]; });
    }
  }

  if (ports.atx) bundle('cable_atx_24pin', [ports.atx], 24);
  if (ports.gpu && plan) {
    const inverse = context.caseRoot.matrixWorld.clone().invert();
    const connector = (base: CablePort, index: number) => {
      if (!index) return base;
      const host = context.mountedHardware.get(base.host)!;
      const marker = host.getObjectByName('port_pcie8_' + (index + 1)) ?? host.getObjectByName('port_gpu_pwr_' + (index + 1));
      if (marker) {
        const normal = marker.getWorldDirection(new THREE.Vector3()).transformDirection(inverse);
        if (Math.abs(marker.quaternion.w) > .999999 && normal.dot(base.normal) < 0) normal.negate();
        return { host: base.host, widthAxis: new THREE.Vector3(1,0,0).transformDirection(marker.matrixWorld).transformDirection(inverse), position: marker.getWorldPosition(new THREE.Vector3()).applyMatrix4(inverse), normal };
      }
      const side = axisNormal(Math.abs(base.normal.x) < .8 ? 'x' : 'z', 1);
      side.addScaledVector(base.normal, -side.dot(base.normal)).normalize();
      return { ...base, position: base.position.clone().addScaledVector(side, index * .019) };
    };
    for (let i = 0; i < plan.count; i++) {
      const pair: [CablePort, CablePort] = [connector(ports.gpu[0], i), connector(ports.gpu[1], i)];
      bundle('cable_gpu_' + plan.type + (i ? '_' + (i + 1) : ''),
        !i && ports.alternateGpu ? [pair, ports.alternateGpu] : [pair], plan.type === '12v2x6' ? 12 : 8,
        plan.type === 'pcie8' ? 3 : undefined);
    }
  }
  if (density === 'full' && ports.eps) {
    const { board, psu } = ports.eps;
    bundle('cable_eps_8pin', psu.map((outlet): [CablePort, CablePort] => [board, outlet]), 8, 2);
  }
  loose.forEach(settle);
  root.traverse(node => {
    delete node.userData.natural;
    delete node.userData.strands;
  });
  if (!sharedMaterials) disposeUnusedCableMaterials(materials, root);
  // Leads built later must route around everything placed here.
  root.userData.obstacles = obstacles;
  root.userData.routes = previous;
  return root;
}
