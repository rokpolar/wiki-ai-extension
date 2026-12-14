import * as THREE from 'three';
import type { PartFinishOverride } from './proceduralHardware';
import type { CableStyleId, CaseId, HardwareCatalogItem } from './types';
import { CABLE_STYLES } from './powerCables';

export const AIO_PORT_BLOCK_1 = 'aio_port_block_1';
export const AIO_PORT_BLOCK_2 = 'aio_port_block_2';
export const AIO_PORT_RAD_1 = 'aio_port_rad_1';
export const AIO_PORT_RAD_2 = 'aio_port_rad_2';

export function isAioCooler(item: HardwareCatalogItem | null | undefined): boolean {
  if (!item || item.category !== 'cooler') return false;
  return (item.coolerStyle ?? item.specs.coolerStyle) === 'aio';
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
  const size = 64;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.fillStyle = '#c0c5ce';
    ctx.fillRect(0, 0, size, size);
    for (let y = 0; y < size; y++) {
      for (let x = 0; x < size; x++) {
        const d1 = Math.sin(((x + y) / size) * Math.PI * 20) * 0.5 + 0.5;
        const d2 = Math.sin(((x - y) / size) * Math.PI * 20) * 0.5 + 0.5;
        const weave = 0.62 + 0.38 * Math.max(d1, d2);
        const v = Math.round(weave * 255);
        ctx.fillStyle = `rgb(${v},${v},${v})`;
        ctx.fillRect(x, y, 1, 1);
      }
    }
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(28, 3);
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
  fin: PartFinishOverride | null,
  caseId: CaseId = 'lp-p8'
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

  // Two 90-degree rotary compression fittings oriented toward the radiator bay so tubes never clip RAM:
  // - LP-P8 (socket identity): local +Y = world +Y (UP toward top radiator), spaced along Z
  // - FormD T1 (socket RotZ(pi)): local +Y = world -Y (DOWN toward bottom 240mm radiator), spaced along Z
  // In both cases, exiting along local +Y routes cleanly away from the DIMM slots (+Z)!
  const portX = -Math.min(pumpH * 0.6, pumpH - 0.01);
  const portYBase = radius * 0.96;
  const portNames = [AIO_PORT_BLOCK_1, AIO_PORT_BLOCK_2] as const;
  const zOffsets = caseId === 'formd-t1' ? [-0.011, 0.011] : [-0.011, 0.011];

  for (let i = 0; i < 2; i++) {
    const pz = zOffsets[i];
    // Elbow barrel protruding toward local +Y (world +Y in LP-P8, world -Y in T1)
    const collar = new THREE.Mesh(new THREE.CylinderGeometry(0.0062, 0.0066, 0.014, 14), fittingMat);
    collar.position.set(portX, portYBase + 0.005, pz);
    collar.castShadow = true;
    g.add(collar);

    const portMarker = new THREE.Object3D();
    portMarker.name = portNames[i];
    portMarker.position.set(portX, portYBase + 0.012, pz);
    g.add(portMarker);
  }

  return g;
}

/**
 * Elements 2 & 3: Shared 120 / 240 / 280 / 360mm Radiator + Attached Fans
 * mounted in `socket_fan_top_1`.
 * Exposes `aio_port_rad_1` and `aio_port_rad_2` markers for dynamic braided tube routing.
 */
export function buildAioRadiatorStack(
  cooler: HardwareCatalogItem,
  fanItem: HardwareCatalogItem | null,
  coolerFin: PartFinishOverride | null,
  fanFin: PartFinishOverride | null,
  caseId: CaseId,
  createFanFn: (sizeMm: number, thicknessMm: number, frameHex: string, bladeHex: string) => THREE.Group
): THREE.Group {
  const root = new THREE.Group();
  root.name = `hw_aio_rad_${cooler.id}`;

  const rawRadSize = cooler.specs.radiatorSizeMm ?? (caseId === 'formd-t1' ? 240 : 120);
  const radSize = rawRadSize >= 360 ? 360 : rawRadSize >= 280 ? 280 : rawRadSize >= 240 ? 240 : rawRadSize === 140 ? 140 : 120;
  const fanCount = radSize >= 360 ? 3 : radSize >= 240 ? 2 : 1;
  const fanSizeMm = radSize === 280 || radSize === 140 ? 140 : 120;
  const radThkM = Math.max(0.018, Math.min(0.045, (cooler.specs.radiatorThicknessMm ?? 27) * 0.001));
  const fanThkMm = fanItem
    ? fanItem.specs.fanThicknessMm ?? fanItem.specs.heightMm ?? 25
    : caseId === 'formd-t1'
      ? 15
      : 25;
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

  const isT1 = caseId === 'formd-t1';
  // Positioning inside socket_fan_top_1:
  // - FormD T1: socket is at Y=36mm above bottom floor (inner floor ~6mm, mobo bottom ~45.5mm).
  //   Place radiator core on top (local Y = +0.008m downward by radThkM) so ports face +Y into chassis,
  //   and mount fans directly beneath the radiator facing the bottom mesh.
  // - LP-P8: socket is at Y=254mm top rail. Place radiator directly below rail (local Y = 0 downward),
  //   and mount fan directly beneath radiator, ports facing -Y toward CPU/PSU cavity.
  const radTopY = isT1 ? 0.008 : 0.0;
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
  // T1: ports point +Y (up into PSU/mobo cavity) offset toward +X (mobo chamber side!)
  // LP-P8: ports point -Y (down into interior) centered
  const portDirY = isT1 ? 1 : -1;
  const portBaseY = isT1 ? radTopY : radTopY - radThkM;
  const portXs = isT1 ? [0.012, 0.036] : [-0.016, 0.016];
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

/**
 * Element 4: Dynamic 2-strand braided EPDM coolant tubes routing from the live
 * waterblock ports (`aio_port_block_1/2`) to the radiator front tank ports (`aio_port_rad_1/2`).
 * Coordinates must already be in `caseRoot` local space so spine shifts track automatically.
 */
export function buildAioCoolantTubes(
  blockPort1: THREE.Vector3,
  blockPort2: THREE.Vector3,
  radPort1: THREE.Vector3,
  radPort2: THREE.Vector3,
  caseId: CaseId,
  styleId: CableStyleId = 'carbon-black',
  sharedWeaveTex?: THREE.CanvasTexture,
  whiteSleeve = false
): THREE.Group {
  const root = new THREE.Group();
  root.name = 'aio_coolant_tubes_root';

  const weaveTex = sharedWeaveTex ?? createEpdmSleeveTexture();
  const style = CABLE_STYLES[styleId];
  const tubeMat = new THREE.MeshStandardMaterial({
    color: whiteSleeve ? '#dce0e8' : styleId === 'titanium-grey' ? '#3a404c' : '#15181e',
    roughness: 0.84,
    metalness: 0.06,
    bumpMap: weaveTex,
    bumpScale: 0.00065,
    fog: false,
  });
  const collarMat = new THREE.MeshStandardMaterial({
    color: whiteSleeve ? '#c6ccd6' : styleId === 'black-vermilion' ? style.accentHex : '#2c3340',
    roughness: 0.3,
    metalness: 0.82,
    fog: false,
  });

  // Pair ports cleanly so the two tubes run parallel without crossing:
  // Sort block ports by Z (rear -> front) and rad ports by X (inner -> outer)
  const bPorts = [blockPort1.clone(), blockPort2.clone()].sort((a, b) => a.z - b.z);
  const rPorts = [radPort1.clone(), radPort2.clone()].sort((a, b) => a.x - b.x);
  const isT1 = caseId === 'formd-t1';

  const tubeRadius = 0.0052; // 10.4mm OD realistic braided AIO tubing

  for (let i = 0; i < 2; i++) {
    const start = bPorts[i];
    const end = rPorts[i];

    let ctrlPts: THREE.Vector3[];
    if (isT1) {
      // FormD T1: exit bottom of waterblock (-Y), sweep cleanly under the mobo/RAM/PSU
      // through the open lower-front channel (Y ~ 0.056m), then drop into bottom 240mm rad ports (+Y entry)
      const laneX = THREE.MathUtils.lerp(start.x, end.x, 0.35) + (i === 0 ? -0.006 : 0.008);
      const lowY = Math.max(end.y + 0.016, 0.058) + (i === 0 ? 0.0 : 0.009);
      ctrlPts = [
        start,
        new THREE.Vector3(start.x, start.y - 0.018, start.z + 0.004),
        new THREE.Vector3(laneX, lowY, THREE.MathUtils.lerp(start.z, end.z, 0.32)),
        new THREE.Vector3(
          THREE.MathUtils.lerp(laneX, end.x, 0.65),
          lowY + 0.004,
          THREE.MathUtils.lerp(start.z, end.z, 0.78)
        ),
        new THREE.Vector3(end.x, end.y + 0.018, end.z),
        end,
      ];
    } else {
      // LP-P8: exit top of waterblock (+Y), arc gently toward the window side (-X) above the RAM
      // and curve cleanly upward into the top 120mm radiator front tank (-Y entry)
      const laneX = Math.min(start.x, end.x) - 0.008 - i * 0.012;
      const midY = THREE.MathUtils.lerp(start.y, end.y, 0.55);
      ctrlPts = [
        start,
        new THREE.Vector3(start.x - 0.003, start.y + 0.016, start.z + 0.006),
        new THREE.Vector3(laneX, midY, THREE.MathUtils.lerp(start.z, end.z, 0.55) + 0.018),
        new THREE.Vector3(end.x, end.y - 0.018, end.z + 0.006),
        end,
      ];
    }

    const curve = new THREE.CatmullRomCurve3(ctrlPts, false, 'centripetal', 0.5);
    const tubeGeo = new THREE.TubeGeometry(curve, 40, tubeRadius, 10, false);
    const tubeMesh = new THREE.Mesh(tubeGeo, tubeMat);
    tubeMesh.castShadow = true;
    tubeMesh.receiveShadow = true;
    root.add(tubeMesh);

    // Anodized compression collars at start and end ports
    for (const t of [0.02, 0.98]) {
      const pos = curve.getPointAt(t);
      const tan = curve.getTangentAt(t).normalize();
      const collar = new THREE.Mesh(
        new THREE.CylinderGeometry(tubeRadius * 1.24, tubeRadius * 1.24, 0.009, 14),
        collarMat
      );
      collar.position.copy(pos);
      collar.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), tan);
      collar.castShadow = true;
      root.add(collar);
    }
  }

  return root;
}
