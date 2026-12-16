import { renderedRouteFits, caseLocalGeometryBounds, collectCableObstacles, routeCableAvoidingObstacles, type CablePort, type CableRoute, type PowerCableSceneContext } from './cableRouter3D';
export * from './cableRouter3D';
import { disposeObject3D } from './disposeThree';
import { getCatalogItem } from './hardwareCatalog';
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

/**
 * Builds a realistic multi-strand combed sleeved cable bundle + cable combs.
 */
function buildCombedRibbonCable(params: RibbonBundleParams): THREE.Group {
  const group = new THREE.Group();
  const curve = params.curve;
  const samples = Math.max(44, Math.ceil(curve.getLength() / 0.001));
  const frames = computeParallelRibbonFrames(curve, samples, params.initialWidthAxis);

  for (let r = 0; r < params.rows; r++) {
    const rowOff = (r - (params.rows - 1) / 2) * params.strandPitch;
    for (let c = 0; c < params.cols; c++) {
      const colOff = (c - (params.cols - 1) / 2) * params.strandPitch;
      const pts: THREE.Vector3[] = [];
      for (const f of frames) {
        // Terminate a flat run in two pin rows at both ends. The breakouts
        // stay compact through the housing before spreading into the ribbon.
        if (params.rows === 1) {
          const end = f.pos.distanceTo(frames[0].pos) < f.pos.distanceTo(frames[samples].pos) ? frames[0] : frames[samples];
          const rise = f.pos.distanceTo(end.pos);
          const spread = THREE.MathUtils.smoothstep(rise,.008,.018);
          const lane = (Math.floor(c/2) - (params.cols/2-1)/2)*params.strandPitch;
          const side = (c%2-.5)*params.strandPitch;
          pts.push(f.pos.clone().addScaledVector(params.initialWidthAxis, THREE.MathUtils.lerp(lane,colOff,spread))
            .addScaledVector(end.tangent.clone().cross(params.initialWidthAxis).normalize(), side*(1-spread)));
          continue;
        }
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
  const combW = params.cols * params.strandPitch + 0.0005;
  const combH = params.rows * params.strandPitch * 0.95 + 0.0005;
  const combLen = 0.002;
  const combGeo = new THREE.BoxGeometry(combW, combH, combLen);

  for (const t of params.combTs) {
    const idx = Math.max(0, Math.min(samples, Math.round(t * samples)));
    const f = frames[idx];
    const comb = new THREE.Mesh(combGeo, params.combMat);
    comb.position.copy(f.pos);
    const across = params.rows === 1 ? params.initialWidthAxis : f.widthAxis;
    const up = f.tangent.clone().cross(across).normalize();
    const basis = new THREE.Matrix4().makeBasis(across, up, across.clone().cross(up));
    comb.quaternion.setFromRotationMatrix(basis);
    comb.castShadow = true;
    comb.receiveShadow = true;
    group.add(comb);
  }

  return group;
}

export function buildPowerCables(
  selection: BuildSelection,
  styleId: CableStyleId,
  _mountedSockets?: ReadonlySet<string>,
  _caseId?: CaseId,
  _spineDeltaX = 0,
  context?: PowerCableSceneContext
): THREE.Group {
  return context ? buildScenePowerCables(styleId, context, selection) : new THREE.Group();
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
      if (host === 'psu' && name === 'dcmodularpanel') modularPanel.union(caseLocalGeometryBounds(node, inverse));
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
    return { host, position: center, normal };
  };

  const board = port('mobo', /^portatx24$/, /^12atx24pin$/);
  const card = port('gpu', /^port(?:12v2x6|pcie8\d*)$/, /^1912v2x6$/);
  const psuAtx = port('psu', /^portatx24$/, /^(?:d10atx18p|d11atx10p|socket001)$/);
  const psuGpu = port('psu', /^port(?:gpupwr|12v2x6|pcie8)\d*$/, /^(?:d02(?:pciecpu8p|12v2x6)|socket004)$/);
  const alternate = port('psu', /^port(?:gpupwr|12v2x6|pcie8)\d*$/, /^(?:d03(?:pciecpu8p|12v2x6)|socket005)$/, true);
  return {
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
  if (modern || (!legacy && /12v(?:hpwr|2[x×]6)|RTX\s*[45]0[89]0/i.test(spec?.name ?? gpu.name))) {
    return { type: '12v2x6', count: 1 };
  }
  const demand = watts ?? ((spec?.recommendedPsuW ?? spec?.specs?.recommendedPsuW ?? 0) >= 750 ? 250 : 150);
  return { type: 'pcie8', count: Math.max(legacy, demand < 75 ? 0 : demand <= 150 ? 1 : demand <= 300 ? 2 : 3) };
}

function buildScenePowerCables(styleId: CableStyleId, context: PowerCableSceneContext, selection: BuildSelection) {
  const root = new THREE.Group();
  root.name = 'power_cables_root';
  const obstacles = context.obstacles ?? collectCableObstacles(context);
  const style = CABLE_STYLES[styleId];
  const previous: CableRoute[] = [...(context.previous ?? [])];
  const gpu = context.mountedHardware.get('gpu');
  const plan = gpu && gpuPowerPlan(gpu, getCatalogItem(selection.gpu));

  const ports = resolveCablePorts(context, obstacles, plan?.type);

  function bundle(name: string, pairs: [CablePort, CablePort][], pins: number) {
    // Fold the 24-wire ribbon into shorter rows in narrow SFF passages.
    for (const [cols, pitch] of pins === 24 ? [[12, .00185], [8, .0025], [6, .0028], [6, .002], [6, .0018]]
      : [[pins / 2, .0036], [pins / 2, .0032], [pins / 2, .0028], [pins / 2, .0022], [pins / 2, .0018], [4, .0018], [pins, .0018]]) {
      const rows = pins / cols;
      const width = cols * pitch;
      const height = rows * pitch;
      const radius = rows === 1 ? .0015 : Math.hypot(width + .0006, height + .0006, .002) / 2;
      for (const pair of pairs) {
        let route = routeCableAvoidingObstacles(pair, context.caseBox, obstacles, radius, previous, .012, true);
        if (!route) continue;
        const widthAxis = rows === 1
          ? pair[0].normal.clone().cross(route.curve.getPointAt(.08).sub(pair[0].position)).normalize()
          : axisNormal(Math.abs(pair[0].normal.y) > .8 ? 'x' : 'y', 1);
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
            swept, radius, reserved);
          if (!route) continue;
        }
        const group = new THREE.Group();
        group.name = name;
        group.userData.route = route;
        const weave = typeof document === 'undefined' ? null : createBraidedSleeveTexture();
        const sleeve = (color: string) => new THREE.MeshStandardMaterial({ color, roughness: .86, bumpMap: weave, bumpScale: .00015 });
        const plugMat = new THREE.MeshStandardMaterial({ color: style.combHex, roughness: .46 });
        for (const port of pair) {
          const depth = Math.min(rows === 1 ? .005 : .008, ...axes.map(a => Math.abs(port.normal[a]) < 1e-6 ? Infinity :
            ((port.normal[a] > 0 ? context.caseBox.max[a] : context.caseBox.min[a]) - port.position[a]) / port.normal[a] - .0003));
          const plugWidth = rows === 1 ? width / 2 : width;
          const plugHeight = rows === 1 ? height * 2 : height;
          const plug = new THREE.Mesh(new THREE.BoxGeometry(plugWidth, plugHeight, depth), plugMat);
          plug.position.copy(port.position).addScaledVector(port.normal, depth / 2);
          plug.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), port.normal);
          if (rows === 1) {
            const axis = widthAxis.clone().addScaledVector(port.normal, -widthAxis.dot(port.normal)).normalize();
            plug.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(axis, port.normal.clone().cross(axis), port.normal));
          }
          plug.castShadow = true;
          const latch = new THREE.Mesh(new THREE.BoxGeometry(plugWidth * .32, .0008, depth * .55), plugMat);
          latch.position.set(0, -plugHeight / 2, depth * .06);
          plug.add(latch);
          if (pins === 12) {
            const collar = new THREE.Mesh(new THREE.BoxGeometry(plugWidth * .45, .001, depth * .7), plugMat);
            collar.position.y = plugHeight / 2;
            plug.add(collar);
            for (let sense = 0; sense < 4; sense++) {
              const pin = new THREE.Mesh(new THREE.BoxGeometry(plugWidth * .065, .0005, depth * .15), plugMat);
              pin.position.set((sense - 1.5) * plugWidth * .1, plugHeight / 2, depth * .415);
              plug.add(pin);
            }
          }
          group.add(plug);
        }
        group.add(buildCombedRibbonCable({
          curve: route.curve, initialWidthAxis: widthAxis,
          cols, rows, strandRadius: pitch / 2 - .000025, strandPitch: pitch,
          combTs: rows === 1 ? [.24, .48] : [.24, .72], primaryMat: sleeve(style.primaryHex), accentMat: sleeve(style.accentHex),
          combMat: plugMat, accentCols: new Set([cols / 2 - 1, cols / 2]),
        }));
        if (!renderedRouteFits(group, route, context.caseBox, obstacles, previous)) {
          disposeObject3D(group);
          continue;
        }
        if (rows === 1) {
          // Reserve the entire strip for subsequent leads.
          for (let i = 0; i < cols; i++) {
            const offset = (i - (cols - 1) / 2) * pitch;
            previous.push({ ...route, samples: route.samples.map(p => p.clone().addScaledVector(widthAxis, offset)) });
          }
        } else previous.push(route);
        root.add(group);
        return;
      }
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
        return { host: base.host, position: marker.getWorldPosition(new THREE.Vector3()).applyMatrix4(inverse), normal };
      }
      const side = axisNormal(Math.abs(base.normal.x) < .8 ? 'x' : 'z', 1);
      side.addScaledVector(base.normal, -side.dot(base.normal)).normalize();
      return { ...base, position: base.position.clone().addScaledVector(side, index * .019) };
    };
    for (let i = 0; i < plan.count; i++) {
      const pair: [CablePort, CablePort] = [connector(ports.gpu[0], i), connector(ports.gpu[1], i)];
      bundle('cable_gpu_' + plan.type + (i ? '_' + (i + 1) : ''),
        !i && ports.alternateGpu ? [pair, ports.alternateGpu] : [pair], plan.type === '12v2x6' ? 12 : 8);
    }
  }
  return root;
}
