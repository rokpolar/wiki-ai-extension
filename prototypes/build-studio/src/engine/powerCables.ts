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
  curve: THREE.CatmullRomCurve3,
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
    widthAxis = new THREE.Vector3(0, 1, 0);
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
  controlPoints: THREE.Vector3[];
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
  const curve = new THREE.CatmullRomCurve3(params.controlPoints, false, 'centripetal', 0.5);
  const samples = 44;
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
      const geo = new THREE.TubeGeometry(strandCurve, 44, params.strandRadius, 6, false);
      const useAccent = params.accentCols?.has(c) ?? false;
      const mesh = new THREE.Mesh(geo, useAccent ? params.accentMat : params.primaryMat);
      mesh.castShadow = true;
      mesh.receiveShadow = true;
      group.add(mesh);
    }
  }

  // Add machined cable combs at specified curve parameters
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

/**
 * Builds the two visible custom SFF power cables:
 * 1. Motherboard 24-pin ATX cable: B850-I 12__ATX_24_pin -> SF1000 bottom ATX modular sockets
 * 2. GPU 12V-2x6 power cable: RTX 5090 FE 19__12V-2x6 -> SF1000 bottom PCIe modular socket
 *
 * `caseId` selects the verified zero-clip route set. For 'formd-t1', `spineDeltaX` (meters, relative to
 * the default 3.0 spine) shifts the motherboard end of the ATX cable; the PSU and GPU ends are fixed.
 */
export function buildPowerCables(
  selection: BuildSelection,
  styleId: CableStyleId,
  mountedSockets?: ReadonlySet<string>,
  caseId: CaseId = 'lp-p8',
  spineDeltaX = 0
): THREE.Group {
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
