import {
  RouteEffort,
  SAMPLE_STEP,
  createCableClearanceChecker,
  measureClearRay,
  minBendRadiusOk,
  renderedRouteFits,
  collectCableObstacles,
  routeCableAvoidingObstacles,
  type CableClearanceChecker,
  type CableObstacle,
  type CablePort,
  type CableRoute,
  type PowerCableSceneContext,
  type SmoothSplineOptions,
} from './cableRouter3D';
import * as THREE from 'three';
import type { PartFinishOverride } from './proceduralHardware';
import type { CableStyleId, CaseFinishSpec, HardwareCatalogItem } from '../domain/types';
import { CABLE_STYLES } from './cableStyles';

export const AIO_PORT_BLOCK_1 = 'aio_port_block_1';
export const AIO_PORT_BLOCK_2 = 'aio_port_block_2';
export const AIO_PORT_RAD_1 = 'aio_port_rad_1';
export const AIO_PORT_RAD_2 = 'aio_port_rad_2';

export function isAioCooler(item: HardwareCatalogItem | null | undefined): boolean {
  if (!item || item.category !== 'cooler') return false;
  return (item.coolerStyle ?? item.specs.coolerStyle) === 'aio';
}

/**
 * Default AIO tube length (mm) derived from radiator size when the cooler's spec
 * does not explicitly specify `tubeLengthMm`.
 */
export function defaultAioTubeLengthMm(radiatorSizeMm?: number | null): number {
  if (radiatorSizeMm == null || !Number.isFinite(radiatorSizeMm) || radiatorSizeMm <= 0) {
    return 400;
  }
  if (radiatorSizeMm >= 420) return 450;
  if (radiatorSizeMm >= 360) return 430;
  if (radiatorSizeMm >= 240) return 400;
  return 350;
}

/**
 * Resolves the target AIO hose length (mm): uses the cooler's explicit `specs.tubeLengthMm`
 * when present, otherwise falls back to the radiator-size-based default.
 */
export function resolveAioTubeLengthMm(cooler: HardwareCatalogItem | null | undefined): number {
  const specLen = cooler?.specs.tubeLengthMm;
  if (typeof specLen === 'number' && Number.isFinite(specLen) && specLen > 0) {
    return THREE.MathUtils.clamp(specLen, 150, 800);
  }
  return defaultAioTubeLengthMm(cooler?.specs.radiatorSizeMm);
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
  const size = 128;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    const img = ctx.createImageData(size, size);
    const data = img.data;
    for (let y = 0; y < size; y++) {
      for (let x = 0; x < size; x++) {
        // Fine cross-hatched braided nylon/EPDM herringbone weave
        const u = (x + y) / size;
        const v = (x - y + size) / size;
        const strandA = Math.sin(u * Math.PI * 24) * 0.5 + 0.5;
        const strandB = Math.sin(v * Math.PI * 24) * 0.5 + 0.5;
        const ribA = Math.pow(strandA, 0.72);
        const ribB = Math.pow(strandB, 0.72);
        const overUnder = Math.sin((x / size) * Math.PI * 24) * Math.sin((y / size) * Math.PI * 24);
        const weave = 0.44 + 0.44 * Math.max(ribA, ribB) + 0.12 * (overUnder * 0.5 + 0.5);
        const lum = Math.max(0, Math.min(255, Math.round(weave * 255)));
        const idx = (y * size + x) * 4;
        data[idx] = lum;
        data[idx + 1] = lum;
        data[idx + 2] = lum;
        data[idx + 3] = 255;
      }
    }
    ctx.putImageData(img, 0, 0);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(36, 4);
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
const barbRadius = .0042;
const maxBarbReach = .020;
const minOrganicBendRadius = Math.max(hoseRadius * 2.5, 0.015);
/**
 * Work allowed to route a first hose (see `RouteEffort`), about 0.2 s, and again for the second one beside it. A build
 * without a way for the hoses would otherwise search the whole case for every port, order and fitting. The hardest
 * real build (Apollo S V5 with a KrakenCore 240) needs 19e6 for the first hose and 46e6 for both.
 */
const maxHoseWork = 25e6;
/** The same for the first pass around the boxes, whose failure must leave time for the faces. */
const maxCoarseHoseWork = 8e6;
const localBodyCache = new WeakMap<THREE.Object3D, THREE.Box3>();

function getCachedLocalBody(object: THREE.Object3D): THREE.Box3 {
  const cached = localBodyCache.get(object);
  if (cached) return cached;
  const objInv = object.matrixWorld.clone().invert();
  const localBody = new THREE.Box3();
  const vtx = new THREE.Vector3();
  const localMat = new THREE.Matrix4();
  object.traverse(node => {
    if (!(node instanceof THREE.Mesh)) return;
    const posAttr = node.geometry.getAttribute('position');
    if (!posAttr) return;
    localMat.multiplyMatrices(objInv, node.matrixWorld);
    for (let vi = 0; vi < posAttr.count; vi++) {
      localBody.expandByPoint(node.getVertexPosition(vi, vtx).applyMatrix4(localMat));
    }
  });
  localBodyCache.set(object, localBody);
  return localBody;
}

interface OrganicDrapePreset {
  handleScale: number;
  /** Gravity sag along gravityDir in meters. */
  sagM: number;
  /** Outward sweep along openDir in meters. */
  bowM: number;
}

function buildOrganicDrapePresets(avgChordM: number, targetTubeLengthM: number): OrganicDrapePreset[] {
  const safeChord = Math.max(0.06, avgChordM);
  // Exact V-arc depth for target length: 2 * sqrt((L/2)^2 + d^2) = target => d = 0.5 * sqrt(target^2 - L^2).
  // Multiply slightly (~1.08) because a smooth cubic U-bend is slightly shorter than a sharp V-triangle.
  const dExact = targetTubeLengthM > safeChord
    ? 0.5 * Math.sqrt(targetTubeLengthM * targetTubeLengthM - safeChord * safeChord) * 1.08
    : 0;
  // Real braided AIO hoses take up slack predominantly via gravity sag, with a gentle
  // horizontal bow (<= 30 mm) so deep drapes never slam into the glass side panel.
  const sagTarget = THREE.MathUtils.clamp(dExact * 0.94, 0.012, 0.28);
  const bowTarget = THREE.MathUtils.clamp(dExact * 0.14, 0.006, 0.030);

  return [
    // Length-matched gravity + gentle open-cavity drape ladder (closest to targetTubeLengthM first)
    { handleScale: 0.46, sagM: sagTarget * 1.0, bowM: bowTarget * 1.0 },
    { handleScale: 0.46, sagM: sagTarget * 0.92, bowM: bowTarget * 0.35 },
    { handleScale: 0.45, sagM: sagTarget * 0.72, bowM: Math.min(0.045, bowTarget * 1.35) },
    { handleScale: 0.44, sagM: sagTarget * 0.52, bowM: bowTarget * 0.55 },
    { handleScale: 0.42, sagM: sagTarget * 0.30, bowM: bowTarget * 0.35 },
    // Clean single-cubic S/C sweep (when slack is minimal or cavity is shallow)
    { handleScale: 0.46, sagM: 0, bowM: 0 },
    { handleScale: 0.34, sagM: 0, bowM: 0 },
    // Alternative bow / gentle upward arch for inverted or bottom-obstruction layouts
    { handleScale: 0.42, sagM: -Math.min(0.055, sagTarget * 0.40), bowM: bowTarget * 0.8 },
    { handleScale: 0.40, sagM: sagTarget * 0.35, bowM: -Math.min(0.040, bowTarget * 1.1) },
    { handleScale: 0.40, sagM: 0, bowM: Math.min(0.050, bowTarget * 1.5) },
  ];
}

function buildOrganicHoseRoute(
  ports: readonly [CablePort, CablePort],
  checker: CableClearanceChecker,
  preset: OrganicDrapePreset,
  gravityDir: THREE.Vector3,
  openDir: THREE.Vector3,
  lateralOffset: THREE.Vector3,
  targetTubeLengthM: number,
  freeA: number,
  freeB: number,
  radiusAt?: CableRoute['radiusAt'],
): CableRoute | undefined {
  const [pA, pB] = ports;
  const chordDist = pA.position.distanceTo(pB.position);
  if (chordDist < 0.025) return undefined;

  const ferruleA = Math.min(0.006, chordDist * 0.12, freeA * 0.45);
  const ferruleB = Math.min(0.006, chordDist * 0.12, freeB * 0.45);
  if (ferruleA < 0.001 || ferruleB < 0.001) return undefined;

  const sA = pA.position.clone().addScaledVector(pA.normal, ferruleA);
  const sB = pB.position.clone().addScaledVector(pB.normal, ferruleB);
  if (!checker.clear(pA.position, sA) || !checker.clear(sB, pB.position)) return undefined;

  const span = sB.clone().sub(sA);
  const L = span.length();
  if (L < 0.016) return undefined;

  const maxHandleA = Math.max(0.006, (freeA - ferruleA) * 0.92);
  const maxHandleB = Math.max(0.006, (freeB - ferruleB) * 0.92);

  const curve = new THREE.CurvePath<THREE.Vector3>();
  curve.add(new THREE.LineCurve3(pA.position.clone(), sA));

  if (preset.sagM === 0 && preset.bowM === 0 && lateralOffset.lengthSq() < 1e-10) {
    const hA = Math.min(THREE.MathUtils.clamp(L * preset.handleScale, 0.024, 0.145), maxHandleA);
    const hB = Math.min(THREE.MathUtils.clamp(L * preset.handleScale, 0.024, 0.145), maxHandleB);
    const c0 = sA.clone().addScaledVector(pA.normal, hA);
    const c1 = sB.clone().addScaledVector(pB.normal, hB);
    curve.add(new THREE.CubicBezierCurve3(sA, c0, c1, sB));
  } else {
    const biasA = Math.min(0.036, L * 0.11, freeA * 0.65);
    const biasB = Math.min(0.036, L * 0.11, freeB * 0.65);
    const mid = sA.clone().lerp(sB, 0.5)
      .addScaledVector(pA.normal, biasA)
      .addScaledVector(pB.normal, biasB);
    mid.addScaledVector(gravityDir, preset.sagM);
    mid.addScaledVector(openDir, preset.bowM);
    mid.add(lateralOffset);
    if (!checker.bounds.containsPoint(mid)) return undefined;

    const d1 = mid.clone().sub(sA);
    const d2 = sB.clone().sub(mid);
    const L1 = d1.length();
    const L2 = d2.length();
    if (L1 < 0.015 || L2 < 0.015) return undefined;
    d1.divideScalar(L1);
    d2.divideScalar(L2);
    // Angle-bisector tangent at midpoint guarantees smooth, kink-free flow
    const tMid = d1.clone().add(d2);
    if (tMid.lengthSq() < 1e-6) tMid.copy(span).normalize();
    else tMid.normalize();

    const hA = Math.min(THREE.MathUtils.clamp(L1 * preset.handleScale, 0.020, 0.13), maxHandleA);
    const hM1 = THREE.MathUtils.clamp(L1 * 0.39, 0.018, 0.115);
    const hM2 = THREE.MathUtils.clamp(L2 * 0.39, 0.018, 0.115);
    const hB = Math.min(THREE.MathUtils.clamp(L2 * preset.handleScale, 0.020, 0.13), maxHandleB);

    curve.add(new THREE.CubicBezierCurve3(
      sA,
      sA.clone().addScaledVector(pA.normal, hA),
      mid.clone().addScaledVector(tMid, -hM1),
      mid,
    ));
    curve.add(new THREE.CubicBezierCurve3(
      mid,
      mid.clone().addScaledVector(tMid, hM2),
      sB.clone().addScaledVector(pB.normal, hB),
      sB,
    ));
  }

  curve.add(new THREE.LineCurve3(sB, pB.position.clone()));

  const totalLen = curve.getLength();
  const maxAllowedLen = Math.max(targetTubeLengthM * 1.18, chordDist * 1.18);
  if (!Number.isFinite(totalLen) || totalLen > maxAllowedLen) return undefined;

  const samples = curve.getSpacedPoints(Math.ceil(totalLen / SAMPLE_STEP));
  if (!minBendRadiusOk(samples, minOrganicBendRadius)) return undefined;
  for (let i = 0; i < samples.length; i++) {
    if (!checker.clear(samples[Math.max(0, i - 1)], samples[i])) return undefined;
  }
  return { curve, samples, radius: hoseRadius, ports, radiusAt };
}

function computeSharedOpenDir(
  pair0: readonly [CablePort, CablePort],
  pair1: readonly [CablePort, CablePort],
  caseBox: THREE.Box3,
  gravityDir: THREE.Vector3,
): THREE.Vector3 {
  const avgA = pair0[0].position.clone().add(pair1[0].position).multiplyScalar(0.5);
  const avgB = pair0[1].position.clone().add(pair1[1].position).multiplyScalar(0.5);
  const chordDir = avgB.clone().sub(avgA);
  if (chordDir.lengthSq() > 1e-8) chordDir.normalize();
  const mid = avgA.clone().lerp(avgB, 0.5);
  const toCenter = caseBox.getCenter(new THREE.Vector3()).sub(mid);
  // Keep openDir orthogonal to gravity and to the hose span
  toCenter.addScaledVector(gravityDir, -toCenter.dot(gravityDir));
  toCenter.addScaledVector(chordDir, -toCenter.dot(chordDir));
  if (toCenter.lengthSq() > 1e-6) return toCenter.normalize();
  const fallback = pair0[0].normal.clone().add(pair0[1].normal);
  fallback.addScaledVector(chordDir, -fallback.dot(chordDir));
  return fallback.lengthSq() > 1e-6 ? fallback.normalize() : new THREE.Vector3(-1, 0, 0);
}

interface TwinOrganicResult {
  pair?: [CableRoute, CableRoute];
  firstMatched: boolean;
}

function routeTwinOrganicHoses(
  pair0: [CablePort, CablePort],
  pair1: [CablePort, CablePort],
  bounds: THREE.Box3,
  obstacles: readonly CableObstacle[],
  previous: readonly CableRoute[],
  targetTubeLengthM: number,
  gravityDir: THREE.Vector3,
  effort: RouteEffort,
): TwinOrganicResult {
  const openDir = computeSharedOpenDir(pair0, pair1, bounds, gravityDir);
  const sepDir = pair1[0].position.clone().sub(pair0[0].position)
    .add(pair1[1].position.clone().sub(pair0[1].position));
  if (sepDir.lengthSq() > 1e-8) sepDir.normalize();
  else sepDir.copy(openDir);

  const avgChordM = (pair0[0].position.distanceTo(pair0[1].position)
    + pair1[0].position.distanceTo(pair1[1].position)) * 0.5;
  const presets = buildOrganicDrapePresets(avgChordM, targetTubeLengthM);

  const zero = new THREE.Vector3();
  const nudges = [0, 0.006, -0.006, 0.012, -0.012];
  const scratch = new THREE.Vector3();
  let firstMatched = false;

  for (const margin of [0.0025, 0.0006]) {
    if (effort.spent) break;
    const checker0 = createCableClearanceChecker(pair0, bounds, obstacles, hoseRadius, previous, margin, false, undefined, effort);
    if (!checker0) continue;
    const free0A = measureClearRay(pair0[0].position, pair0[0].normal, checker0, 0.12);
    const free0B = measureClearRay(pair0[1].position, pair0[1].normal, checker0, 0.12);
    if (free0A < 0.0025 || free0B < 0.0025) continue;

    let bestPair: [CableRoute, CableRoute] | undefined;
    let bestErr = Infinity;
    let validPairs = 0;

    for (const preset of presets) {
      const first = buildOrganicHoseRoute(
        pair0, checker0, preset, gravityDir, openDir, zero, targetTubeLengthM, free0A, free0B,
      );
      if (!first) continue;
      firstMatched = true;
      const checker1 = createCableClearanceChecker(pair1, bounds, obstacles, hoseRadius, [...previous, first], margin, false, undefined, effort);
      if (!checker1) continue;
      const free1A = measureClearRay(pair1[0].position, pair1[0].normal, checker1, 0.12);
      const free1B = measureClearRay(pair1[1].position, pair1[1].normal, checker1, 0.12);
      if (free1A < 0.0025 || free1B < 0.0025) continue;

      for (const nudge of nudges) {
        scratch.copy(sepDir).multiplyScalar(nudge);
        const second = buildOrganicHoseRoute(
          pair1, checker1, preset, gravityDir, openDir, scratch, targetTubeLengthM, free1A, free1B,
        );
        if (!second) continue;
        const avgLen = (first.curve.getLength() + second.curve.getLength()) * 0.5;
        const err = Math.abs(avgLen - targetTubeLengthM);
        validPairs++;
        if (err < bestErr) {
          bestErr = err;
          bestPair = [first, second];
        }
        if (err <= targetTubeLengthM * 0.08) return { pair: bestPair, firstMatched };
        break;
      }
      // Stop after finding up to 3 valid candidate pairs to keep rebuild latency tight
      if (validPairs >= 3) break;
    }
    if (bestPair) return { pair: bestPair, firstMatched };
  }
  return { pair: undefined, firstMatched };
}

function clearance(point: THREE.Vector3, host: string, obstacles: readonly CableObstacle[]) {
  let gap = Infinity;
  for (const obstacle of obstacles) {
    if (obstacle.key !== host) gap = Math.min(gap, obstacle.box.distanceToPoint(point));
  }
  return gap;
}

/**
 * Exit direction of a radiator port: the first one that leads out of the body, stays inside the case and clears the
 * other parts. The authored direction comes first, unless the marker was never turned (`authored` is false); then
 * it says nothing and the datum's "into the case" is tried before it.
 */
export function outwardRadiatorNormal(
  port: CablePort,
  toCase: THREE.Matrix4,
  obstacles: readonly CableObstacle[],
  caseBox: THREE.Box3,
  authored: boolean,
): THREE.Vector3 {
  const own = obstacles.filter((obstacle) => obstacle.key === port.host);
  const at = (axis: THREE.Vector3) => port.position.clone().addScaledVector(axis, .012);
  const [x, y, z] = [0, 1, 2].map((i) => new THREE.Vector3().setFromMatrixColumn(toCase, i).normalize());
  const fromOrigin = port.position.clone().sub(new THREE.Vector3().setFromMatrixPosition(toCase));
  if (fromOrigin.dot(x) < 0) x.negate();
  if (fromOrigin.dot(z) < 0) z.negate();
  const room = caseBox.clone().expandByScalar(-barbRadius);
  const isFree = (axis: THREE.Vector3) => room.containsPoint(at(axis))
    && clearance(at(axis), port.host, obstacles) >= barbRadius
    // An authored outlet into the case may be recessed in the body.
    && ((authored && axis === port.normal && axis.dot(y) > .5) || own.every(({ box }) => box.distanceToPoint(at(axis)) >= barbRadius));
  const order = authored ? [port.normal, y, z, x] : [y, port.normal, z, x];
  return [...order, y.clone().negate()].find(isFree) ?? port.normal;
}

/** `coarse` holds the solid boxes, which show whether the fitting would turn into its own part. */
function swivel(port: CablePort, obstacles: readonly CableObstacle[], coarse: readonly CableObstacle[], bounds: THREE.Box3): CablePort {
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
      if (gap < barbRadius + .0003 || coarse.some(o => o.key === port.host && o.box.containsPoint(p))) break;
      score += Math.min(hoseRadius, gap);
    }
    if (score > best) {
      best = score;
      normal = axis;
    }
  }
  return { ...port, normal };
}

function routeHose(
  pair: [CablePort, CablePort],
  bounds: THREE.Box3,
  obstacles: readonly CableObstacle[],
  coarse: readonly CableObstacle[],
  previous: readonly CableRoute[],
  splineOptions: SmoothSplineOptions,
  effort: RouteEffort,
) {
  const tight = pair.map(port => clearance(port.position, port.host, obstacles) < hoseRadius + .0005);
  if (!tight.some(Boolean)) {
    const direct = routeCableAvoidingObstacles(pair, bounds, obstacles, hoseRadius, previous, .021, false, undefined, .056, splineOptions, effort);
    if (direct) return direct;
    // A clear outlet may still need a swivel to get past the pump cover.
    tight[0] = true;
  }
  const rotated: [CablePort, CablePort] = [swivel(pair[0], obstacles, coarse, bounds), swivel(pair[1], obstacles, coarse, bounds)];
  for (const length of [.014, maxBarbReach]) {
    const radiusAt = (point: THREE.Vector3) => {
      const distance = Math.min(tight[0] ? point.distanceTo(pair[0].position) : Infinity,
        tight[1] ? point.distanceTo(pair[1].position) : Infinity);
      return THREE.MathUtils.lerp(barbRadius, hoseRadius, THREE.MathUtils.smoothstep(distance, length - .01, length));
    };
    for (const ports of [rotated, pair]) {
      const route = routeCableAvoidingObstacles(ports, bounds, obstacles, hoseRadius, previous, .021, false, radiusAt, .056, splineOptions, effort);
      if (route) return route;
      if (pair.every((port, i) => port.normal.equals(rotated[i].normal))) break;
    }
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
  // Bound the transition by distance travelled around a bend. The chord
  // to the socket can be shorter than the actual length of the fitting.
  const paths = ends.map(port => {
    const samples = port === route.ports[0] ? route.samples : [...route.samples].reverse();
    const edges = [];
    let length = 0;
    for (let i=1; i<samples.length && length < maxBarbReach; i++) {
      const line = new THREE.Line3(samples[i-1],samples[i]);
      edges.push({ line, length });
      length += line.distance();
    }
    return edges;
  });
  const nearest = new THREE.Vector3();
  const profile = (p: THREE.Vector3) => {
    const t = distance(p) / pitch;
    const i = Math.floor(t);
    if (i >= limits.length - 1) return hoseRadius;
    let arc = Infinity, error = Infinity;
    for (const path of paths) for (const {line,length} of path) {
      line.closestPointToPoint(p,true,nearest);
      const delta = nearest.distanceToSquared(p);
      if (delta < error) {
        error = delta;
        arc = length + line.start.distanceTo(nearest);
      }
    }
    const flare = THREE.MathUtils.smoothstep(arc, maxBarbReach - .01, maxBarbReach);
    return Math.max(minimum(p), THREE.MathUtils.lerp(limits[i], limits[i+1], t-i),
      THREE.MathUtils.lerp(barbRadius,hoseRadius,flare));
  };
  // The immutable sweep samples are queried repeatedly by the cable router.
  const radii = new Map(route.samples.map(p => [p, profile(p)]));
  route.radiusAt = p => radii.get(p) ?? profile(p);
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

const TUBE_SLEEVE = 'aio_tube_sleeve';
const TUBE_COLLAR = 'aio_tube_collar';

function aioTubeColors(whiteSleeve: boolean, styleId: CableStyleId): { sleeve: string; collar: string } {
  if (whiteSleeve) return { sleeve: '#dce0e8', collar: '#c6ccd6' };
  return {
    sleeve: styleId === 'titanium-grey' ? '#3a404c' : '#15181e',
    collar: styleId === 'black-vermilion' ? CABLE_STYLES[styleId].accentHex : '#2c3340',
  };
}

/**
 * Matches freshly built hoses to the cooler's selected finish: light sleeves for a light one, dark ones otherwise.
 * Null keeps the native look. The materials belong to `tubes` alone, so they are recoloured in place.
 */
export function applyAioTubeFinish(
  tubes: THREE.Object3D, finish: CaseFinishSpec | null, styleId: CableStyleId = 'carbon-black',
): void {
  if (!finish) return;
  const { r, g, b } = new THREE.Color(finish.albedoHex);
  const colors = aioTubeColors(0.2126 * r + 0.7152 * g + 0.0722 * b > 0.45, styleId);
  tubes.traverse((node) => {
    if (!(node instanceof THREE.Mesh) || !(node.material instanceof THREE.MeshStandardMaterial)) return;
    if (node.material.name === TUBE_SLEEVE) node.material.color.set(colors.sleeve);
    else if (node.material.name === TUBE_COLLAR) node.material.color.set(colors.collar);
  });
}

export function buildAioCoolantTubes(
  context: PowerCableSceneContext,
  styleId: CableStyleId = 'carbon-black',
  sharedWeaveTex?: THREE.CanvasTexture,
  whiteSleeve = false,
  targetTubeLengthM = 0.4,
): THREE.Group {
  // Hoses follow rigid mount datums. An obstructed fitting cannot move hardware.
  const coarse = context.obstacles ?? collectCableObstacles(context);
  const root = new THREE.Group();
  root.name = 'aio_coolant_tubes_root';
  context.caseRoot.updateWorldMatrix(true, true);
  const inverse = context.caseRoot.matrixWorld.clone().invert();
  const gravityDir = new THREE.Vector3(0, -1, 0).transformDirection(inverse);
  if (gravityDir.lengthSq() < 1e-6) gravityDir.set(0, -1, 0);
  else gravityDir.normalize();

  const resolve = (kind: 'block' | 'rad', index: number): CablePort | undefined => {
    for (const [host, object] of context.mountedHardware) {
      const marker = object.getObjectByName('port_' + (kind === 'block' ? 'tube' : 'rad') + '_' + index)
        ?? object.getObjectByName('aio_port_' + kind + '_' + index);
      if (!marker) continue;
      const frame = inverse.clone().multiply(marker.matrixWorld);
      const position = new THREE.Vector3().setFromMatrixPosition(frame);
      const normal = new THREE.Vector3(0, 0, 1).transformDirection(frame);
      // Inspect orientation relative to the hardware root (not just marker's local quaternion)
      // so markers nested under rotated sub-nodes keep consistent frames.
      const objInv = object.matrixWorld.clone().invert();
      const markerInObj = objInv.clone().multiply(marker.matrixWorld);
      const relQuat = new THREE.Quaternion().setFromRotationMatrix(markerInObj);
      const unturned = Math.abs(relQuat.w) > .999999;
      if (kind === 'rad') {
        const toCase = inverse.clone().multiply(object.matrixWorld);
        normal.copy(outwardRadiatorNormal({ host, position, normal }, toCase, coarse, context.caseBox, !unturned));
      } else if (unturned) {
        let faceSnapped = false;
        const localPos = new THREE.Vector3().setFromMatrixPosition(markerInObj);
        const localBody = getCachedLocalBody(object);
        if (!localBody.isEmpty()) {
          const worldScale = object.getWorldScale(new THREE.Vector3());
          const scaleRef = Math.max(1e-4, (Math.abs(worldScale.x) + Math.abs(worldScale.y) + Math.abs(worldScale.z)) / 3);
          const distMaxZ = Math.abs(localBody.max.z - localPos.z) * scaleRef;
          if (distMaxZ > 0.005) {
            const faces: Array<[number, THREE.Vector3]> = [
              [Math.abs(localBody.max.y - localPos.y) * Math.abs(worldScale.y || 1), new THREE.Vector3(0, 1, 0)],
              [Math.abs(localBody.max.x - localPos.x) * Math.abs(worldScale.x || 1), new THREE.Vector3(1, 0, 0)],
              [Math.abs(localPos.x - localBody.min.x) * Math.abs(worldScale.x || 1), new THREE.Vector3(-1, 0, 0)],
              [Math.abs(localPos.z - localBody.min.z) * Math.abs(worldScale.z || 1), new THREE.Vector3(0, 0, -1)],
            ];
            faces.sort((u, v) => u[0] - v[0]);
            if (faces[0][0] <= 0.0025) {
              const objFrame = inverse.clone().multiply(object.matrixWorld);
              const candidate = faces[0][1].clone().transformDirection(objFrame).normalize();
              const probe = position.clone().addScaledVector(candidate, 0.008);
              if (context.caseBox.containsPoint(probe) && clearance(probe, host, coarse) >= barbRadius) {
                normal.copy(candidate);
                faceSnapped = true;
              }
            }
          }
        }
        if (!faceSnapped) {
          const body = new THREE.Box3();
          for (const obstacle of coarse) if (obstacle.key === host) body.union(obstacle.box);
          const outward = position.clone().sub(body.getCenter(new THREE.Vector3())).normalize();
          if (normal.dot(outward) <= 0 && outward.lengthSq()) normal.copy(outward);
        }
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

  const resolvedTargetM = Number.isFinite(targetTubeLengthM) && targetTubeLengthM > 0
    ? THREE.MathUtils.clamp(targetTubeLengthM, 0.15, 0.8)
    : 0.4;

  let tubeMat: THREE.MeshStandardMaterial | undefined;
  let collarMat: THREE.MeshStandardMaterial | undefined;
  const ensureMaterials = () => {
    if (tubeMat && collarMat) return { tubeMat, collarMat };
    const weaveTex = sharedWeaveTex ?? (typeof document === 'undefined' ? null : createEpdmSleeveTexture());
    const colors = aioTubeColors(whiteSleeve, styleId);
    tubeMat = new THREE.MeshStandardMaterial({
      name: TUBE_SLEEVE,
      color: colors.sleeve,
      roughness: 0.78,
      metalness: 0.08,
      bumpMap: weaveTex,
      bumpScale: 0.00085,
      fog: false,
    });
    collarMat = new THREE.MeshStandardMaterial({
      name: TUBE_COLLAR,
      color: colors.collar,
      roughness: 0.3,
      metalness: 0.82,
      fog: false,
    });
    return { tubeMat, collarMat };
  };

  const disposeStagedGeometries = (objects: readonly THREE.Object3D[]) => {
    for (const obj of objects) {
      obj.traverse(node => {
        if (node instanceof THREE.Mesh) node.geometry.dispose();
      });
    }
  };

  const tryAssembleRoutes = (candidateRoutes: CableRoute[], obstacles: readonly CableObstacle[]): boolean => {
    for (const route of candidateRoutes) {
      flareBarb(route, obstacles, [...(context.previous ?? []), ...candidateRoutes.filter(other => other !== route)]);
    }
    const mats = ensureMaterials();
    const staged: THREE.Object3D[] = [];
    for (const route of candidateRoutes) {
      const routedLen = route.curve.getLength();
      const portChord = route.ports[0].position.distanceTo(route.ports[1].position);
      const mesh = new THREE.Mesh(hoseGeometry(route), mats.tubeMat);
      mesh.userData.route = route;
      mesh.userData.targetTubeLengthMm = Math.round(resolvedTargetM * 1000);
      mesh.userData.routedTubeLengthMm = Math.round(routedLen * 1000);
      mesh.userData.tubeTooShort = portChord > resolvedTargetM || routedLen > resolvedTargetM * 1.10;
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
          const lip = Math.max(barbRadius, Math.min(outer, clearance));
          const ring = new THREE.Mesh(new THREE.CylinderGeometry(lip, lip, length * lengthScale, 24), mats.collarMat);
          ring.position.y = offset * lengthScale;
          fitting.add(ring);
        }
        assembly.add(fitting);
      }
      if (!renderedRouteFits(assembly, route, context.caseBox, obstacles,
        [...(context.previous ?? []), ...candidateRoutes.filter(other => other !== route)])) {
        disposeStagedGeometries([...staged, assembly]);
        return false;
      }
      staged.push(...assembly.children.slice());
    }
    root.add(...staged);
    return true;
  };

  const routeAround = (obstacles: readonly CableObstacle[], hoseWork: number): boolean => {
    const effort = new RouteEffort(hoseWork);
    let extended = false;
    // Stage 1: Prefer synchronized organic twin-hose curves (natural drape + smooth sweep)
    for (const [p, q] of choices) {
      const attempt1 = routeTwinOrganicHoses([a, p], [b, q], context.caseBox, obstacles, context.previous ?? [], resolvedTargetM, gravityDir, effort);
      if (attempt1.pair && tryAssembleRoutes(attempt1.pair, obstacles)) {
        return true;
      }
      // Only retry reversed order if the first hose succeeded (second hose blocked by first)
      if (attempt1.firstMatched) {
        const attempt2 = routeTwinOrganicHoses([b, q], [a, p], context.caseBox, obstacles, context.previous ?? [], resolvedTargetM, gravityDir, effort);
        if (attempt2.pair && tryAssembleRoutes(attempt2.pair, obstacles)) {
          return true;
        }
      }
    }
    // Stage 2: Obstacle-avoiding 3D grid fallback with target-length drape + wide adaptive fillets
    const splineOptions: SmoothSplineOptions = {
      targetLength: resolvedTargetM,
      gravityDir,
      minBendRadius: Math.max(hoseRadius * 2.5, 0.014),
    };
    for (const [p,q] of choices) {
      const pairs: [CablePort, CablePort][] = [[a,p], [b,q]];
      for (const order of [pairs, pairs.slice().reverse()]) {
        const first = routeHose(order[0], context.caseBox, obstacles, coarse, context.previous ?? [], splineOptions, effort);
        if (!first) continue;
        // Only a build that lets a hose through gets the work to fit the second one beside it, and only once.
        if (!extended) effort.extend(hoseWork);
        extended = true;
        const second = routeHose(order[1], context.caseBox, obstacles, coarse, [...(context.previous ?? []), first], splineOptions, effort);
        if (second && tryAssembleRoutes([first, second], obstacles)) {
          return true;
        }
      }
    }
    return false;
  };
  // The boxes fill in L-shaped VRM sinks and rounded covers. Bound what is next to an outlet by its faces if they leave no way out.
  if (!routeAround(coarse, maxCoarseHoseWork)) {
    routeAround(collectCableObstacles(context, [a, b, c, d].map(port => port.position)), maxHoseWork);
  }
  return root;
}
