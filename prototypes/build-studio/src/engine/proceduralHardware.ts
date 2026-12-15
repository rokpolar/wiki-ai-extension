import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';
import * as THREE from 'three';
import type {
  AirflowConfig,
  BuildSelection,
  CaseId,
  HardwareCatalogItem,
  PartCategory,
  PartFinishId,
} from './types';
import { getCatalogItem } from './hardwareCatalog';
import { buildAioRadiatorStack, buildAioWaterblock, isAioCooler } from './aioBuilder';
import { BOARD_PORT_ATX24_DEFAULT, BOARD_SOCKET_DEFAULTS, PROCEDURAL_DATUM_ADAPTERS } from './datumDefaults';
import { MATE_NODE, SPEC_VERSION, deriveMountInterface, type SocketFrame } from './matingSystem';

/**
 * Generates studio-ready parametric stand-ins for parts without a (loadable) GLB.
 *
 * Mechanical Datum Contract v2: every procedural part honours the same local origin and axes as a real
 * normalized GLB (origin == `mate_primary`, see docs/sffwiki-3d-asset-spec.md), so the engine mounts it with the
 * very same `mountToSocket()` call. Builders that are easier to author around a centre point build in an
 * "authoring frame" and are mapped to the datum by a rigid adapter (`PROCEDURAL_DATUM_ADAPTERS`).
 */

export interface PartFinishOverride {
  bodyHex: string;
  accentHex: string;
  metalness: number;
  roughness: number;
}

/** Procedural-part finish overrides ('default' keeps each part's own colors). Real GLB parts are untouched. */
export const PART_FINISH_OVERRIDES: Record<PartFinishId, PartFinishOverride | null> = {
  default: null,
  'matte-black': { bodyHex: '#1a1d22', accentHex: '#2a2f37', metalness: 0.35, roughness: 0.62 },
  'arctic-white': { bodyHex: '#e6e9ee', accentHex: '#c4cad3', metalness: 0.3, roughness: 0.45 },
  'anodized-silver': { bodyHex: '#b8bfca', accentHex: '#8f98a5', metalness: 0.85, roughness: 0.28 },
  'copper-edition': { bodyHex: '#b8683c', accentHex: '#d17c4c', metalness: 0.88, roughness: 0.28 },
};

type DatumAdapterKey = keyof typeof PROCEDURAL_DATUM_ADAPTERS;

/** Wraps a builder's authoring-frame group in a datum-frame group whose origin is the part's `mate_primary`. */
function toDatum(authored: THREE.Group, adapter: DatumAdapterKey, mountInterface: string): THREE.Group {
  const outer = new THREE.Group();
  outer.name = authored.name;
  const a = PROCEDURAL_DATUM_ADAPTERS[adapter];
  authored.name = `${outer.name}_authoring`;
  authored.quaternion.set(...(a.quaternion as readonly [number, number, number, number]));
  authored.position.set(...(a.position as readonly [number, number, number]));
  outer.add(authored);
  addEmpty(outer, MATE_NODE, [0, 0, 0], [0, 0, 0, 1], { role: 'mate', mountInterface, assetSpecVersion: SPEC_VERSION });
  return outer;
}

function addEmpty(
  parent: THREE.Object3D,
  name: string,
  position: readonly [number, number, number],
  quaternion: readonly [number, number, number, number],
  userData: Record<string, unknown>
): THREE.Object3D {
  const empty = new THREE.Object3D();
  empty.name = name;
  empty.position.set(...position);
  empty.quaternion.set(...quaternion);
  empty.userData = { ...userData };
  parent.add(empty);
  return empty;
}

function stdMat(
  color: string,
  metalness = 0.25,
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

function createFanAssembly(
  sizeMm: number,
  thicknessMm: number,
  frameHex: string,
  bladeHex: string
): THREE.Group {
  const group = new THREE.Group();
  const s = sizeMm * 0.001;
  const t = thicknessMm * 0.001;
  const frameMat = stdMat(frameHex, 0.15, 0.55);
  const bladeMat = stdMat(bladeHex, 0.18, 0.48);
  const hubMat = stdMat('#1c2028', 0.5, 0.32);

  // Outer square bezel walls (4 bars leaving circular center open)
  const wall = s * 0.095;
  addBox(group, s, wall, t, 0, s / 2 - wall / 2, 0, frameMat);
  addBox(group, s, wall, t, 0, -s / 2 + wall / 2, 0, frameMat);
  addBox(group, wall, s - wall * 2, t, s / 2 - wall / 2, 0, 0, frameMat);
  addBox(group, wall, s - wall * 2, t, -s / 2 + wall / 2, 0, 0, frameMat);

  // Shroud ring
  const ring = new THREE.Mesh(
    new THREE.TorusGeometry(s * 0.445, wall * 0.48, 10, 28),
    frameMat
  );
  ring.scale.z = Math.max(0.5, t / (wall * 0.96));
  ring.castShadow = true;
  ring.receiveShadow = true;
  group.add(ring);

  const rotor = new THREE.Group();
  rotor.name = 'fan_rotor_1';

  // Center hub
  const hub = new THREE.Mesh(
    new THREE.CylinderGeometry(s * 0.16, s * 0.16, t * 0.72, 20),
    hubMat
  );
  hub.rotation.x = Math.PI / 2;
  rotor.add(hub);

  // 9 angled blades, grouped on the hub so the rotor can spin as one piece
  const bladeCount = 9;
  const bladeGeo = new THREE.BoxGeometry(s * 0.29, s * 0.085, t * 0.18);
  for (let i = 0; i < bladeCount; i++) {
    const angle = (i / bladeCount) * Math.PI * 2;
    const pivot = new THREE.Group();
    pivot.rotation.z = angle;
    const blade = new THREE.Mesh(bladeGeo, bladeMat);
    blade.position.set(s * 0.27, 0, 0);
    blade.rotation.x = 0.48;
    blade.castShadow = true;
    pivot.add(blade);
    rotor.add(pivot);
  }
  group.add(rotor);

  const ledMat = new THREE.MeshStandardMaterial({
    color: '#7ee7ff',
    emissive: '#7ee7ff',
    emissiveIntensity: 1.6,
    roughness: 0.25,
    metalness: 0.05,
  });
  ledMat.userData.isRgb = true;
  ledMat.userData.rgbColor = '#7ee7ff';
  ledMat.userData.rgbIntensity = 1.6;
  const ledRing = new THREE.Mesh(
    new THREE.TorusGeometry(s * 0.4, Math.max(0.0008, t * 0.08), 8, 24),
    ledMat,
  );
  ledRing.name = 'fan_rgb_ring';
  group.add(ledRing);

  return group;
}

/**
 * Mini-ITX Motherboard (170x170mm) in its authoring frame: standoff plane X=0, PCB toward -X, rear I/O -Z.
 * `buildProceduralPart('mobo')` maps it to `mobo.atx_family.v1` (PCB underside Y=0, +Y components) and embeds
 * the same child `socket_*` / `port_atx24` Empties a real B850-I.glb carries.
 */
function buildMotherboard(
  item: HardwareCatalogItem,
  rgbEnabled: boolean,
  fin: PartFinishOverride | null
): THREE.Group {
  const g = new THREE.Group();
  g.name = `hw_${item.id}`;

  const pcbMat = stdMat('#16191f', 0.15, 0.58);
  const vrmMat = fin
    ? stdMat(fin.bodyHex, fin.metalness, fin.roughness)
    : stdMat(item.id === 'rog-b850i' ? '#252b34' : '#2f3540', 0.78, 0.32);
  const ioMat = stdMat('#b4bcc8', 0.85, 0.28);
  const socketMat = stdMat('#9aa3b0', 0.8, 0.3);
  const ramMat = stdMat('#1b2028', 0.65, 0.3);
  const rgbMat = new THREE.MeshStandardMaterial({
    color: rgbEnabled ? item.accentColor ?? '#38bdf8' : '#3a4250',
    emissive: rgbEnabled ? item.accentColor ?? '#38bdf8' : '#000000',
    emissiveIntensity: rgbEnabled ? 2.2 : 0,
    roughness: 0.25,
    metalness: 0.1,
    fog: false,
  });
  rgbMat.userData.isRgb = true;
  rgbMat.userData.rgbZone = 'case_interior';
  rgbMat.userData.rgbColor = item.accentColor ?? '#38bdf8';
  rgbMat.userData.rgbIntensity = 2.2;

  // PCB (170x170x1.8mm), sits on -X side of standoff plane
  addBox(g, 0.0018, 0.17, 0.17, -0.0009, 0, 0, pcbMat);

  // Rear I/O shield + VRM heatsink block (rear = -Z)
  addBox(g, 0.036, 0.142, 0.032, -0.02, 0.01, -0.068, vrmMat);
  addBox(g, 0.038, 0.135, 0.006, -0.02, 0.01, -0.083, ioMat);

  // Top VRM heatsink
  addBox(g, 0.026, 0.022, 0.082, -0.015, 0.072, -0.01, vrmMat);

  // AM5 Socket frame
  addBox(g, 0.007, 0.044, 0.044, -0.005, 0.008, 0.004, socketMat);

  // M.2 / Chipset layered armor (below CPU)
  addBox(g, 0.024, 0.036, 0.088, -0.014, -0.048, -0.008, vrmMat);
  // Subtle RGB accent strip on VRM/M.2
  addBox(g, 0.003, 0.004, 0.064, -0.0265, -0.046, -0.008, rgbMat);

  // 2x DDR5 RAM modules (+Z front edge of ITX board)
  for (const zOff of [0.056, 0.066]) {
    addBox(g, 0.038, 0.132, 0.007, -0.021, 0.004, zOff, ramMat);
    addBox(g, 0.004, 0.128, 0.0055, -0.041, 0.004, zOff, rgbMat);
  }

  // PCIe x16 reinforced slot at bottom (-Y)
  addBox(g, 0.01, 0.009, 0.092, -0.007, -0.077, -0.012, ioMat);

  const outer = toDatum(g, 'mobo', deriveMountInterface('mobo'));
  outer.name = `hw_${item.id}`;
  for (const sock of BOARD_SOCKET_DEFAULTS) {
    addEmpty(outer, sock.name, sock.position, sock.quaternion, {
      role: 'socket',
      mountInterface: sock.mountInterface,
      exclusiveGroup: sock.exclusiveGroup,
      extraTravel: [...sock.extraTravel],
      assetSpecVersion: SPEC_VERSION,
    });
  }
  addEmpty(outer, 'port_atx24', BOARD_PORT_ATX24_DEFAULT.position, BOARD_PORT_ATX24_DEFAULT.quaternion, { role: 'port' });
  return outer;
}

/**
 * Procedural fallback horizontal direct-mount GPU mated to mobo:pcie_x16.
 * Socket origin = PCIe x16 slot center (X=0, Y=0, Z=0).
 * Card extends toward -X (window), hangs mostly downward (-Y), and spans from rear (-0.086m) forward (+Z).
 * Fan count comes from `item.fanCount` (2 / 3 / 4); falls back to 3 for >= 300mm cards, else 2.
 */
function buildGpu(
  item: HardwareCatalogItem,
  rgbEnabled: boolean,
  fin: PartFinishOverride | null
): THREE.Group {
  const g = new THREE.Group();
  g.name = `hw_${item.id}`;

  const len = (item.specs.lengthMm ?? 304) * 0.001;
  const wid = (item.specs.widthMm ?? 137) * 0.001;
  const thk = (item.specs.heightMm ?? 40) * 0.001;

  const isFe = item.id === 'rtx-5090-fe' || item.id === 'rtx-5080-fe';
  const isProArt = item.id === 'proart-4080s';

  const shroudMat = fin
    ? stdMat(fin.bodyHex, fin.metalness, fin.roughness)
    : stdMat(isFe ? '#23272e' : '#1b1f27', isFe ? 0.72 : 0.45, 0.34);
  const trimMat = fin
    ? stdMat(fin.accentHex, fin.metalness, fin.roughness)
    : stdMat(
        isFe ? '#363c46' : isProArt ? '#c79b52' : '#424b58',
        isFe ? 0.52 : 0.85,
        isFe ? 0.42 : 0.26
      );
  const finMat = stdMat('#15181e', 0.65, 0.45);
  const bracketMat = stdMat('#b0b8c4', 0.85, 0.25);
  const goldMat = stdMat('#d4a348', 0.85, 0.25);

  const ledColor = isFe ? '#f8fafc' : item.accentColor ?? '#38bdf8';
  const ledMat = new THREE.MeshStandardMaterial({
    color: rgbEnabled ? ledColor : '#404854',
    emissive: rgbEnabled ? ledColor : '#000000',
    emissiveIntensity: rgbEnabled ? (isFe ? 1.8 : 2.2) : 0,
    roughness: 0.2,
    metalness: 0.1,
    fog: false,
  });
  ledMat.userData.isRgb = true;
  ledMat.userData.rgbZone = 'gpu';
  ledMat.userData.rgbColor = ledColor;
  ledMat.userData.rgbIntensity = isFe ? 1.8 : 2.2;

  // Center card relative to PCIe slot: gold fingers at X=0, Y=0, Z=0; backplate +10mm above slot
  const xCenter = -wid / 2 + 0.002;
  const yCenter = 0.01 - thk / 2;
  const zRear = -0.086;
  const zCenter = zRear + len / 2;

  // PCIe gold finger connector tab plugged straight into slot origin (0,0,0)
  addBox(g, 0.012, 0.002, 0.098, 0.001, 0, 0, goldMat);

  addBox(g, wid * 0.94, thk * 0.82, len * 0.96, xCenter, yCenter, zCenter, finMat);
  addBox(g, wid, 0.004, len, xCenter, yCenter + thk / 2 - 0.002, zCenter, shroudMat);
  addBox(g, wid, 0.005, len, xCenter, yCenter - thk / 2 + 0.0025, zCenter, shroudMat);

  // Side trim facing window (-X)
  const outerX = xCenter - wid / 2;
  addBox(g, 0.005, thk * 0.94, len, outerX + 0.0025, yCenter, zCenter, trimMat);
  addBox(g, 0.0025, 0.0055, len * 0.24, outerX - 0.0005, yCenter + 0.002, zCenter * 0.88, ledMat);

  // Underside axial fans: 2 / 3 / 4 evenly spaced, sized to the card
  const fanCount = Math.max(
    1,
    Math.min(4, Math.round(item.fanCount ?? (item.specs.lengthMm && item.specs.lengthMm >= 300 ? 3 : 2)))
  );
  const fanSizeMm = Math.max(
    60,
    Math.min(110, Math.floor((len * 1000 * 0.9) / fanCount), Math.floor(wid * 1000 * 0.85))
  );
  for (let i = 0; i < fanCount; i++) {
    const fan = createFanAssembly(fanSizeMm, 8, '#181c22', '#262c36');
    fan.rotation.x = Math.PI / 2;
    fan.position.set(xCenter, yCenter - thk / 2 + 0.005, zRear + len * ((i + 0.5) / fanCount));
    g.add(fan);
  }

  // Rear PCIe I/O bracket plate
  addBox(g, wid * 0.9, thk * 0.92, 0.0025, xCenter, yCenter, zRear, bracketMat);

  return toDatum(g, 'gpu', deriveMountInterface('gpu'));
}

/**
 * ONE DDR5 module (`dimm.ddr5.v1`): the engine clones it onto every `socket_dimm_*`.
 * Authoring frame: height toward -X (out of the board), length along Y, thickness along Z, gold fingers at X=0.
 */
function buildRam(
  item: HardwareCatalogItem,
  rgbEnabled: boolean,
  fin: PartFinishOverride | null
): THREE.Group {
  const g = new THREE.Group();
  g.name = `hw_${item.id}`;

  const h = (item.specs.heightMm ?? 44) * 0.001;
  const len = (item.specs.lengthMm ?? 133.4) * 0.001;
  const isWhite = item.id.includes('white');
  const bodyHex = fin?.bodyHex ?? (isWhite ? '#e6e9ee' : '#1c2128');
  const spreaderMat = stdMat(bodyHex, fin?.metalness ?? 0.7, fin?.roughness ?? 0.34);
  const pcbMat = stdMat('#12151a', 0.15, 0.6);
  const ledHex = item.accentColor ?? '#38bdf8';
  const rgbMat = new THREE.MeshStandardMaterial({
    color: rgbEnabled ? ledHex : '#3a4250',
    emissive: rgbEnabled ? ledHex : '#000000',
    emissiveIntensity: rgbEnabled ? 2.0 : 0,
    roughness: 0.25,
    metalness: 0.1,
    fog: false,
  });
  rgbMat.userData.isRgb = true;
  rgbMat.userData.rgbZone = 'ram';
  rgbMat.userData.rgbColor = ledHex;
  rgbMat.userData.rgbIntensity = 2.0;
  const hasRgb = !item.id.includes('lp') && !isWhite;

  // PCB seated in the slot, heat spreader plates on both faces
  addBox(g, h, len, 0.0016, -h / 2, 0, 0, pcbMat);
  addBox(g, h * 0.94, len * 0.96, 0.0026, -h / 2, 0, -0.0021, spreaderMat);
  addBox(g, h * 0.94, len * 0.96, 0.0026, -h / 2, 0, 0.0021, spreaderMat);
  if (hasRgb) {
    addBox(g, 0.004, len * 0.9, 0.0052, -h + 0.002, 0, 0, rgbMat);
  }
  return toDatum(g, 'ram', deriveMountInterface('ram'));
}

/**
 * Procedural PSU authored directly in the `psu.*` datum: origin at the AC-inlet screw-face centre, body grows +Z,
 * +Y = spec top, fan grille on -Y (faces the case side vent), modular connector bank on the +Z face.
 */
function buildPsu(item: HardwareCatalogItem, fin: PartFinishOverride | null): THREE.Group {
  const g = new THREE.Group();
  g.name = `hw_${item.id}`;

  const formFactor = item.formFactor ?? item.specs.formFactor;
  const w = (item.specs.widthMm ?? 125) * 0.001; // X
  const t = (item.specs.heightMm ?? 63.5) * 0.001; // Y
  const len = (item.specs.lengthMm ?? 100) * 0.001; // Z (AC face -> modular face)
  const isSfxL = formFactor === 'SFX-L';

  const isSilver = item.id.includes('silver');
  const bodyMat = fin
    ? stdMat(fin.bodyHex, fin.metalness, fin.roughness)
    : stdMat(isSilver ? '#353c47' : '#181b21', 0.55, 0.42);
  const grilleMat = fin
    ? stdMat(fin.accentHex, fin.metalness, fin.roughness)
    : stdMat(isSilver ? '#a9b2bf' : '#2c323d', 0.78, 0.34);
  const labelAccent = stdMat(item.accentColor ?? '#facc15', 0.25, 0.42);
  const portMat = stdMat('#0e1014', 0.2, 0.65);

  addBox(g, w, t, len, 0, 0, len / 2, bodyMat);
  addBox(g, w * 0.62, 0.0015, len * 0.32, 0, -t / 2 - 0.0005, len * 0.72, grilleMat);
  addBox(g, w * 0.52, 0.002, len * 0.08, 0, -t / 2 - 0.0008, len * 0.6, labelAccent);

  // Modular connector bank on the +Z face
  for (let i = -2; i <= 2; i++) {
    addBox(g, 0.016, 0.016, 0.006, i * 0.022, 0, len + 0.002, portMat);
  }
  addEmpty(g, 'port_atx24', [-0.044, 0, len + 0.005], [0, 0, 0, 1], { role: 'port' });
  addEmpty(g, 'port_gpu_pwr', [0.044, 0, len + 0.005], [0, 0, 0, 1], { role: 'port' });

  // Intake fan behind the -Y grille (SFX: 92mm class, SFX-L: 120mm class)
  const fan = createFanAssembly(isSfxL ? 112 : 86, 4, '#20252e', '#2d333f');
  fan.rotation.x = Math.PI / 2;
  fan.position.set(0, -t / 2 + 0.002, len / 2 - 0.005);
  g.add(fan);

  addEmpty(g, MATE_NODE, [0, 0, 0], [0, 0, 0, 1], {
    role: 'mate',
    mountInterface: deriveMountInterface('psu', formFactor),
    assetSpecVersion: SPEC_VERSION,
  });
  return g;
}

/**
 * CPU air cooler mounted on the CPU IHS (X=0), extending toward -X.
 *  - 'low-profile' (coolerStyle): horizontal fin stack (Cu/other) or radial fin ring (AXP90-X53) + slim top fan
 *  - 'tower': dual tower with recessed center fan
 */
function buildCpuCooler(item: HardwareCatalogItem, fin: PartFinishOverride | null): THREE.Group {
  const g = new THREE.Group();
  g.name = `hw_${item.id}`;

  const h = (item.specs.heightMm ?? 135) * 0.001; // height along -X
  const w = (item.specs.widthMm ?? 125) * 0.001;
  const d = (item.specs.lengthMm ?? 110) * 0.001;

  const isCopper = item.id === 'axp90-x47-cu' || fin === PART_FINISH_OVERRIDES['copper-edition'];
  const isNoctua = item.brand === 'Noctua';
  const style = item.coolerStyle ?? item.specs.coolerStyle;
  const isLowProfile = style === 'low-profile';

  const finColor = fin?.bodyHex ?? (isCopper ? '#b8683c' : isNoctua && isLowProfile ? '#2b2724' : '#232830');
  const finMat = stdMat(
    finColor,
    fin?.metalness ?? (isCopper ? 0.88 : 0.72),
    fin?.roughness ?? (isCopper ? 0.28 : 0.36)
  );
  const topCapMat = stdMat(fin?.accentHex ?? (isCopper ? '#c67343' : '#181c22'), 0.78, 0.3);
  const pipeMat = stdMat(isCopper ? '#d17c4c' : '#9ca5b2', 0.88, 0.22);

  // Coldplate base
  addBox(g, 0.008, 0.042, 0.042, -0.004, 0, 0, pipeMat);

  if (isLowProfile) {
    const fanThk = isNoctua ? 0.014 : 0.014;
    const stackH = Math.max(0.012, h - 0.008 - fanThk);
    const fanSizeMm = item.specs.fanSizeMm ?? 92;
    const radial = item.id === 'axp90-x53-black';

    if (radial) {
      // Radial fin ring around the coldplate
      const rad = (Math.min(w, d) / 2) * 0.96;
      const blades = 40;
      for (let i = 0; i < blades; i++) {
        const pivot = new THREE.Group();
        pivot.rotation.x = (i / blades) * Math.PI * 2;
        addBox(pivot, stackH, 0.0014, rad - 0.014, -0.008 - stackH / 2, 0, 0.014 + (rad - 0.014) / 2, finMat);
        g.add(pivot);
      }
    } else if (fanSizeMm >= 120 && h >= 0.065) {
      // C-type under-fan low-profile cooler (e.g. NH-L12S): fan mounted BELOW upper fin canopy so low-profile RAM clears cleanly
      const underFanThk = 0.015;
      const canopyStart = Math.max(0.038, h - 0.022);
      const canopyH = Math.max(0.014, h - canopyStart);
      // 4 risers around coldplate supporting overhanging fin stack
      for (const rz of [-0.024, 0.024]) {
        const riser = new THREE.Mesh(new THREE.CylinderGeometry(0.003, 0.003, canopyStart, 10), pipeMat);
        riser.rotation.z = Math.PI / 2;
        riser.position.set(-canopyStart * 0.5, 0, rz);
        g.add(riser);
      }
      const slices = Math.max(14, Math.round(d * 1000 * 0.16));
      for (let i = 0; i < slices; i++) {
        const z = -d / 2 + ((i + 0.5) / slices) * d;
        addBox(g, canopyH, w * 0.94, 0.0016, -canopyStart - canopyH / 2, 0, z, finMat);
      }
      const fan = createFanAssembly(
        fanSizeMm * 0.86,
        underFanThk,
        isNoctua ? '#2b2522' : '#242932',
        isCopper ? '#b8683c' : isNoctua ? '#6f422b' : '#2d333f'
      );
      fan.rotation.y = -Math.PI / 2;
      fan.position.set(-canopyStart + underFanThk / 2 + 0.001, 0, -0.006);
      g.add(fan);
      return toDatum(g, 'cooler', deriveMountInterface('cooler'));
    } else {
      // Horizontal fin stack (fins parallel to the board)
      const slices = Math.max(10, Math.round(d * 1000 * 0.15));
      for (let i = 0; i < slices; i++) {
        const z = -d / 2 + ((i + 0.5) / slices) * d;
        addBox(g, stackH, w * 0.94, 0.0016, -0.008 - stackH / 2, 0, z, finMat);
      }
    }
    const fan = createFanAssembly(
      fanSizeMm,
      14,
      isNoctua ? '#2b2522' : '#242932',
      isCopper ? '#b8683c' : isNoctua ? '#6f422b' : '#2d333f'
    );
    fan.rotation.y = -Math.PI / 2;
    fan.position.set(-h + fanThk / 2, 0, 0);
    g.add(fan);
    return toDatum(g, 'cooler', deriveMountInterface('cooler'));
  }

  // Dual-tower / compact tower cooler with layered fins + recessed center fan
  const towerStart = 0.032;
  const towerLen = Math.max(0.04, h - towerStart - 0.006);
  const finCount = 22;
  for (const zTower of [-d * 0.28, d * 0.28]) {
    for (let i = 0; i < finCount; i++) {
      const x = -(towerStart + ((i + 0.5) / finCount) * towerLen);
      addBox(g, 0.0014, w * 0.94, d * 0.32, x, 0, zTower, finMat);
    }
    // Top decorative cover plate facing window (-X)
    addBox(g, 0.004, w * 0.95, d * 0.33, -h + 0.002, 0, zTower, topCapMat);
  }

  // 5 U-shaped heatpipe tips per tower (10 tips total)
  for (let i = -2; i <= 2; i++) {
    for (const zTower of [-d * 0.28, d * 0.28]) {
      const pipe = new THREE.Mesh(
        new THREE.CylinderGeometry(0.003, 0.003, h * 0.95, 10),
        pipeMat
      );
      pipe.rotation.z = Math.PI / 2;
      pipe.position.set(-h * 0.48, i * 0.02, zTower);
      g.add(pipe);
    }
  }

  // Center fan sized to stay strictly within tower height and between fin stacks
  const fanSizeMm = Math.min(96, Math.floor((towerLen - 0.006) * 1000));
  const fanRadiusM = (fanSizeMm * 0.001) / 2;
  const fanCenterX = Math.max(-(h - 0.006 - fanRadiusM), -(towerStart + towerLen * 0.5));
  const fan = createFanAssembly(
    fanSizeMm,
    20,
    isNoctua ? '#2b2522' : '#1b1f27',
    isNoctua ? '#6f422b' : '#2d333f'
  );
  fan.position.set(fanCenterX, 0, 0);
  g.add(fan);

  return toDatum(g, 'cooler', deriveMountInterface('cooler'));
}

/** ONE case fan (`fan.120.v1`): origin at the screw contact face centre, body grows +Y, fan plane in XZ. */
function buildFan(item: HardwareCatalogItem, fin: PartFinishOverride | null, defaults: { sizeMm: number; thicknessMm: number }): THREE.Group {
  const size = item.specs.fanSizeMm ?? defaults.sizeMm;
  const thk = item.specs.fanThicknessMm ?? item.specs.heightMm ?? defaults.thicknessMm;
  const isBrown = item.id.includes('brown') || item.id === 'nf-a14x25' || item.id === 'dual-nf-a9x25';
  const frameHex = fin?.bodyHex ?? (isBrown ? '#cbb494' : '#1e232b');
  const bladeHex = fin?.accentHex ?? (isBrown ? '#6d412a' : '#2c323e');

  const wrap = new THREE.Group();
  wrap.name = `hw_${item.id}`;
  const fan = createFanAssembly(size, thk, frameHex, bladeHex);
  fan.name = `hw_${item.id}_fan`;
  // createFanAssembly builds in the XY plane with its thickness along Z; stand it up so thickness runs +Y.
  fan.rotation.x = -Math.PI / 2;
  fan.position.set(0, (thk * 0.001) / 2, 0);
  wrap.add(fan);
  addEmpty(wrap, MATE_NODE, [0, 0, 0], [0, 0, 0, 1], {
    role: 'mate',
    mountInterface: deriveMountInterface('fan_top'),
    assetSpecVersion: SPEC_VERSION,
  });
  return wrap;
}

export type ProceduralKind = PartCategory | 'aio_radiator';

/**
 * Builds ONE procedural instance of `item` in its datum frame. The engine decides which sockets exist and
 * how many instances a part needs (e.g. one DIMM per `socket_dimm_*`, one fan per `socket_fan_top_*`).
 * `topFan` only feeds the fans attached to a procedural AIO radiator.
 */
export function buildProceduralPart(
  kind: ProceduralKind,
  item: HardwareCatalogItem,
  rgbEnabled: boolean,
  partFinishes: Partial<Record<PartCategory, PartFinishId>> = {},
  topFan: HardwareCatalogItem | null = null
): THREE.Group {
  const finishFor = (cat: PartCategory): PartFinishOverride | null =>
    PART_FINISH_OVERRIDES[partFinishes[cat] ?? 'default'] ?? null;
  switch (kind) {
    case 'mobo':
      return buildMotherboard(item, rgbEnabled, finishFor('mobo'));
    case 'ram':
      return buildRam(item, rgbEnabled, finishFor('ram'));
    case 'gpu':
      return buildGpu(item, rgbEnabled, finishFor('gpu'));
    case 'psu':
      return buildPsu(item, finishFor('psu'));
    case 'cooler':
      return isAioCooler(item)
        ? toDatum(buildAioWaterblock(item, rgbEnabled, finishFor('cooler')), 'cooler', deriveMountInterface('cooler'))
        : buildCpuCooler(item, finishFor('cooler'));
    case 'aio_radiator':
      return toDatum(
        buildAioRadiatorStack(item, topFan, finishFor('cooler'), finishFor('fan_top'), createFanAssembly),
        'rad',
        'rad.240.v1'
      );
    case 'fan_top':
      return buildFan(item, finishFor('fan_top'), { sizeMm: 120, thicknessMm: 25 });
    case 'fan_rear':
      return buildFan(item, finishFor('fan_rear'), { sizeMm: 92, thicknessMm: 14 });
  }
}

export type CpuSocketType = 'AM5' | 'LGA1700' | 'LGA1851';

export const SOCKET_CPU_SPEC = {
  AM5: { widthMm: 40, depthMm: 40, pcbMm: 1.2, ihsMm: 3.2 },
  LGA1700: { widthMm: 37.5, depthMm: 45, pcbMm: 1.2, ihsMm: 3.0 },
  LGA1851: { widthMm: 37.5, depthMm: 45, pcbMm: 1.2, ihsMm: 3.0 },
} as const;

export function socketCpuHeightM(socketType: CpuSocketType): number {
  const spec = SOCKET_CPU_SPEC[socketType];
  return (spec.pcbMm + spec.ihsMm) * 0.001;
}

export interface CpuSocketHost {
  name?: string;
  subtitle?: string;
  specs?: { socket?: string };
}

/** Motherboard socket text wins over the AM5 default. LGA1851 is tested before LGA1700. */
export function inferCpuSocketType(item: CpuSocketHost | null | undefined): CpuSocketType {
  const blob = `${item?.specs?.socket ?? ''} ${item?.name ?? ''} ${item?.subtitle ?? ''}`.toUpperCase();
  if (blob.includes('LGA1851')) return 'LGA1851';
  if (blob.includes('LGA1700')) return 'LGA1700';
  return 'AM5';
}

function etchTexture(label: string): THREE.CanvasTexture | null {
  if (typeof document === 'undefined') return null;
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 256;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  ctx.clearRect(0, 0, 256, 256);
  ctx.strokeStyle = 'rgba(28, 32, 36, 0.9)';
  ctx.lineWidth = 4;
  ctx.strokeRect(36, 78, 184, 100);
  ctx.fillStyle = 'rgba(24, 28, 32, 0.92)';
  ctx.font = '600 40px sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(label, 128, 128);
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return tex;
}

/** Notched octagon — the AM5 heatspreader silhouette, centred, in the XY plane (metres). */
function am5IhsShape(): THREE.Shape {
  const s = 0.018;
  const c = 0.0045;
  const nw = 0.0028;
  const nd = 0.0015;
  const pts: Array<[number, number]> = [
    [-s + c, -s], [-nw, -s], [-nw, -s + nd], [nw, -s + nd], [nw, -s], [s - c, -s],
    [s, -s + c], [s, -nw], [s - nd, -nw], [s - nd, nw], [s, nw], [s, s - c],
    [s - c, s], [nw, s], [nw, s - nd], [-nw, s - nd], [-nw, s], [-s + c, s],
    [-s, s - c], [-s, nw], [-s + nd, nw], [-s + nd, -nw], [-s, -nw], [-s, -s + c],
  ];
  const shape = new THREE.Shape();
  shape.moveTo(pts[0][0], pts[0][1]);
  for (const [x, y] of pts.slice(1)) shape.lineTo(x, y);
  shape.closePath();
  return shape;
}

/**
 * Representative socket CPU. Origin is the bottom contact face; the package grows in +Y
 * so the IHS top meets `socket_cooler_cpu` when the group is seated {@link socketCpuHeightM} below it.
 */
export function createSocketCpuMesh(socketType: CpuSocketType = 'AM5'): THREE.Group {
  const spec = SOCKET_CPU_SPEC[socketType];
  const pcbH = spec.pcbMm * 0.001;
  const ihsH = spec.ihsMm * 0.001;
  const group = new THREE.Group();
  group.name = `socket_cpu_${socketType}`;
  group.userData.socketType = socketType;
  group.userData.role = 'socket_cpu';
  group.userData.heightM = pcbH + ihsH;
  group.userData.origin = 'bottom-contact';
  group.userData.growth = '+Y';

  const pcbMat = stdMat(socketType === 'AM5' ? '#123f38' : '#1a3f32', 0.05, 0.66);
  pcbMat.name = 'SFF_PCB_Matte';
  const pcb = new THREE.Mesh(new THREE.BoxGeometry(spec.widthMm * 0.001, pcbH, spec.depthMm * 0.001), pcbMat);
  pcb.name = 'cpu_pcb';
  pcb.position.y = pcbH / 2;
  pcb.castShadow = true;
  pcb.receiveShadow = true;
  group.add(pcb);

  const nickel = stdMat('#c5c8cc', 0.92, 0.28);
  nickel.name = 'SFF_Alu_Anodized_Nickel';
  const ihs = new THREE.Group();
  ihs.name = 'cpu_ihs';
  if (socketType === 'AM5') {
    const geo = new THREE.ExtrudeGeometry(am5IhsShape(), { depth: ihsH, bevelEnabled: false, steps: 1, curveSegments: 1 });
    geo.rotateX(-Math.PI / 2);
    geo.translate(0, pcbH, 0);
    const lid = new THREE.Mesh(geo, nickel);
    lid.name = 'cpu_ihs_lid';
    lid.castShadow = true;
    lid.receiveShadow = true;
    ihs.add(lid);
  } else {
    const lowerH = ihsH * 0.55;
    const upperH = ihsH - lowerH;
    const lower = new THREE.Mesh(
      new THREE.BoxGeometry(spec.widthMm * 0.001 - 0.0035, lowerH, spec.depthMm * 0.001 - 0.004),
      nickel,
    );
    lower.position.y = pcbH + lowerH / 2;
    const upper = new THREE.Mesh(
      new THREE.BoxGeometry(spec.widthMm * 0.001 - 0.009, upperH, spec.depthMm * 0.001 - 0.011),
      nickel,
    );
    upper.position.y = pcbH + lowerH + upperH / 2;
    lower.castShadow = true;
    upper.castShadow = true;
    lower.receiveShadow = true;
    upper.receiveShadow = true;
    ihs.add(lower, upper);
  }
  group.add(ihs);

  const smd = new THREE.Group();
  smd.name = 'cpu_smd';
  const smdMat = stdMat('#d9d3c7', 0.08, 0.48);
  const smdH = 0.00045;
  const edgeX = spec.widthMm * 0.001 * 0.5 - 0.001;
  const edgeZ = spec.depthMm * 0.001 * 0.5 - 0.001;
  const spots: Array<[number, number]> = [
    [-edgeX, -edgeZ * 0.55], [edgeX, -edgeZ * 0.55], [-edgeX, edgeZ * 0.55], [edgeX, edgeZ * 0.55],
    [-edgeX * 0.45, -edgeZ], [edgeX * 0.45, -edgeZ], [-edgeX * 0.45, edgeZ], [edgeX * 0.45, edgeZ],
  ];
  for (const [x, z] of spots) {
    const cap = new THREE.Mesh(new THREE.BoxGeometry(0.00115, smdH, 0.0008), smdMat);
    cap.position.set(x, pcbH + smdH / 2, z);
    smd.add(cap);
  }
  group.add(smd);

  const markGeo = new THREE.ConeGeometry(0.0011, 0.00055, 3);
  markGeo.rotateY(Math.PI / 6);
  const mark = new THREE.Mesh(markGeo, stdMat('#d4a24a', 0.4, 0.42));
  mark.name = 'cpu_align_mark';
  mark.position.set(spec.widthMm * 0.001 * 0.36, pcbH + 0.0003, -spec.depthMm * 0.001 * 0.36);
  group.add(mark);

  const label = socketType;
  const etchMat = stdMat('#6e747c', 0.35, 0.46);
  const map = etchTexture(label);
  if (map) {
    etchMat.map = map;
    etchMat.transparent = true;
    etchMat.opacity = 0.92;
  }
  const etch = new THREE.Mesh(new THREE.PlaneGeometry(0.012, 0.006), etchMat);
  etch.name = 'cpu_etch';
  etch.userData.label = label;
  etch.rotation.x = -Math.PI / 2;
  etch.position.y = pcbH + ihsH - 0.00005;
  group.add(etch);
  return group;
}

/**
 * Board-local seat: the package bottom is one CPU-height below the cooler datum along the cooler's local -Y,
 * and explode travel is halfway between the motherboard and the cooler.
 */
export function deriveSocketCpuFrame(
  cooler: Pick<SocketFrame, 'position' | 'quaternion' | 'extraTravel'>,
  heightM: number,
): { position: THREE.Vector3; quaternion: THREE.Quaternion; extraTravel: [number, number, number] } {
  const down = new THREE.Vector3(0, -heightM, 0).applyQuaternion(cooler.quaternion);
  return {
    position: cooler.position.clone().add(down),
    quaternion: cooler.quaternion.clone(),
    extraTravel: [
      cooler.extraTravel[0] * 0.5,
      cooler.extraTravel[1] * 0.5,
      cooler.extraTravel[2] * 0.5,
    ],
  };
}

export function findEmbeddedCpuDatum(board: THREE.Object3D): { position: THREE.Vector3; quaternion: THREE.Quaternion } | null {
  const found: THREE.Object3D[] = [];
  board.updateWorldMatrix(true, true);
  board.traverse((child) => {
    if (found.length || child === board) return;
    if (/^(socket_cpu|mate_am5|mate_cpu)$/i.test(child.name)) found.push(child);
  });
  const node = found[0];
  if (!node) return null;
  const inverse = board.matrixWorld.clone().invert();
  const local = new THREE.Matrix4().multiplyMatrices(inverse, node.matrixWorld);
  const position = new THREE.Vector3();
  const quaternion = new THREE.Quaternion();
  const scale = new THREE.Vector3();
  local.decompose(position, quaternion, scale);
  return { position, quaternion: quaternion.normalize() };
}

export function buildSocketCpuMount(
  board: THREE.Object3D,
  item: CpuSocketHost | null,
  cooler: Pick<SocketFrame, 'position' | 'quaternion' | 'extraTravel'>,
): {
  name: 'socket_cpu';
  mountInterface: 'cpu.package.v1';
  position: THREE.Vector3;
  quaternion: THREE.Quaternion;
  extraTravel: [number, number, number];
  mesh: THREE.Group;
  socketType: CpuSocketType;
  heightM: number;
} {
  const socketType = inferCpuSocketType(item);
  const heightM = socketCpuHeightM(socketType);
  const derived = deriveSocketCpuFrame(cooler, heightM);
  const embedded = findEmbeddedCpuDatum(board);
  const position = derived.position;
  if (embedded && embedded.position.distanceTo(cooler.position) >= 0.0015) {
    position.copy(embedded.position);
  }
  return {
    name: 'socket_cpu',
    mountInterface: 'cpu.package.v1',
    position,
    quaternion: derived.quaternion,
    extraTravel: derived.extraTravel,
    mesh: createSocketCpuMesh(socketType),
    socketType,
    heightM,
  };
}

/**
 * Builds Stage 1 Airflow visualization arrows (blue = cool intake, orange-red = warm exhaust).
 * Placed on Three.js layer 1 with toneMapped: false so colors remain crisp under AgX.
 *
 * FormD T1: the 'top' fan sockets are really the bottom dual-fan rail, so 'intake' flows UP (+Y) at
 * every `socket_fan_top_*` position, and subtle side-mesh arrows on -X/+X carry the opposite (exhaust/intake) flow.
 */
export function buildAirflowArrows(
  airflow: AirflowConfig,
  selection: BuildSelection,
  socketPositions: ReadonlyMap<string, THREE.Vector3>,
  caseId: CaseId = 'lp-p8'
): THREE.Group {
  const root = new THREE.Group();
  root.name = 'airflow_arrows';
  if (!airflow.showArrows) return root;

  const parts: THREE.BufferGeometry[] = [];
  const intake = new THREE.Color('#38bdf8');
  const exhaust = new THREE.Color('#f97316');
  const createArrow = (
    origin: THREE.Vector3,
    dir: THREE.Vector3,
    length: number,
    isIntake: boolean,
    subtle = false
  ) => {
    const color = isIntake ? intake : exhaust;
    const rotation = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir.normalize());
    const shaftLen = length * 0.62;
    const headLen = length * 0.38;
    const thick = subtle ? 0.7 : 1;
    const shaft = new THREE.CylinderGeometry(0.0032 * thick, 0.0032 * thick, shaftLen, 10);
    const head = new THREE.ConeGeometry(0.009 * thick, headLen, 14);
    shaft.translate(0, shaftLen / 2, 0);
    head.translate(0, shaftLen + headLen / 2, 0);
    for (const geo of [shaft, head]) {
      geo.applyQuaternion(rotation).translate(origin.x, origin.y, origin.z);
      const rgba = new THREE.BufferAttribute(new Float32Array(geo.attributes.position.count * 4), 4);
      for (let i = 0; i < rgba.count; i++) {
        rgba.setXYZW(i, color.r, color.g, color.b, subtle ? 0.55 : 0.92);
      }
      geo.setAttribute('color', rgba);
      parts.push(geo);
    }
  };

  const finish = () => {
    const geometry = mergeGeometries(parts, false);
    for (const part of parts) part.dispose();
    const material = new THREE.MeshBasicMaterial({
      vertexColors: true, transparent: true, toneMapped: false, fog: false,
    });
    const mesh = new THREE.Mesh(geometry, material);
    mesh.layers.set(1);
    root.add(mesh);
    return root;
  };

  const hasTopCooling =
    Boolean(selection.fan_top) || isAioCooler(getCatalogItem(selection.cooler));

  if (caseId === 'formd-t1') {
    const isIntake = airflow.top === 'intake';
    if (hasTopCooling) {
      const dir = new THREE.Vector3(0, isIntake ? 1 : -1, 0);
      for (const [name, pos] of socketPositions) {
        if (!name.startsWith('socket_fan_top_')) continue;
        const start = new THREE.Vector3(pos.x, pos.y + (isIntake ? -0.058 : -0.012), pos.z);
        createArrow(start, dir, 0.055, isIntake);
      }
    }
    // Side mesh panels (P03 -X / P04 +X): flow opposite to the bottom fans
    const sideIntake = !isIntake;
    for (const sx of [-1, 1]) {
      for (const z of [-0.07, 0.04]) {
        const outward = new THREE.Vector3(sx, 0, 0);
        const dir = sideIntake ? outward.clone().negate() : outward;
        const startX = sideIntake ? sx * 0.1 : sx * 0.066;
        createArrow(new THREE.Vector3(startX, 0.13, z), dir, 0.04, sideIntake, true);
      }
    }
    return finish();
  }

  // Bottom GPU intake (natural upward flow into LP-P8 bottom vents)
  for (const zOff of [-0.07, 0.0, 0.07]) {
    createArrow(new THREE.Vector3(0, -0.02, zOff), new THREE.Vector3(0, 1, 0), 0.055, true);
  }

  // Top fan / AIO radiator arrows
  if (hasTopCooling) {
    const pos = socketPositions.get('socket_fan_top_1');
    if (pos) {
      const isIntake = airflow.top === 'intake';
      const dir = new THREE.Vector3(0, isIntake ? -1 : 1, 0);
      for (const xOff of [-0.032, 0.032]) {
        const start = pos
          .clone()
          .add(new THREE.Vector3(xOff, isIntake ? 0.05 : -0.02, 0));
        createArrow(start, dir, 0.062, isIntake);
      }
    }
  }

  // Rear fan arrows
  if (selection.fan_rear) {
    const rearIds =
      selection.fan_rear === 'dual-nf-a9x25'
        ? ['socket_fan_rear_1', 'socket_fan_rear_2']
        : ['socket_fan_rear_1'];
    const isIntake = airflow.rear === 'intake';
    const dir = new THREE.Vector3(0, 0, isIntake ? 1 : -1);
    for (const id of rearIds) {
      const pos = socketPositions.get(id);
      if (!pos) continue;
      const start = pos.clone().add(new THREE.Vector3(0, 0, isIntake ? -0.055 : 0.015));
      createArrow(start, dir, 0.062, isIntake);
    }
  }

  return finish();
}
