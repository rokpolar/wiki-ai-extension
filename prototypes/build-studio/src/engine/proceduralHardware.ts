import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';
import * as THREE from 'three';
import type {
  AirflowConfig,
  BuildSelection,
  CaseId,
  HardwareCatalogItem,
  PartCategory,
  PartFinishId,
  SocketId,
} from './types';
import { getCatalogItem } from './hardwareCatalog';
import { buildAioRadiatorStack, buildAioWaterblock, isAioCooler } from './aioBuilder';

/**
 * Generates studio-ready parametric 3D test hardware authored in each socket's
 * canonical local coordinate system so parts snap cleanly into LP-P8 and can later
 * be swapped 1:1 with gpt-6.3-astra GLB files.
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

export interface HardwareCaseContext {
  caseId: CaseId;
  /** When set on the top-fan socket, mount two fans side-by-side at z = ±value (meters) */
  dualFanOffsetZ?: number;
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

  // Center hub
  const hub = new THREE.Mesh(
    new THREE.CylinderGeometry(s * 0.16, s * 0.16, t * 0.72, 20),
    hubMat
  );
  hub.rotation.x = Math.PI / 2;
  group.add(hub);

  // 9 angled blades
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
    group.add(pivot);
  }

  return group;
}

/**
 * Mini-ITX Motherboard (170x170mm).
 * Socket origin = standoff mounting face (X=0), board faces -X (toward the window / +X in FormD T1
 * after the socket's RotZ(pi)).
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

  return g;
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

  return g;
}

/**
 * DDR5 pair authored in the DIMM-slot socket frame: module height toward -X (out of the board),
 * module length along Y, the two DIMMs stacked along Z (7.6mm pitch).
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
  rgbMat.userData.rgbColor = ledHex;
  rgbMat.userData.rgbIntensity = 2.0;
  const hasRgb = !item.id.includes('lp') && !isWhite;

  for (const z of [-0.0038, 0.0038]) {
    // PCB seated in the slot, heat spreader plates on both faces
    addBox(g, h, len, 0.0016, -h / 2, 0, z, pcbMat);
    addBox(g, h * 0.94, len * 0.96, 0.0026, -h / 2, 0, z - 0.0021, spreaderMat);
    addBox(g, h * 0.94, len * 0.96, 0.0026, -h / 2, 0, z + 0.0021, spreaderMat);
    if (hasRgb) {
      addBox(g, 0.004, len * 0.9, 0.0052, -h + 0.002, 0, z, rgbMat);
    }
  }
  return g;
}

/**
 * Procedural fallback SFX / SFX-L PSU centered at socket_psu_sfx, authored with its body toward -X
 * (window side in LP-P8; becomes +X / facing P04 under T1's RotY(pi) socket).
 */
function buildSfxPsu(item: HardwareCatalogItem, fin: PartFinishOverride | null): THREE.Group {
  const g = new THREE.Group();
  g.name = `hw_${item.id}`;

  const thk = (item.specs.heightMm ?? 63.5) * 0.001; // X depth toward the side panel
  const h = (item.specs.lengthMm ?? 100) * 0.001; // Y vertical (130mm for SFX-L)
  const d = (item.specs.widthMm ?? 125) * 0.001; // Z length along case
  const isSfxL = (item.formFactor ?? item.specs.formFactor) === 'SFX-L';

  const isSilver = item.id.includes('silver');
  const bodyMat = fin
    ? stdMat(fin.bodyHex, fin.metalness, fin.roughness)
    : stdMat(isSilver ? '#353c47' : '#181b21', 0.55, 0.42);
  const grilleMat = fin
    ? stdMat(fin.accentHex, fin.metalness, fin.roughness)
    : stdMat(isSilver ? '#a9b2bf' : '#2c323d', 0.78, 0.34);
  const labelAccent = stdMat(item.accentColor ?? '#facc15', 0.25, 0.42);
  const portMat = stdMat('#0e1014', 0.2, 0.65);

  // Chassis extends from X=0 toward -X
  addBox(g, thk, h, d, -thk / 2, 0, 0, bodyMat);
  addBox(g, 0.0015, h * 0.32, d * 0.62, -thk - 0.0005, -h * 0.22, 0, grilleMat);
  addBox(g, 0.002, h * 0.08, d * 0.52, -thk - 0.0008, -h * 0.1, 0, labelAccent);

  // Bottom modular connector bank
  for (let i = -2; i <= 2; i++) {
    addBox(g, 0.016, 0.006, 0.016, -thk * 0.5, -h / 2 - 0.002, i * 0.022, portMat);
  }

  // Side-facing intake fan (SFX: 92mm, SFX-L: 120mm class)
  const fan = createFanAssembly(isSfxL ? 112 : 86, 4, '#20252e', '#2d333f');
  fan.rotation.y = -Math.PI / 2;
  fan.position.set(-thk + 0.002, 0.005, 0);
  g.add(fan);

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
      return g;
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
    return g;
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

  return g;
}

function buildTopFanGroup(
  item: HardwareCatalogItem,
  fin: PartFinishOverride | null,
  dualFanOffsetZ?: number
): THREE.Group {
  const size = item.specs.fanSizeMm ?? 120;
  const thk = item.specs.heightMm ?? 25;
  const isBrown = item.id.includes('brown') || item.id === 'nf-a14x25';
  const frameHex = fin?.bodyHex ?? (isBrown ? '#cbb494' : '#1e232b');
  const bladeHex = fin?.accentHex ?? (isBrown ? '#6d412a' : '#2c323e');

  const wrap = new THREE.Group();
  wrap.name = `hw_${item.id}`;
  const zs = dualFanOffsetZ ? [-dualFanOffsetZ, dualFanOffsetZ] : [0];
  for (const z of zs) {
    const fan = createFanAssembly(size, thk, frameHex, bladeHex);
    fan.name = `hw_${item.id}_${z < 0 ? 'a' : 'b'}`;
    // Mount flush below the rail (Y = 0 downward by thk/2), fan face horizontal
    fan.rotation.x = Math.PI / 2;
    fan.position.set(0, -(thk * 0.001) / 2, z);
    wrap.add(fan);
  }
  return wrap;
}

export function buildProceduralHardwareForSelection(
  selection: BuildSelection,
  rgbEnabled: boolean,
  partFinishes: Partial<Record<PartCategory, PartFinishId>> = {},
  caseContext?: HardwareCaseContext,
  /** Catalog ids rendered procedurally even though they have a glbUrl (e.g. after a GLB load failure) */
  forceProceduralIds: ReadonlySet<string> = new Set()
): Map<SocketId, THREE.Group> {
  const mounted = new Map<SocketId, THREE.Group>();
  const finishFor = (cat: PartCategory): PartFinishOverride | null =>
    PART_FINISH_OVERRIDES[partFinishes[cat] ?? 'default'] ?? null;

  const mobo = getCatalogItem(selection.mobo);
  if (mobo && (!mobo.glbUrl || forceProceduralIds.has(mobo.id))) {
    mounted.set('socket_mobo_itx', buildMotherboard(mobo, rgbEnabled, finishFor('mobo')));
  }

  const ram = getCatalogItem(selection.ram);
  if (ram && (!ram.glbUrl || forceProceduralIds.has(ram.id))) {
    mounted.set('socket_ram_ddr5', buildRam(ram, rgbEnabled, finishFor('ram')));
  }

  const gpu = getCatalogItem(selection.gpu);
  if (gpu && (!gpu.glbUrl || forceProceduralIds.has(gpu.id))) {
    mounted.set('socket_gpu_pcie', buildGpu(gpu, rgbEnabled, finishFor('gpu')));
  }

  const psu = getCatalogItem(selection.psu);
  if (psu && (!psu.glbUrl || forceProceduralIds.has(psu.id))) {
    mounted.set('socket_psu_sfx', buildSfxPsu(psu, finishFor('psu')));
  }

  const cooler = getCatalogItem(selection.cooler);
  const topFan = getCatalogItem(selection.fan_top);
  const aioActive = isAioCooler(cooler);
  const caseId = caseContext?.caseId ?? 'lp-p8';

  if (cooler && (!cooler.glbUrl || forceProceduralIds.has(cooler.id))) {
    mounted.set(
      'socket_cooler_cpu',
      aioActive
        ? buildAioWaterblock(cooler, rgbEnabled, finishFor('cooler'), caseId)
        : buildCpuCooler(cooler, finishFor('cooler'))
    );
  }

  if (aioActive && cooler) {
    if (!cooler.radiatorGlbUrl || forceProceduralIds.has(cooler.id)) {
      mounted.set(
        'socket_fan_top_1',
        buildAioRadiatorStack(
          cooler,
          topFan,
          finishFor('cooler'),
          finishFor('fan_top'),
          caseId,
          createFanAssembly
        )
      );
    }
  } else if (topFan && (!topFan.glbUrl || forceProceduralIds.has(topFan.id))) {
    mounted.set(
      'socket_fan_top_1',
      buildTopFanGroup(topFan, finishFor('fan_top'), caseContext?.dualFanOffsetZ)
    );
  }

  const rearFan = getCatalogItem(selection.fan_rear);
  if (rearFan) {
    const size = rearFan.specs.fanSizeMm ?? 92;
    const thk = rearFan.specs.heightMm ?? 14;
    const isDual = rearFan.id === 'dual-nf-a9x25';
    const isBrown = isDual;
    const fin = finishFor('fan_rear');

    const makeRearWrap = (suffix: string) => {
      const fan = createFanAssembly(
        size,
        thk,
        fin?.bodyHex ?? (isBrown ? '#cbb494' : '#1e232b'),
        fin?.accentHex ?? (isBrown ? '#6d412a' : '#2c323e')
      );
      // Rear panel inner face is Z=0; fan extends inward along +Z
      fan.position.z = (thk * 0.001) / 2;
      const wrap = new THREE.Group();
      wrap.name = `hw_${rearFan.id}_${suffix}`;
      wrap.add(fan);
      return wrap;
    };

    mounted.set('socket_fan_rear_1', makeRearWrap('1'));
    if (isDual) {
      mounted.set('socket_fan_rear_2', makeRearWrap('2'));
    }
  }

  return mounted;
}

/**
 * Builds Stage 1 Airflow visualization arrows (blue = cool intake, orange-red = warm exhaust).
 * Placed on Three.js layer 1 with toneMapped: false so colors remain crisp under AgX.
 *
 * FormD T1: the 'top' fan socket is really the bottom dual-fan rail, so 'intake' flows UP (+Y) at
 * Z = ±dualFanOffsetZ, and subtle side-mesh arrows on -X/+X carry the opposite (exhaust/intake) flow.
 */
export function buildAirflowArrows(
  airflow: AirflowConfig,
  selection: BuildSelection,
  socketPositions: Map<SocketId, THREE.Vector3>,
  caseId: CaseId = 'lp-p8',
  dualFanOffsetZ = 0.064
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
    const pos = socketPositions.get('socket_fan_top_1');
    const isIntake = airflow.top === 'intake';
    if (hasTopCooling && pos) {
      const dir = new THREE.Vector3(0, isIntake ? 1 : -1, 0);
      for (const z of [-dualFanOffsetZ, dualFanOffsetZ]) {
        const start = new THREE.Vector3(pos.x, pos.y + (isIntake ? -0.058 : -0.012), pos.z + z);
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
    const rearIds: SocketId[] =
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
