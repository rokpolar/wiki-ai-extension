import * as THREE from 'three';
import type { HardwareCatalogItem } from '../../domain/types';
import { MATE_NODE, SPEC_VERSION, deriveMountInterface } from '../matingSystem';
import { toDatum, addEmpty, stdMat, addBox, PartFinishOverride } from './materials';
import { createFanAssembly } from './fans';

export function buildGpu(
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

export function buildPsu(item: HardwareCatalogItem, fin: PartFinishOverride | null): THREE.Group {
  const g = new THREE.Group();
  g.name = `hw_${item.id}`;

  const formFactor = item.formFactor ?? item.specs.formFactor;
  const w = (item.specs.widthMm ?? 125) * 0.001; // X
  const t = (item.specs.heightMm ?? 63.5) * 0.001; // Y
  const len = (item.specs.lengthMm ?? 100) * 0.001; // Z (AC face -> modular face)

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
