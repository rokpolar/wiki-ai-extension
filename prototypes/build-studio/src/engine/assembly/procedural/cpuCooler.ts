import * as THREE from 'three';
import type { HardwareCatalogItem } from '../../domain/types';
import { deriveMountInterface } from '../matingSystem';
import { toDatum, stdMat, addBox, PartFinishOverride, PART_FINISH_OVERRIDES } from './materials';
import { createFanAssembly } from './fans';

export function buildCpuCooler(item: HardwareCatalogItem, fin: PartFinishOverride | null): THREE.Group {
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
