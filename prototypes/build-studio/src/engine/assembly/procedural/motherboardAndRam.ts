import * as THREE from 'three';
import type { HardwareCatalogItem } from '../../domain/types';
import { BOARD_PORT_ATX24_DEFAULT, BOARD_SOCKET_DEFAULTS } from '../../domain/datumDefaults';
import { SPEC_VERSION, deriveMountInterface } from '../matingSystem';
import { toDatum, addEmpty, stdMat, addBox, PartFinishOverride } from './materials';

export function buildMotherboard(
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

export function buildRam(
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
