import * as THREE from 'three';

export interface DarkGamingDeskParams {
  deskWidth: number;
  deskDepth: number;
  deskCenterZ: number;
  matThickness: number;
  floorY: number;
  deskmatSurfaceMat: THREE.MeshStandardMaterial;
  cyanLedMat: THREE.MeshStandardMaterial;
  amberLedMat: THREE.MeshStandardMaterial;
  registerAccent: (mat: THREE.MeshStandardMaterial, color: string, intensity: number) => void;
}

export interface DarkGamingDeskBuild {
  group: THREE.Group;
  ownedTextures: THREE.Texture[];
}

function makeMat(params: THREE.MeshStandardMaterialParameters): THREE.MeshStandardMaterial {
  return new THREE.MeshStandardMaterial({ fog: false, ...params });
}

function addPart(
  parent: THREE.Object3D,
  geo: THREE.BufferGeometry,
  mat: THREE.Material,
  x: number,
  y: number,
  z: number,
  castShadow = false,
  receiveShadow = true,
): THREE.Mesh {
  const mesh = new THREE.Mesh(geo, mat);
  mesh.position.set(x, y, z);
  mesh.castShadow = castShadow;
  mesh.receiveShadow = receiveShadow;
  parent.add(mesh);
  return mesh;
}

function roundedRectShape(w: number, h: number, r: number): THREE.Shape {
  const hw = w / 2;
  const hh = h / 2;
  const cr = Math.min(r, hw * 0.45, hh * 0.45);
  const s = new THREE.Shape();
  s.moveTo(-hw + cr, -hh);
  s.lineTo(hw - cr, -hh);
  s.quadraticCurveTo(hw, -hh, hw, -hh + cr);
  s.lineTo(hw, hh - cr);
  s.quadraticCurveTo(hw, hh, hw - cr, hh);
  s.lineTo(-hw + cr, hh);
  s.quadraticCurveTo(-hw, hh, -hw, hh - cr);
  s.lineTo(-hw, -hh + cr);
  s.quadraticCurveTo(-hw, -hh, -hw + cr, -hh);
  return s;
}

function createRoundedSlabGeometry(
  w: number,
  thickness: number,
  d: number,
  cornerRadius: number,
  bevelSize = 0,
  uvScale = 0.55,
): THREE.BufferGeometry {
  const innerW = Math.max(0.01, w - bevelSize * 2);
  const innerD = Math.max(0.01, d - bevelSize * 2);
  const innerH = Math.max(0.0005, thickness - bevelSize * 2);
  const shape = roundedRectShape(innerW, innerD, Math.max(0.001, cornerRadius - bevelSize));
  const geo = new THREE.ExtrudeGeometry(shape, {
    depth: innerH,
    curveSegments: 10,
    bevelEnabled: bevelSize > 0,
    bevelThickness: bevelSize,
    bevelSize,
    bevelSegments: 2,
  });
  // Rotate so shape XY lies on XZ plane and extrude depth runs upward (+Y)
  geo.rotateX(-Math.PI / 2);
  geo.computeBoundingBox();
  const bb = geo.boundingBox!;
  // Anchor top face cleanly at local y = 0 (bottom at -thickness)
  geo.translate(0, -bb.max.y, 0);

  // Uniform meter-scale planar UVs so textures never stretch across wide rectangles
  const pos = geo.attributes.position;
  const norm = geo.attributes.normal;
  const uv = geo.attributes.uv;
  for (let i = 0; i < pos.count; i++) {
    const nx = Math.abs(norm.getX(i));
    const ny = Math.abs(norm.getY(i));
    const px = pos.getX(i);
    const py = pos.getY(i);
    const pz = pos.getZ(i);
    if (ny > 0.5) {
      uv.setXY(i, (px + w / 2) * uvScale, (pz + d / 2) * uvScale);
    } else if (nx > 0.5) {
      uv.setXY(i, (pz + d / 2) * uvScale, (py + thickness) * uvScale);
    } else {
      uv.setXY(i, (px + w / 2) * uvScale, (py + thickness) * uvScale);
    }
  }
  uv.needsUpdate = true;
  return geo;
}

/**
 * Generates a subtle matte carbon-micro-weave texture for the gaming desktop laminate.
 * Returns null in headless Node environments without a DOM canvas.
 */
function createCarbonDesktopTexture(): { map: THREE.CanvasTexture; bump: THREE.CanvasTexture } | null {
  if (typeof document === 'undefined') return null;
  const size = 256;
  const cCanvas = document.createElement('canvas');
  cCanvas.width = size;
  cCanvas.height = size;
  const cCtx = cCanvas.getContext('2d');
  if (!cCtx) return null;

  const bCanvas = document.createElement('canvas');
  bCanvas.width = size;
  bCanvas.height = size;
  const bCtx = bCanvas.getContext('2d');
  if (!bCtx) return null;

  const cImg = cCtx.createImageData(size, size);
  const bImg = bCtx.createImageData(size, size);

  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const idx = (y * size + x) * 4;
      // Fine 2x2 diagonal twill micro-carbon pattern
      const cell = ((x >> 2) + (y >> 2)) & 3;
      const diag = cell < 2 ? 1 : 0;
      const local = diag ? (x & 3) / 3 : (y & 3) / 3;
      const sheen = Math.sin(local * Math.PI);
      const base = 20 + diag * 5 + sheen * 4;
      cImg.data[idx] = Math.round(base);
      cImg.data[idx + 1] = Math.round(base + 3);
      cImg.data[idx + 2] = Math.round(base + 9);
      cImg.data[idx + 3] = 255;

      const bVal = Math.round(118 + diag * 16 + sheen * 10);
      bImg.data[idx] = bVal;
      bImg.data[idx + 1] = bVal;
      bImg.data[idx + 2] = bVal;
      bImg.data[idx + 3] = 255;
    }
  }
  cCtx.putImageData(cImg, 0, 0);
  bCtx.putImageData(bImg, 0, 0);

  const map = new THREE.CanvasTexture(cCanvas);
  map.colorSpace = THREE.SRGBColorSpace;
  map.wrapS = map.wrapT = THREE.RepeatWrapping;
  map.repeat.set(14, 14);
  map.anisotropy = 8;

  const bump = new THREE.CanvasTexture(bCanvas);
  bump.colorSpace = THREE.NoColorSpace;
  bump.wrapS = bump.wrapT = THREE.RepeatWrapping;
  bump.repeat.set(14, 14);
  bump.anisotropy = 8;

  return { map, bump };
}

/** Crisp tiny OLED numeric readout texture ("74.0") for the under-desk standing height controller. */
function createHeightControllerTexture(): THREE.CanvasTexture | null {
  if (typeof document === 'undefined') return null;
  const canvas = document.createElement('canvas');
  canvas.width = 128;
  canvas.height = 48;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;

  ctx.fillStyle = '#070a10';
  ctx.fillRect(0, 0, 128, 48);
  ctx.fillStyle = '#38bdf8';
  ctx.font = 'bold 28px monospace';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText('74.0', 64, 25);

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.needsUpdate = true;
  return tex;
}

/** Creates a sculpted low-profile tapered standing-desk T-foot geometry (oriented along Z). */
function createTaperedFootGeometry(width: number, length: number, centerH: number, tipH: number): THREE.BufferGeometry {
  const hl = length / 2;
  const shoulder = length * 0.14;
  const profile = new THREE.Shape();
  profile.moveTo(-hl, 0);
  profile.lineTo(hl, 0);
  profile.lineTo(hl, tipH * 0.72);
  profile.lineTo(hl - 0.012, tipH);
  profile.lineTo(shoulder, centerH);
  profile.lineTo(-shoulder, centerH);
  profile.lineTo(-hl + 0.012, tipH);
  profile.lineTo(-hl, tipH * 0.72);
  profile.closePath();

  const geo = new THREE.ExtrudeGeometry(profile, {
    depth: width,
    bevelEnabled: true,
    bevelThickness: 0.003,
    bevelSize: 0.003,
    bevelSegments: 2,
  });
  // Extrusion runs along +Z; rotate around Y so profile X aligns along Z and extrusion centers on X
  geo.rotateY(Math.PI / 2);
  geo.center();
  geo.computeBoundingBox();
  const bb = geo.boundingBox!;
  geo.translate(0, -bb.min.y, 0);
  return geo;
}

/**
 * Builds a flagship, multi-part pro gaming workstation desk:
 * - Chamfered matte-carbon tabletop with ergonomic front bevel & anodized gunmetal side rails
 * - Full-width magnetic hinged rear cable-management cover with shadow reveal & dual grommets
 * - Folded steel under-desk cable tray with internal surge-protector power strip
 * - Perimeter steel subframe, mounting gussets, hex flange bolts & dual-stage telescoping T-legs
 * - Sculpted tapered T-feet with 4 adjustable knurled rubber leveling glides
 * - Rounded 3D stitched-edge Cordura deskmat with raised overlock perimeter trim
 * - Machined rear aluminum ambient LED diffuser rail, front-right OLED height controller & left headphone hook
 */
export function buildDarkGamingDesk(params: DarkGamingDeskParams): DarkGamingDeskBuild {
  const {
    deskWidth,
    deskDepth,
    deskCenterZ,
    matThickness,
    floorY,
    deskmatSurfaceMat,
    cyanLedMat,
    amberLedMat,
    registerAccent,
  } = params;

  const group = new THREE.Group();
  group.name = 'dark_gaming_desk_assembly';
  const ownedTextures: THREE.Texture[] = [];

  const deskMinZ = deskCenterZ - deskDepth / 2; // -0.51
  const deskMaxZ = deskCenterZ + deskDepth / 2; // +0.41
  const deskH = 0.036;

  // Materials
  const carbonTex = createCarbonDesktopTexture();
  if (carbonTex) ownedTextures.push(carbonTex.map, carbonTex.bump);

  const desktopMat = makeMat({
    color: carbonTex ? '#c8d0df' : '#151923',
    map: carbonTex?.map ?? null,
    bumpMap: carbonTex?.bump ?? null,
    bumpScale: 0.0008,
    roughness: 0.46,
    metalness: 0.22,
  });
  const coverMat = makeMat({
    color: '#171c28',
    roughness: 0.44,
    metalness: 0.34,
  });
  const gunmetalMat = makeMat({
    color: '#2c3445',
    roughness: 0.3,
    metalness: 0.82,
  });
  const powderSteelMat = makeMat({
    color: '#11151e',
    roughness: 0.48,
    metalness: 0.68,
  });
  const darkRecessMat = makeMat({
    color: '#080a0f',
    roughness: 0.85,
    metalness: 0.12,
  });
  const rubberMat = makeMat({
    color: '#181b22',
    roughness: 0.88,
    metalness: 0.04,
  });
  const stitchedEdgeMat = makeMat({
    color: '#252d40',
    roughness: 0.86,
    metalness: 0.08,
  });

  // 1. Main beveled carbon-matte desktop slab (z = -0.390 .. +0.410, top face at y = 0)
  const coverDepth = 0.112;
  const coverGap = 0.004;
  const mainDepth = deskDepth - coverDepth - coverGap; // 0.804m
  const mainCenterZ = deskMaxZ - mainDepth / 2; // +0.008m
  const mainGeo = createRoundedSlabGeometry(deskWidth - 0.012, deskH, mainDepth, 0.012, 0.0025, 0.6);
  addPart(group, mainGeo, desktopMat, 0, 0, mainCenterZ, true, true);

  // Subtle ergonomic sloped front wrist bevel lip + brushed gunmetal front accent strip
  const frontAccent = new THREE.BoxGeometry(deskWidth - 0.06, 0.0045, 0.004);
  addPart(group, frontAccent, gunmetalMat, 0, -deskH + 0.008, deskMaxZ + 0.001, false, true);

  // Flush anodized gunmetal side edge rails wrapping left & right desktop edges
  const sideRailGeo = new THREE.BoxGeometry(0.008, deskH - 0.004, deskDepth - 0.014);
  for (const sx of [-(deskWidth / 2 - 0.002), deskWidth / 2 - 0.002]) {
    addPart(group, sideRailGeo, gunmetalMat, sx, -deskH / 2, deskCenterZ, true, true);
  }

  // 2. Full-width hinged magnetic rear cable-management cover (z = -0.510 .. -0.398)
  const coverCenterZ = deskMinZ + coverDepth / 2;
  const coverGeo = createRoundedSlabGeometry(deskWidth - 0.018, 0.018, coverDepth, 0.008, 0.0018, 0.5);
  addPart(group, coverGeo, coverMat, 0, -0.0004, coverCenterZ, true, true);

  // Dark recessed shadow-gap backing plate beneath the magnetic cover seam
  addPart(
    group,
    new THREE.BoxGeometry(deskWidth - 0.03, 0.016, coverDepth + 0.016),
    darkRecessMat,
    0,
    -0.027,
    coverCenterZ + 0.004,
    false,
    true,
  );

  // Center brushed-gunmetal finger-lift notch + twin rear hinge barrels
  addPart(group, new THREE.BoxGeometry(0.072, 0.0025, 0.012), gunmetalMat, 0, -0.001, coverCenterZ + coverDepth / 2 - 0.012, false, true);
  const hingeGeo = new THREE.CylinderGeometry(0.0055, 0.0055, 0.044, 14);
  hingeGeo.rotateZ(Math.PI / 2);
  for (const hx of [-0.56, 0.56]) {
    addPart(group, hingeGeo, gunmetalMat, hx, -0.008, deskMinZ + 0.005, false, true);
  }

  // Dual recessed cable pass-through grommets (monitor bay & PC rear I/O bay)
  const grommetOuterGeo = new THREE.CylinderGeometry(0.028, 0.028, 0.003, 24);
  const grommetWellGeo = new THREE.CylinderGeometry(0.021, 0.021, 0.004, 24);
  const grommetSlitGeo = new THREE.BoxGeometry(0.036, 0.0015, 0.005);
  for (const gx of [-0.22, 0.58]) {
    addPart(group, grommetOuterGeo, gunmetalMat, gx, -0.0002, coverCenterZ, false, true);
    addPart(group, grommetWellGeo, darkRecessMat, gx, 0.0001, coverCenterZ, false, false);
    addPart(group, grommetSlitGeo, rubberMat, gx, 0.0014, coverCenterZ - 0.006, false, false);
    addPart(group, grommetSlitGeo, rubberMat, gx, 0.0014, coverCenterZ + 0.006, false, false);
  }

  // 3. Folded sheet-metal under-desk cable management tray + internal surge power strip
  const trayW = 1.46;
  const trayD = 0.14;
  const trayBottomY = -0.142;
  const trayCenterZ = deskMinZ + 0.088;
  addPart(group, new THREE.BoxGeometry(trayW, 0.005, trayD), powderSteelMat, 0, trayBottomY, trayCenterZ, true, true);
  addPart(group, new THREE.BoxGeometry(trayW, 0.095, 0.005), powderSteelMat, 0, trayBottomY + 0.048, trayCenterZ - trayD / 2, true, true);
  addPart(group, new THREE.BoxGeometry(trayW, 0.042, 0.005), powderSteelMat, 0, trayBottomY + 0.021, trayCenterZ + trayD / 2, false, true);
  for (const tx of [-trayW / 2, trayW / 2]) {
    addPart(group, new THREE.BoxGeometry(0.006, 0.105, trayD), powderSteelMat, tx, trayBottomY + 0.052, trayCenterZ, false, true);
  }
  // Matte-black 6-outlet surge protector power strip seated inside tray
  addPart(group, new THREE.BoxGeometry(0.32, 0.028, 0.058), rubberMat, 0.18, trayBottomY + 0.017, trayCenterZ, false, true);
  const powerSwitchMat = makeMat({ color: '#f97316', emissive: '#f97316', emissiveIntensity: 1.1, roughness: 0.3 });
  registerAccent(powerSwitchMat, '#f97316', 1.1);
  addPart(group, new THREE.BoxGeometry(0.014, 0.006, 0.01), powerSwitchMat, 0.31, trayBottomY + 0.032, trayCenterZ, false, false);

  // 4. Heavy-duty perimeter steel subframe, crossbeams, gussets & dual-stage telescoping T-legs
  const legX = 0.76;
  const legZ = -0.055;
  const beamY = -deskH - 0.02;
  // Twin longitudinal box-section frame crossbeams
  addPart(group, new THREE.BoxGeometry(legX * 2 - 0.06, 0.038, 0.042), powderSteelMat, 0, beamY, legZ - 0.16, true, true);
  addPart(group, new THREE.BoxGeometry(legX * 2 - 0.06, 0.038, 0.042), powderSteelMat, 0, beamY, legZ + 0.16, true, true);
  // Center crossbar stiffener
  addPart(group, new THREE.BoxGeometry(0.036, 0.032, 0.28), powderSteelMat, 0, beamY, legZ, false, true);

  // Sculpted tapered steel T-foot geometry shared by both legs
  const footLen = 0.68;
  const footCenterH = 0.042;
  const footTipH = 0.016;
  const glideH = 0.012;
  const footGeo = createTaperedFootGeometry(0.078, footLen, footCenterH, footTipH);
  const boltGeo = new THREE.CylinderGeometry(0.0045, 0.0045, 0.006, 6);
  const glidePadGeo = new THREE.CylinderGeometry(0.021, 0.023, glideH, 18);
  const glideStemGeo = new THREE.CylinderGeometry(0.006, 0.006, 0.014, 12);
  const upperColGeo = createRoundedSlabGeometry(0.082, 0.37, 0.082, 0.009, 0.002, 1);
  const collarGeo = createRoundedSlabGeometry(0.088, 0.018, 0.088, 0.01, 0.002, 1);
  const lowerColGeo = createRoundedSlabGeometry(0.068, 0.295, 0.068, 0.008, 0.002, 1);

  for (const side of [-1, 1] as const) {
    const lx = side * legX;
    // Upper wing mounting bracket plate bolted to desktop underside
    addPart(group, new THREE.BoxGeometry(0.076, 0.012, 0.56), powderSteelMat, lx, -deskH - 0.006, legZ, true, true);
    // Visible anodized hex flange bolts along bracket
    for (const bz of [-0.24, -0.1, 0.1, 0.24]) {
      addPart(group, boltGeo, gunmetalMat, lx - side * 0.022, -deskH - 0.013, legZ + bz, false, false);
      addPart(group, boltGeo, gunmetalMat, lx + side * 0.022, -deskH - 0.013, legZ + bz, false, false);
    }

    // Upper outer motorized lift shroud (y = -0.042 .. -0.412)
    addPart(group, upperColGeo, powderSteelMat, lx, -deskH - 0.006, legZ, true, true);
    // Side decorative recessed gunmetal inlay stripe along upper column
    addPart(group, new THREE.BoxGeometry(0.004, 0.32, 0.016), gunmetalMat, lx + side * 0.041, -0.225, legZ, false, true);

    // Telescoping machined gunmetal collar sleeve (y = -0.412 .. -0.430)
    addPart(group, collarGeo, gunmetalMat, lx, -0.41, legZ, true, true);

    // Lower inner telescoping column (y = -0.422 .. -0.717)
    addPart(group, lowerColGeo, powderSteelMat, lx, -0.422, legZ, true, true);

    // Tapered T-foot resting cleanly on leveling glides above floorY
    const footBottomY = floorY + glideH;
    addPart(group, footGeo, powderSteelMat, lx, footBottomY, legZ, true, true);

    // Front & rear knurled adjustable rubber leveling glides resting flush at floorY
    for (const gz of [legZ - footLen / 2 + 0.045, legZ + footLen / 2 - 0.045]) {
      addPart(group, glidePadGeo, rubberMat, lx, floorY + glideH / 2, gz, true, true);
      addPart(group, glideStemGeo, gunmetalMat, lx, floorY + glideH + 0.003, gz, false, false);
    }
  }

  // 5. Rounded-corner 3D Stitched Cordura Deskmat (0.94 x 0.64m, top at y = +matThickness)
  const matW = 0.94;
  const matD = 0.64;
  const matR = 0.016;
  const matGeo = createRoundedSlabGeometry(matW - 0.005, matThickness, matD - 0.005, matR, 0.0005, 0.55);
  addPart(group, matGeo, deskmatSurfaceMat, 0, matThickness, deskCenterZ, false, true);

  // Dedicated 3D overlock stitched perimeter rim wrapping all 4 edges + rounded corners
  const outerMat = roundedRectShape(matW, matD, matR);
  const innerHole = roundedRectShape(matW - 0.008, matD - 0.008, matR - 0.004);
  outerMat.holes.push(innerHole);
  const stitchGeo = new THREE.ExtrudeGeometry(outerMat, {
    depth: matThickness + 0.0003,
    curveSegments: 10,
    bevelEnabled: true,
    bevelThickness: 0.0005,
    bevelSize: 0.0005,
    bevelSegments: 2,
  });
  stitchGeo.rotateX(-Math.PI / 2);
  stitchGeo.computeBoundingBox();
  stitchGeo.translate(0, -stitchGeo.boundingBox!.min.y, 0);
  addPart(group, stitchGeo, stitchedEdgeMat, 0, 0, deskCenterZ, false, true);

  // 6. Machined rear aluminum ambient LED diffuser rail (tucked under rear lip)
  const ledRailZ = deskMinZ - 0.007;
  const ledRailY = -0.02;
  addPart(group, new THREE.BoxGeometry(deskWidth - 0.08, 0.016, 0.014), gunmetalMat, 0, ledRailY, ledRailZ + 0.004, false, true);
  // Frosted dual-zone cyan (left) & amber (right) ambient LED diffusers
  addPart(group, new THREE.BoxGeometry(0.84, 0.008, 0.007), cyanLedMat, -0.44, ledRailY, ledRailZ - 0.004, false, false);
  addPart(group, new THREE.BoxGeometry(0.84, 0.008, 0.007), amberLedMat, 0.44, ledRailY, ledRailZ - 0.004, false, false);

  // 7. Front-right flush digital standing-desk height controller pod ("74.0")
  const podGroup = new THREE.Group();
  podGroup.name = 'desk_height_controller';
  podGroup.position.set(0.7, -deskH - 0.011, deskMaxZ - 0.016);
  addPart(podGroup, new THREE.BoxGeometry(0.118, 0.022, 0.044), powderSteelMat, 0, 0, 0, true, true);
  // Angled glossy face bezel
  const faceGroup = new THREE.Group();
  faceGroup.position.set(0, -0.001, 0.0225);
  faceGroup.rotation.x = -0.22;
  const oledTex = createHeightControllerTexture();
  if (oledTex) ownedTextures.push(oledTex);
  const oledMat = makeMat({
    color: '#ffffff',
    map: oledTex ?? null,
    emissive: '#38bdf8',
    emissiveMap: oledTex ?? null,
    emissiveIntensity: 1.25,
    roughness: 0.2,
    metalness: 0.05,
  });
  registerAccent(oledMat, '#38bdf8', 1.25);
  addPart(faceGroup, new THREE.PlaneGeometry(0.036, 0.013), oledMat, -0.028, 0, 0.001, false, false);
  // Tiny tactile preset & up/down buttons
  const btnGeo = new THREE.CylinderGeometry(0.0032, 0.0032, 0.0025, 10);
  btnGeo.rotateX(Math.PI / 2);
  for (let i = 0; i < 4; i++) {
    addPart(faceGroup, btnGeo, gunmetalMat, 0.005 + i * 0.012, 0, 0.001, false, false);
  }
  podGroup.add(faceGroup);
  group.add(podGroup);

  // 8. Front-left under-desk anodized aluminum headphone J-hook
  const hookGroup = new THREE.Group();
  hookGroup.name = 'desk_headphone_hook';
  hookGroup.position.set(-0.8, -deskH, deskMaxZ - 0.075);
  // Top clamp bracket
  addPart(hookGroup, new THREE.BoxGeometry(0.036, 0.006, 0.054), gunmetalMat, 0, -0.003, 0, false, true);
  // Vertical drop arm
  addPart(hookGroup, new THREE.BoxGeometry(0.028, 0.056, 0.007), gunmetalMat, 0, -0.031, -0.022, true, true);
  // Horizontal rubberized saddle + upturned lip
  addPart(hookGroup, new THREE.BoxGeometry(0.032, 0.008, 0.068), rubberMat, 0, -0.056, 0.012, true, true);
  addPart(hookGroup, new THREE.BoxGeometry(0.032, 0.018, 0.007), gunmetalMat, 0, -0.049, 0.044, false, true);
  group.add(hookGroup);

  return { group, ownedTextures };
}
