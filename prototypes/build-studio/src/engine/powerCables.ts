import * as THREE from 'three';
import type { BuildSelection, CableStyleId, CaseId } from './types';

export interface CableStyleDef {
  id: CableStyleId;
  label: string;
  primaryHex: string;
  accentHex: string;
  combHex: string;
}

export const CABLE_STYLES: Record<CableStyleId, CableStyleDef> = {
  'carbon-black': {
    id: 'carbon-black',
    label: '블랙',
    primaryHex: '#1b1f26',
    accentHex: '#252a34',
    combHex: '#111419',
  },
  'titanium-grey': {
    id: 'titanium-grey',
    label: '그레이',
    primaryHex: '#4b525e',
    accentHex: '#697282',
    combHex: '#1b1f27',
  },
  'black-vermilion': {
    id: 'black-vermilion',
    label: '레드 포인트',
    primaryHex: '#1b1f26',
    accentHex: '#c8341b',
    combHex: '#111419',
  },
};

/**
 * Generates a subtle braided paracord/sleeving weave texture (CanvasTexture)
 * for realistic custom SFF power cables.
 */
function createBraidedSleeveTexture(): THREE.CanvasTexture {
  const w = 64;
  const h = 64;
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.fillStyle = '#c8cdd6';
    ctx.fillRect(0, 0, w, h);
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const d1 = Math.sin(((x + y) / w) * Math.PI * 16) * 0.5 + 0.5;
        const d2 = Math.sin(((x - y) / w) * Math.PI * 16) * 0.5 + 0.5;
        const weave = 0.68 + 0.32 * Math.max(d1, d2);
        const v = Math.round(weave * 255);
        ctx.fillStyle = `rgb(${v},${v},${v})`;
        ctx.fillRect(x, y, 1, 1);
      }
    }
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(36, 2);
  tex.colorSpace = THREE.NoColorSpace;
  return tex;
}

/**
 * Computes twist-free parallel-transport frames along a sampled 3D curve so a flat
 * combed bundle of parallel strands bends smoothly without sudden Frenet flips.
 */
function computeParallelRibbonFrames(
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

interface RibbonBundleParams {
  controlPoints?: THREE.Vector3[];
  curve?: THREE.Curve<THREE.Vector3>;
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

/**
 * Builds a realistic multi-strand combed sleeved cable bundle + cable combs.
 */
function buildCombedRibbonCable(params: RibbonBundleParams): THREE.Group {
  const group = new THREE.Group();
  const curve = params.curve ?? new THREE.CatmullRomCurve3(params.controlPoints!, false, 'centripetal', 0.5);
  const samples = params.curve ? Math.max(44, Math.ceil(curve.getLength() / 0.001)) : 44;
  const frames = computeParallelRibbonFrames(curve, samples, params.initialWidthAxis);

  for (let r = 0; r < params.rows; r++) {
    const rowOff = (r - (params.rows - 1) / 2) * (params.strandPitch * 0.92);
    for (let c = 0; c < params.cols; c++) {
      const colOff = (c - (params.cols - 1) / 2) * params.strandPitch;
      const pts: THREE.Vector3[] = [];
      for (const f of frames) {
        pts.push(
          f.pos
            .clone()
            .addScaledVector(f.widthAxis, colOff)
            .addScaledVector(f.thickAxis, rowOff)
        );
      }
      const strandCurve = new THREE.CatmullRomCurve3(pts, false, 'centripetal', 0.5);
      const geo = new THREE.TubeGeometry(strandCurve, samples, params.strandRadius, 6, false);
      const useAccent = params.accentCols?.has(c) ?? false;
      const mesh = new THREE.Mesh(geo, useAccent ? params.accentMat : params.primaryMat);
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      group.add(mesh);
    }
  }

  // Add machined cable combs at specified curve parameters
  if (!params.combTs.length) return group;
  const combW = params.cols * params.strandPitch + 0.0024;
  const combH = params.rows * params.strandPitch * 0.95 + 0.0024;
  const combLen = 0.0042;
  const combGeo = new THREE.BoxGeometry(combW, combH, combLen);

  for (const t of params.combTs) {
    const idx = Math.max(0, Math.min(samples, Math.round(t * samples)));
    const f = frames[idx];
    const comb = new THREE.Mesh(combGeo, params.combMat);
    comb.position.copy(f.pos);
    const basis = new THREE.Matrix4().makeBasis(f.widthAxis, f.thickAxis, f.tangent);
    comb.quaternion.setFromRotationMatrix(basis);
    comb.castShadow = true;
    comb.receiveShadow = true;
    group.add(comb);
  }

  return group;
}

function addConnectorPlug(
  parent: THREE.Object3D,
  w: number,
  h: number,
  d: number,
  pos: [number, number, number],
  mat: THREE.Material,
  rot?: [number, number, number]
): void {
  const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
  m.position.set(...pos);
  if (rot) m.rotation.set(...rot);
  m.castShadow = true;
  m.receiveShadow = true;
  parent.add(m);
}

/** Routes mounted hardware when a scene context is available and retains preview routes for legacy callers. */
export function buildPowerCables(
  selection: BuildSelection,
  styleId: CableStyleId,
  mountedSockets?: ReadonlySet<string>,
  caseId: CaseId = 'lp-p8',
  spineDeltaX = 0,
  context?: PowerCableSceneContext
): THREE.Group {
  if (context) return buildScenePowerCables(styleId, context);
  const root = new THREE.Group();
  root.name = 'power_cables_root';

  const hasPsu = selection.psu === 'sf1000' && (!mountedSockets || mountedSockets.has('socket_psu_sfx'));
  const wantAtx =
    hasPsu &&
    selection.mobo === 'rog-b850i' &&
    (!mountedSockets || mountedSockets.has('socket_mobo_itx'));
  const wantGpu =
    hasPsu &&
    selection.gpu === 'rtx-5090-fe' &&
    (!mountedSockets || mountedSockets.has('socket_gpu_pcie'));

  // Early return BEFORE any texture/material allocation
  if (!wantAtx && !wantGpu) return root;
  const isT1 = caseId === 'formd-t1';

  const style = CABLE_STYLES[styleId];
  const weaveTex = createBraidedSleeveTexture();

  const primaryMat = new THREE.MeshStandardMaterial({
    color: style.primaryHex,
    roughness: 0.86,
    metalness: 0.06,
    bumpMap: weaveTex,
    bumpScale: 0.00055,
    fog: false,
  });
  const accentMat = new THREE.MeshStandardMaterial({
    color: style.accentHex,
    roughness: 0.84,
    metalness: 0.08,
    bumpMap: weaveTex,
    bumpScale: 0.00055,
    fog: false,
  });
  const plugMat = new THREE.MeshStandardMaterial({
    color: '#12151b',
    roughness: 0.46,
    metalness: 0.16,
    fog: false,
  });
  const combMat = new THREE.MeshStandardMaterial({
    color: style.combHex,
    roughness: 0.38,
    metalness: 0.45,
    fog: false,
  });

  // ---------------------------------------------------------------------------
  // 1. Motherboard 24-Pin ATX Cable (B850-I 12__ATX_24_pin <-> SF1000 D10/D11)
  //    Routes strictly through the open corridor behind SF1000 (X > +22mm) and
  //    below SF1000 bottom (Y < 132.38mm) above GPU top (Y > 84.9mm) — ZERO clipping!
  // ---------------------------------------------------------------------------
  if (wantAtx) {
    const atxGroup = new THREE.Group();
    atxGroup.name = 'cable_atx_24pin';

    let atxPoints: THREE.Vector3[];
    if (isT1) {
      // FormD T1: SF1000 bottom (Y=82mm) -> stays strictly in front (+X) of B850-I PCB -> turns into 24-pin header.
      const hx = 0.0216 + spineDeltaX;
      addConnectorPlug(atxGroup, 0.013, 0.052, 0.011, [hx, 0.0845, 0.0074], plugMat);
      addConnectorPlug(atxGroup, 0.012, 0.012, 0.044, [0.0244, 0.0765, 0.0846], plugMat);
      atxPoints = [
        new THREE.Vector3(0.0244, 0.082, 0.0846),
        new THREE.Vector3(0.029, 0.064, 0.064),
        new THREE.Vector3(0.033 + spineDeltaX * 0.4, 0.058, 0.034),
        new THREE.Vector3(0.031 + spineDeltaX * 0.8, 0.074, 0.011),
        new THREE.Vector3(hx, 0.0845, 0.0074),
      ];
    } else {
      // 24-pin plug seated onto B850-I header at World [0.0497, 0.1940, +0.0054]
      addConnectorPlug(atxGroup, 0.013, 0.052, 0.011, [0.045, 0.194, 0.0054], plugMat);

      // Type-5 modular plug seated into SF1000 bottom ATX bank at World [-0.0004, 0.1324, +0.095]
      addConnectorPlug(atxGroup, 0.012, 0.012, 0.044, [-0.0005, 0.1265, 0.095], plugMat);

      atxPoints = [
        new THREE.Vector3(0.041, 0.194, 0.0054),
        new THREE.Vector3(0.032, 0.192, 0.01),
        new THREE.Vector3(0.031, 0.17, 0.018),
        new THREE.Vector3(0.031, 0.142, 0.022),
        new THREE.Vector3(0.026, 0.114, 0.036),
        new THREE.Vector3(0.012, 0.106, 0.068),
        new THREE.Vector3(0.001, 0.112, 0.093),
        new THREE.Vector3(-0.0005, 0.124, 0.095),
      ];
    }

    const atxBundle = buildCombedRibbonCable({
      controlPoints: atxPoints,
      initialWidthAxis: isT1 ? new THREE.Vector3(0, 0, 1) : new THREE.Vector3(0, 1, 0),
      cols: 10,
      rows: 2,
      strandRadius: 0.0014,
      strandPitch: 0.0032,
      combTs: [0.24, 0.56, 0.82],
      primaryMat,
      accentMat,
      combMat,
      accentCols: new Set([4, 5]),
    });
    atxGroup.add(atxBundle);
    root.add(atxGroup);
  }

  // ---------------------------------------------------------------------------
  // 2. GPU 12V-2x6 Power Cable (RTX 5090 FE 19__12V-2x6 <-> SF1000 D02/D03)
  //    GPU outer wall sits at X = -74.95mm, P05 smoke glass inner face = -81.15mm (6.2mm gap).
  //    Cable exits cleanly outside GPU (X ~ -77.6mm), rises ABOVE GPU top (Y > 88.5mm)
  //    before turning inward (+X) into SF1000 bottom modular socket — ZERO clipping!
  // ---------------------------------------------------------------------------
  if (wantGpu) {
    const gpuCableGroup = new THREE.Group();
    gpuCableGroup.name = 'cable_gpu_12v2x6';

    let gpuPoints: THREE.Vector3[];
    if (isT1) {
      // FormD T1: GPU top 12V-2x6 (Y~198.5mm) -> safely below P01 (212mm) -> down fixed corridor -> SF1000 PCIe bank
      addConnectorPlug(gpuCableGroup, 0.017, 0.016, 0.011, [-0.0411, 0.201, 0.0327], plugMat);
      addConnectorPlug(gpuCableGroup, 0.012, 0.012, 0.022, [0.0525, 0.0765, 0.0786], plugMat);
      gpuPoints = [
        new THREE.Vector3(-0.0411, 0.1975, 0.0327),
        new THREE.Vector3(-0.033, 0.2065, 0.043),
        new THREE.Vector3(-0.013, 0.205, 0.054),
        new THREE.Vector3(-0.011, 0.14, 0.068),
        new THREE.Vector3(-0.009, 0.062, 0.074),
        new THREE.Vector3(0.024, 0.058, 0.077),
        new THREE.Vector3(0.0525, 0.082, 0.0786),
      ];
    } else {
      // Low-profile 12V-2x6 plug seated inside RTX 5090 FE's recessed angled port (X = -71.7..-49.3mm)
      addConnectorPlug(
        gpuCableGroup,
        0.013,
        0.011,
        0.017,
        [-0.0685, 0.065, 0.042],
        plugMat,
        [0, -0.42, 0]
      );

      // SF1000 Type-5 12V-2x6 modular plug at bottom of PSU [-0.0285, 0.1324, +0.105]
      addConnectorPlug(gpuCableGroup, 0.012, 0.012, 0.022, [-0.0285, 0.1265, 0.105], plugMat);

      gpuPoints = [
        new THREE.Vector3(-0.07, 0.065, 0.046),
        new THREE.Vector3(-0.0776, 0.067, 0.056),
        new THREE.Vector3(-0.0779, 0.08, 0.064),
        new THREE.Vector3(-0.0774, 0.092, 0.072),
        new THREE.Vector3(-0.064, 0.101, 0.088),
        new THREE.Vector3(-0.042, 0.107, 0.101),
        new THREE.Vector3(-0.029, 0.116, 0.105),
        new THREE.Vector3(-0.0285, 0.124, 0.105),
      ];
    }

    const gpuBundle = buildCombedRibbonCable({
      controlPoints: gpuPoints,
      initialWidthAxis: new THREE.Vector3(0, 0, 1),
      cols: 6,
      rows: 2,
      strandRadius: 0.0012,
      strandPitch: 0.0026,
      combTs: [0.46, 0.7, 0.87],
      primaryMat,
      accentMat,
      combMat,
      accentCols: new Set([2, 3]),
    });
    gpuCableGroup.add(gpuBundle);
    root.add(gpuCableGroup);
  }

  return root;
}

export interface CableObstacle {
  key: string;
  box: THREE.Box3;
}

export interface PowerCableSceneContext {
  caseRoot: THREE.Object3D;
  /** Closed case interior in caseRoot coordinates, in meters. */
  caseBox: THREE.Box3;
  mountedHardware: ReadonlyMap<string, THREE.Object3D>;
  obstacles?: readonly CableObstacle[];
}

export interface CablePort {
  position: THREE.Vector3;
  normal: THREE.Vector3;
  host: string;
}

export function caseLocalGeometryBounds(root: THREE.Object3D, worldToCase: THREE.Matrix4): THREE.Box3 {
  const box = new THREE.Box3();
  const vertex = new THREE.Vector3();
  const matrix = new THREE.Matrix4();
  root.traverse(node => {
    if (!(node instanceof THREE.Mesh)) return;
    const positions = node.geometry.getAttribute('position');
    if (!positions) return;
    matrix.multiplyMatrices(worldToCase, node.matrixWorld);
    for (let i = 0; i < positions.count; i++) {
      box.expandByPoint(node.getVertexPosition(i, vertex).applyMatrix4(matrix));
    }
  });
  return box;
}

export function collectCableObstacles(context: PowerCableSceneContext): CableObstacle[] {
  context.caseRoot.updateMatrixWorld(true);
  const inverse = context.caseRoot.matrixWorld.clone().invert();
  return Array.from(context.mountedHardware, ([key, group]) => ({
    key,
    box: caseLocalGeometryBounds(group, inverse),
  })).filter(({ box }) => !box.isEmpty());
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
  atx?: [CablePort, CablePort];
  gpu?: [CablePort, CablePort];
  alternateGpu?: [CablePort, CablePort];
}

export function resolveCablePorts(
  context: PowerCableSceneContext,
  obstacles = context.obstacles ?? collectCableObstacles(context),
): ResolvedCablePorts {
  context.caseRoot.updateMatrixWorld(true);
  const inverse = context.caseRoot.matrixWorld.clone().invert();
  const port = (host: string, standard: RegExp, legacy: RegExp, namedOnly = false): CablePort | undefined => {
    const object = context.mountedHardware.get(host);
    const body = obstacles.find(o => o.key === host)?.box;
    if (!object || !body) return undefined;

    let marker: THREE.Object3D | undefined;
    const bank = new THREE.Box3();
    const modularPanel = new THREE.Box3();
    let legacyNode: THREE.Object3D | undefined;
    object.traverse(node => {
      const name = node.name.toLowerCase().replace(/[^a-z0-9]/g, '');
      if (standard.test(name)) marker ??= node;
      if (host === 'psu' && name === 'dcmodularpanel') modularPanel.union(caseLocalGeometryBounds(node, inverse));
      if (legacy.test(name)) {
        legacyNode ??= node;
        bank.union(caseLocalGeometryBounds(node, inverse));
      }
    });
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
    return { host, position: center, normal };
  };

  const board = port('mobo', /^portatx24$/, /^12atx24pin$/);
  const card = port('gpu', /^port(?:12v2x6|pcie8)$/, /^1912v2x6$/);
  const psuAtx = port('psu', /^portatx24$/, /^(?:d10atx18p|d11atx10p|socket001)$/);
  const psuGpu = port('psu', /^portgpupwr$/, /^(?:d02(?:pciecpu8p|12v2x6)|socket004)$/);
  const alternate = port('psu', /^portgpupwr$/, /^(?:d03(?:pciecpu8p|12v2x6)|socket005)$/, true);
  return {
    atx: board && psuAtx ? [board, psuAtx] : undefined,
    gpu: card && psuGpu ? [card, psuGpu] : undefined,
    alternateGpu: card && alternate && !alternate.position.equals(psuGpu?.position ?? card.position)
      ? [card, alternate] : undefined,
  };
}

export interface CableRoute {
  curve: THREE.Curve<THREE.Vector3>;
  samples: THREE.Vector3[];
  radius: number;
  ports: readonly [CablePort, CablePort];
}

interface SearchNode { id: number; cost: number; priority: number }

class RouteQueue {
  private items: SearchNode[] = [];

  push(node: SearchNode) {
    let i = this.items.length;
    this.items.push(node);
    while (i > 0) {
      const parent = (i - 1) >> 1;
      if (this.items[parent].priority <= node.priority) break;
      this.items[i] = this.items[parent];
      i = parent;
    }
    this.items[i] = node;
  }

  pop(): SearchNode | undefined {
    const first = this.items[0];
    const last = this.items.pop();
    if (!last || !this.items.length) return first;
    let i = 0;
    while (i * 2 + 1 < this.items.length) {
      let child = i * 2 + 1;
      if (this.items[child + 1]?.priority < this.items[child].priority) child++;
      if (this.items[child].priority >= last.priority) break;
      this.items[i] = this.items[child];
      i = child;
    }
    this.items[i] = last;
    return first;
  }
}

function gridPath(
  start: THREE.Vector3,
  end: THREE.Vector3,
  bounds: THREE.Box3,
  clear: (a: THREE.Vector3, b: THREE.Vector3) => boolean,
  step: number,
): THREE.Vector3[] | undefined {
  const coordinates = axes.map(axis => {
    const min = bounds.min[axis];
    const max = bounds.max[axis];
    const count = Math.ceil((max - min) / step);
    const ticks = Array.from({ length: count + 1 }, (_, i) => min + (max - min) * i / count);
    return [...new Set([...ticks, start[axis], end[axis]])].sort((a, b) => a - b);
  });
  const [xs, ys, zs] = coordinates;
  const strides = [1, xs.length, xs.length * ys.length];
  const index = (p: THREE.Vector3) => axes.reduce((id, a, axis) =>
    id + coordinates[axis].indexOf(p[a]) * strides[axis], 0);
  const source = index(start);
  const target = index(end);
  const count = strides[2] * zs.length;
  if (count > 500_000) return undefined;
  const costs = new Float64Array(count).fill(Infinity);
  const parents = new Int32Array(count).fill(-1);
  const blocked = new Uint8Array(count);
  const queue = new RouteQueue();
  const point = (id: number) => new THREE.Vector3(xs[id % xs.length],
    ys[Math.floor(id / strides[1]) % ys.length], zs[Math.floor(id / strides[2])]);

  costs[source] = 0;
  queue.push({ id: source, cost: 0, priority: 0 });
  for (let current = queue.pop(); current; current = queue.pop()) {
    const { id, cost } = current;
    if (cost !== costs[id]) continue;
    if (id === target) {
      const path = [];
      for (let i = target; i !== -1; i = parents[i]) path.push(point(i));
      return path.reverse();
    }
    const p = point(id);
    for (let axis = 0; axis < 3; axis++) {
      const ticks = coordinates[axis];
      const stride = strides[axis];
      const coordinate = Math.floor(id / stride) % ticks.length;
      for (const dir of [-1, 1]) {
        const next = id + dir * stride;
        if (coordinate + dir < 0 || coordinate + dir >= ticks.length || blocked[next]) continue;
        const q = point(next);
        if (!clear(q, q)) {
          blocked[next] = 1;
          continue;
        }
        const turn = parents[id] >= 0 && id - parents[id] !== dir * stride ? 0.0002 : 0;
        const nextCost = cost + p.distanceTo(q) + turn;
        if (nextCost >= costs[next] || !clear(p, q)) continue;
        costs[next] = nextCost;
        parents[next] = id;
        const remaining = Math.abs(end.x - q.x) + Math.abs(end.y - q.y) + Math.abs(end.z - q.z);
        queue.push({ id: next, cost: nextCost, priority: nextCost + remaining });
      }
    }
  }
  return undefined;
}

const SOCKET_RADIUS = 0.012;
const SAMPLE_STEP = 0.0004;

export function routeCableAvoidingObstacles(
  ports: readonly [CablePort, CablePort],
  caseBox: THREE.Box3,
  obstacles: readonly CableObstacle[],
  radius: number,
  previous: readonly CableRoute[] = [],
): CableRoute | undefined {
  const bounds = caseBox.clone().expandByScalar(-radius - 0.0002);
  if (bounds.isEmpty() || ports.some(port => !bounds.containsPoint(port.position))) return undefined;

  // Tight installations can trade service clearance for fit. The swept bundle
  // envelope and sampling allowance are mandatory in both passes.
  for (const margin of [0.0025, 0.00025]) {
    const inflated = obstacles.map(({ key, box }) => ({
      box: box.clone().expandByScalar(radius + margin),
      surface: box.clone().expandByScalar(SAMPLE_STEP / 2),
      sockets: ports.filter(port => port.host === key),
    }));
    const cellSize = 0.008;
    const cell = (value: number) => Math.floor(value / cellSize);
    const cellKey = (x: number, y: number, z: number) => (x * 73856093) ^ (y * 19349663) ^ (z * 83492791);
    const reservations = new Map<number, Array<{ line: THREE.Line3; separationSq: number }>>();
    for (const route of previous) {
      const separation = Math.max(0.006, route.radius + radius + 0.0008);
      for (let i = 1; i < route.samples.length; i++) {
        const line = new THREE.Line3(route.samples[i - 1], route.samples[i]);
        const box = new THREE.Box3().setFromPoints([line.start, line.end]).expandByScalar(separation);
        const segment = { line, separationSq: separation ** 2 };
        for (let x = cell(box.min.x); x <= cell(box.max.x); x++) {
          for (let y = cell(box.min.y); y <= cell(box.max.y); y++) {
            for (let z = cell(box.min.z); z <= cell(box.max.z); z++) {
              const key = cellKey(x, y, z);
              const bucket = reservations.get(key);
              if (bucket) bucket.push(segment);
              else reservations.set(key, [segment]);
            }
          }
        }
      }
    }
    const probe = new THREE.Vector3();
    const nearest = new THREE.Vector3();
    const clear = (a: THREE.Vector3, b: THREE.Vector3) => {
      const steps = Math.ceil(a.distanceTo(b) / SAMPLE_STEP);
      for (let i = 0; i <= steps; i++) {
        probe.lerpVectors(a, b, steps ? i / steps : 0);
        if (!bounds.containsPoint(probe)) return false;
        for (const { box, surface, sockets } of inflated) {
          if (!box.containsPoint(probe)) continue;
          const fitsSocket = sockets.some(socket => {
            if (probe.distanceToSquared(socket.position) > (SOCKET_RADIUS + radius + margin) ** 2) return false;
            // Bound the portion of the swept bundle that actually enters the
            // host. The part outside the host can span beyond the socket sphere.
            let farthestSq = 0;
            for (const axis of axes) {
              const min = Math.max(surface.min[axis], probe[axis] - radius);
              const max = Math.min(surface.max[axis], probe[axis] + radius);
              if (min > max) return true;
              farthestSq += Math.max((min - socket.position[axis]) ** 2, (max - socket.position[axis]) ** 2);
            }
            return farthestSq < SOCKET_RADIUS ** 2;
          });
          if (!fitsSocket) return false;
        }
        const bucket = reservations.get(cellKey(cell(probe.x), cell(probe.y), cell(probe.z)));
        if (bucket?.some(({ line, separationSq }) =>
          line.closestPointToPoint(probe, true, nearest).distanceToSquared(probe) <= separationSq)) return false;
      }
      return true;
    };
    const lead = (port: CablePort) => {
      for (let distance = 0.014; distance >= 0.001; distance -= 0.001) {
        const point = port.position.clone().addScaledVector(port.normal, distance);
        if (clear(port.position, point)) return point;
      }
      return undefined;
    };
    const [start, end] = ports.map(lead);
    if (!start || !end) continue;
    const grid = clear(start, end) ? [start, end] : gridPath(start, end, bounds, clear, 0.008)
      ?? gridPath(start, end, bounds, clear, 0.004);
    if (!grid) continue;

    const anchors = [ports[0].position];
    for (let i = 0; i < grid.length - 1;) {
      anchors.push(grid[i]);
      let next = grid.length - 1;
      while (next > i + 1 && !clear(grid[i], grid[next])) next--;
      i = next;
    }
    anchors.push(end, ports[1].position);

    // Preserve the validated straight lead-outs. Shrink rounded corners until
    // each replacement segment clears the same obstacles as the original path.
    const curve = new THREE.CurvePath<THREE.Vector3>();
    let last = anchors[0];
    for (let i = 1; i < anchors.length - 1; i++) {
      const corner = anchors[i];
      const next = anchors[i + 1];
      let entry = corner;
      let exit = corner;
      let bend: THREE.CatmullRomCurve3 | undefined;
      for (const fraction of [0.35, 0.18, 0.09]) {
        const before = corner.clone().lerp(anchors[i - 1], fraction);
        const after = corner.clone().lerp(next, fraction);
        const candidate = new THREE.CatmullRomCurve3([before, corner, after], false, 'centripetal', 0.5);
        const samples = candidate.getPoints(Math.max(16, Math.ceil(candidate.getLength() / SAMPLE_STEP)));
        if (samples.every((point, index) => clear(samples[Math.max(0, index - 1)], point))) {
          entry = before;
          exit = after;
          bend = candidate;
          break;
        }
      }
      if (!last.equals(entry)) curve.add(new THREE.LineCurve3(last, entry));
      if (bend) curve.add(bend);
      last = exit;
    }
    curve.add(new THREE.LineCurve3(last, anchors[anchors.length - 1]));
    const samples = curve.getSpacedPoints(Math.ceil(curve.getLength() / SAMPLE_STEP));
    if (samples.every((point, index) => clear(samples[Math.max(0, index - 1)], point))) {
      return { curve, samples, radius, ports };
    }
  }
  return undefined;
}

function buildScenePowerCables(styleId: CableStyleId, context: PowerCableSceneContext): THREE.Group {
  const root = new THREE.Group();
  root.name = 'power_cables_root';
  const obstacles = context.obstacles ?? collectCableObstacles(context);
  const ports = resolveCablePorts(context, obstacles);
  const style = CABLE_STYLES[styleId];
  const routeAtx = (gpu?: CableRoute) => ports.atx && routeCableAvoidingObstacles(
    ports.atx, context.caseBox, obstacles, 0.002, gpu ? [gpu] : [],
  );
  const routeGpu = (atx?: CableRoute) => {
    for (const pair of [ports.gpu, ports.alternateGpu]) {
      if (!pair) continue;
      const route = routeCableAvoidingObstacles(pair, context.caseBox, obstacles, 0.0015, atx ? [atx] : []);
      if (route) return route;
    }
    return undefined;
  };
  let atxRoute = routeAtx();
  let gpuRoute = routeGpu(atxRoute);
  if (ports.atx && ports.gpu && (!atxRoute || !gpuRoute)) {
    const gpuFirst = gpuRoute ?? routeGpu();
    const atxSecond = gpuFirst && routeAtx(gpuFirst);
    if (atxSecond) {
      atxRoute = atxSecond;
      gpuRoute = gpuFirst;
    }
  }
  for (const route of [atxRoute, gpuRoute]) {
    if (!route) continue;
    const atx = route === atxRoute;
    const radius = route.radius;
    const group = new THREE.Group();
    group.name = atx ? 'cable_atx_24pin' : 'cable_gpu_12v2x6';
    group.userData.route = route;
    const weave = typeof document === 'undefined' ? null : createBraidedSleeveTexture();
    const primaryMat = new THREE.MeshStandardMaterial({ color: style.primaryHex, roughness: 0.86, bumpMap: weave, bumpScale: 0.00015 });
    const accentMat = new THREE.MeshStandardMaterial({ color: style.accentHex, roughness: 0.84, bumpMap: weave, bumpScale: 0.00015 });
    const plugMat = new THREE.MeshStandardMaterial({ color: style.combHex, roughness: 0.46 });
    for (const port of route.ports) {
      const size = radius * 1.35;
      const depth = radius * 1.8;
      const plug = new THREE.Mesh(new THREE.BoxGeometry(size, size, depth), plugMat);
      plug.position.copy(port.position).addScaledVector(port.normal, depth / 2);
      plug.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), port.normal);
      plug.castShadow = true;
      group.add(plug);
    }
    group.add(buildCombedRibbonCable({
      curve: route.curve,
      initialWidthAxis: axisNormal(Math.abs(route.ports[0].normal.y) > 0.8 ? 'x' : 'y', 1),
      cols: atx ? 8 : 6,
      rows: 2,
      strandRadius: atx ? 0.00020 : 0.00019,
      strandPitch: atx ? 0.00044 : 0.00041,
      combTs: [],
      primaryMat,
      accentMat,
      combMat: plugMat,
      accentCols: new Set(atx ? [3, 4] : [2, 3]),
    }));
    root.add(group);
  }
  return root;
}
