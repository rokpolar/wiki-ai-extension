import * as THREE from 'three';
import type { HardwareCatalogItem } from '../../domain/types';
import { MATE_NODE, SPEC_VERSION, deriveMountInterface } from '../matingSystem';
import { addEmpty, stdMat, addBox, PartFinishOverride } from './materials';

export function createFanAssembly(
  sizeMm: number,
  thicknessMm: number,
  frameHex: string,
  hubHex: string
): THREE.Group {
  const group = new THREE.Group();
  const s = sizeMm * 0.001;
  const t = thicknessMm * 0.001;
  const frameMat = stdMat(frameHex, 0.15, 0.55);
  const hubMat = stdMat(hubHex, 0.5, 0.32);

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

  // The placeholder shows only the stationary frame and motor.
  const hub = new THREE.Mesh(
    new THREE.CylinderGeometry(s * 0.16, s * 0.16, t * 0.72, 20),
    hubMat
  );
  hub.rotation.x = Math.PI / 2;
  group.add(hub);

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

export function buildFan(item: HardwareCatalogItem, fin: PartFinishOverride | null, defaults: { sizeMm: number; thicknessMm: number }): THREE.Group {
  const size = item.specs.fanSizeMm ?? defaults.sizeMm;
  const thk = item.specs.fanThicknessMm ?? item.specs.heightMm ?? defaults.thicknessMm;
  const isBrown = item.id.includes('brown') || item.id === 'nf-a14x25' || item.id === 'dual-nf-a9x25';
  const frameHex = fin?.bodyHex ?? (isBrown ? '#cbb494' : '#1e232b');
  const hubHex = fin?.accentHex ?? (isBrown ? '#6d412a' : '#2c323e');

  const wrap = new THREE.Group();
  wrap.name = `hw_${item.id}`;
  const fan = createFanAssembly(size, thk, frameHex, hubHex);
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
