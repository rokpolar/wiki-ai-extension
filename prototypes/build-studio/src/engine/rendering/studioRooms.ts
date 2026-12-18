import * as THREE from 'three';
import type { StudioPresetDef } from '../domain/presets';
import type { SurfaceTextureSet } from './pbrTextures';
import type { StudioPresetId } from '../domain/types';

export interface StudioRoomHandle {
  root: THREE.Group;
  /** Call whenever camera moves so outer walls never obstruct rear/telephoto orbits */
  updateForCamera: (cameraWorldPos: THREE.Vector3) => void;
  /** Toggle visibility of indirect RGB/accent LEDs inside the room */
  setAccentLightsEnabled: (enabled: boolean) => void;
  /** Dispose only room-owned geometries and materials (never shared floor PBR textures) */
  dispose: () => void;
}

interface WallGuard {
  group: THREE.Object3D;
  axis: 'x' | 'z';
  /** Wall is visible when camera[axis] > threshold (if keepAbove) else < threshold */
  threshold: number;
  keepAbove: boolean;
}

function makeStandardMat(
  params: THREE.MeshStandardMaterialParameters
): THREE.MeshStandardMaterial {
  return new THREE.MeshStandardMaterial({
    fog: false,
    ...params,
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
  mat: THREE.Material,
  castShadow = false,
  receiveShadow = true,
  worldScaleUvs = false
): THREE.Mesh {
  const geo = new THREE.BoxGeometry(w, h, d);
  if (worldScaleUvs) {
    // Apply uniform meter-scale UVs per face so non-square tabletops never stretch textures
    const uv = geo.attributes.uv;
    const norm = geo.attributes.normal;
    const pos = geo.attributes.position;
    for (let i = 0; i < pos.count; i++) {
      const nx = Math.abs(norm.getX(i));
      const ny = Math.abs(norm.getY(i));
      const px = pos.getX(i);
      const py = pos.getY(i);
      const pz = pos.getZ(i);
      if (ny > 0.5) {
        uv.setXY(i, (px + w / 2) * 0.55, (pz + d / 2) * 0.55);
      } else if (nx > 0.5) {
        uv.setXY(i, (pz + d / 2) * 0.55, (py + h / 2) * 0.55);
      } else {
        uv.setXY(i, (px + w / 2) * 0.55, (py + h / 2) * 0.55);
      }
    }
    uv.needsUpdate = true;
  }
  const mesh = new THREE.Mesh(geo, mat);
  mesh.position.set(x, y, z);
  mesh.castShadow = castShadow;
  mesh.receiveShadow = receiveShadow;
  parent.add(mesh);
  return mesh;
}

/**
 * Builds a true 3D curved infinity cyclorama studio sweep (flat floor curving
 * smoothly into a tall seamless back wall) with clean UVs.
 */
function createCycloramaSweepGeometry(
  width: number,
  frontZ: number,
  curveStartZ: number,
  radius: number,
  wallTopY: number,
  curveSegments = 20
): THREE.BufferGeometry {
  const profile: Array<[number, number]> = [];
  // Flat floor from frontZ -> curveStartZ (y = 0)
  profile.push([0, frontZ]);
  profile.push([0, curveStartZ]);

  // Smooth quarter-circle cove curving upward toward backZ = curveStartZ - radius
  for (let i = 1; i <= curveSegments; i++) {
    const theta = (i / curveSegments) * (Math.PI / 2);
    const z = curveStartZ - Math.sin(theta) * radius;
    const y = radius - Math.cos(theta) * radius;
    profile.push([y, z]);
  }

  // Vertical wall from y = radius -> wallTopY at z = curveStartZ - radius
  profile.push([wallTopY, curveStartZ - radius]);

  // Compute cumulative arc length for clean non-stretched V coordinates
  const arcLen: number[] = [0];
  for (let i = 1; i < profile.length; i++) {
    const dy = profile[i][0] - profile[i - 1][0];
    const dz = profile[i][1] - profile[i - 1][1];
    arcLen.push(arcLen[i - 1] + Math.hypot(dy, dz));
  }

  const positions: number[] = [];
  const uvs: number[] = [];
  const indices: number[] = [];
  const halfW = width / 2;

  for (let i = 0; i < profile.length; i++) {
    const [y, z] = profile[i];
    const v = arcLen[i] / width;
    positions.push(-halfW, y, z);
    uvs.push(0, v);
    positions.push(halfW, y, z);
    uvs.push(1, v);
  }

  for (let i = 0; i < profile.length - 1; i++) {
    const a = i * 2;
    const b = a + 1;
    const c = a + 2;
    const d = a + 3;
    // Winding faces upward (+Y) on the floor and forward (+Z) on the back wall
    indices.push(a, b, d);
    indices.push(a, d, c);
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geo.setIndex(indices);
  geo.computeVertexNormals();
  return geo;
}

function createStudioSoftboxFixture(
  width: number,
  depth: number,
  glowHex: string,
  intensity = 1.6
): THREE.Group {
  const g = new THREE.Group();
  const housingMat = makeStandardMat({ color: '#1b1f27', metalness: 0.65, roughness: 0.42 });
  const diffuserMat = makeStandardMat({
    color: glowHex,
    emissive: glowHex,
    emissiveIntensity: intensity,
    roughness: 0.2,
    metalness: 0,
  });

  addBox(g, width, 0.055, depth, 0, 0.028, 0, housingMat, false, false);
  addBox(g, width * 0.92, 0.008, depth * 0.92, 0, -0.002, 0, diffuserMat, false, false);
  return g;
}

/**
 * Builds a complete, camera-safe 3D physical studio or room space for the active preset.
 * The tabletop/floor contact surface sits cleanly at local `y = 0`.
 */
export function buildStudioRoom(
  presetId: StudioPresetId,
  preset: StudioPresetDef,
  surface: SurfaceTextureSet,
  rgbEnabled: boolean
): StudioRoomHandle {
  const root = new THREE.Group();
  root.name = `studio_room_${presetId}`;

  const wallGuards: WallGuard[] = [];
  const accentMaterials: Array<{ mat: THREE.MeshStandardMaterial; color: string; intensity: number }> = [];

  const registerAccent = (mat: THREE.MeshStandardMaterial, color: string, intensity: number) => {
    accentMaterials.push({ mat, color, intensity });
    if (!rgbEnabled) {
      mat.color.set('#262c36');
      mat.emissive.set('#000000');
      mat.emissiveIntensity = 0;
    }
  };

  // Shared primary surface material using the preset's PBR albedo/roughness/bump maps
  const primarySurfaceMat = makeStandardMat({
    color: preset.floorColorHex,
    map: surface.map,
    roughnessMap: surface.roughnessMap,
    bumpMap: surface.bumpMap,
    bumpScale: surface.bumpScale,
    roughness: preset.floorRoughness,
    metalness: preset.floorMetalness,
  });

  if (presetId === 'white-studio') {
    // 1. Curved 3D infinity cyclorama studio sweep (wide enough for ATX towers & multi-case compare)
    const sweepGeo = createCycloramaSweepGeometry(5.6, 2.2, -0.75, 0.85, 3.0, 24);
    const sweepMesh = new THREE.Mesh(sweepGeo, primarySurfaceMat);
    sweepMesh.receiveShadow = true;
    root.add(sweepMesh);

    // Lower studio subfloor beyond sweep
    const subFloorMat = makeStandardMat({ color: '#cfd6e0', roughness: 0.9, metalness: 0.02 });
    const subFloor = new THREE.Mesh(new THREE.PlaneGeometry(10, 10), subFloorMat);
    subFloor.rotation.x = -Math.PI / 2;
    subFloor.position.y = -0.004;
    subFloor.receiveShadow = true;
    root.add(subFloor);

    // Overhead suspended 3D studio softbox rig & truss (elevated clear of ATX towers & compare framing)
    const rigGroup = new THREE.Group();
    rigGroup.userData.hideInPathtrace = true;
    const trussMat = makeStandardMat({ color: '#262c36', metalness: 0.72, roughness: 0.36 });
    const poleMat = makeStandardMat({ color: '#333b48', metalness: 0.8, roughness: 0.3 });

    addBox(rigGroup, 3.6, 0.026, 0.026, 0, 2.15, -0.65, trussMat, false, false);
    addBox(rigGroup, 3.6, 0.026, 0.026, 0, 2.15, 0.45, trussMat, false, false);

    const overheadBox = createStudioSoftboxFixture(1.1, 0.65, '#ffffff', 1.45);
    overheadBox.position.set(-0.22, 2.06, 0.06);
    overheadBox.rotation.z = -0.18;
    rigGroup.add(overheadBox);

    const rimBox = createStudioSoftboxFixture(1.15, 0.3, '#fff7ea', 1.35);
    rimBox.position.set(0.18, 1.92, -0.88);
    rimBox.rotation.x = 0.52;
    rigGroup.add(rimBox);
    root.add(rigGroup);

    // Back-left & back-right slender C-stand lighting poles (outside wide compare camera frustum)
    const backProps = new THREE.Group();
    backProps.userData.hideInPathtrace = true;
    for (const [sx, sz] of [
      [-2.1, -1.35],
      [2.1, -1.35],
    ] as const) {
      const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.011, 0.014, 2.15, 12), poleMat);
      pole.position.set(sx, 1.075, sz);
      backProps.add(pole);
      const base = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.16, 0.018, 18), trussMat);
      base.position.set(sx, 0.009, sz);
      backProps.add(base);
    }
    root.add(backProps);
    wallGuards.push({ group: backProps, axis: 'z', threshold: -1.45, keepAbove: true });

    // Subtle right & left studio bounce flats (far enough not to crowd ATX or compare shots)
    const flatMat = makeStandardMat({ color: '#dde3ec', roughness: 0.88, metalness: 0.02 });
    const rightWall = new THREE.Group();
    const rightFlat = new THREE.Mesh(new THREE.PlaneGeometry(5.2, 3.0), flatMat);
    rightFlat.position.set(2.55, 1.5, 0.2);
    rightFlat.rotation.y = -Math.PI / 2;
    rightWall.add(rightFlat);
    root.add(rightWall);
    wallGuards.push({ group: rightWall, axis: 'x', threshold: 2.35, keepAbove: false });

    const leftWall = new THREE.Group();
    const leftFlat = new THREE.Mesh(new THREE.PlaneGeometry(5.2, 3.0), flatMat);
    leftFlat.position.set(-2.55, 1.5, 0.2);
    leftFlat.rotation.y = Math.PI / 2;
    leftWall.add(leftFlat);
    root.add(leftWall);
    wallGuards.push({ group: leftWall, axis: 'x', threshold: -2.35, keepAbove: true });
  } else if (presetId === 'black-studio') {
    // 1. Honed Black-Slate Studio Pedestal Tabletop (y = 0 top face, uniform world-scale UVs)
    const tableW = 1.56;
    const tableD = 0.94;
    const tableH = 0.052;
    addBox(root, tableW, tableH, tableD, 0, -tableH / 2, -0.04, primarySurfaceMat, false, true, true);

    const plinthMat = makeStandardMat({ color: '#11151d', metalness: 0.55, roughness: 0.45 });
    const trimMat = makeStandardMat({ color: '#2b3342', metalness: 0.8, roughness: 0.3 });
    // Shadow-gap anodized reveal + dark pedestal column
    addBox(root, tableW - 0.06, 0.012, tableD - 0.06, 0, -tableH - 0.006, -0.04, trimMat);
    addBox(root, tableW - 0.14, 0.72, tableD - 0.16, 0, -tableH - 0.37, -0.04, plinthMat);

    // Studio floor below plinth
    const roomFloorMat = makeStandardMat({ color: '#0c0f15', roughness: 0.65, metalness: 0.15 });
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(7, 7), roomFloorMat);
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = -0.74;
    root.add(floor);

    // Back architectural fluted wall (z = -1.06)
    const backWall = new THREE.Group();
    const wallMat = makeStandardMat({ color: '#12161f', roughness: 0.76, metalness: 0.14 });
    const ribMat = makeStandardMat({ color: '#1b212e', roughness: 0.48, metalness: 0.42 });
    addBox(backWall, 4.2, 2.7, 0.04, 0, 0.6, -1.08, wallMat, false, true);

    // 26 architectural fluted vertical ribs catching studio rim light
    for (let i = -13; i <= 13; i++) {
      addBox(backWall, 0.036, 2.4, 0.038, i * 0.095, 0.52, -1.045, ribMat, false, true);
    }

    // Subtle vertical studio architectural light slits flanking the fluted center bay
    const slitMat = makeStandardMat({
      color: '#dce8ff',
      emissive: '#cfe0ff',
      emissiveIntensity: 1.4,
      roughness: 0.2,
    });
    addBox(backWall, 0.014, 1.85, 0.01, -1.32, 0.48, -1.055, slitMat, false, false);
    addBox(backWall, 0.014, 1.85, 0.01, 1.32, 0.48, -1.055, slitMat, false, false);
    root.add(backWall);
    wallGuards.push({ group: backWall, axis: 'z', threshold: -0.92, keepAbove: true });

    // Overhead dark studio strip light (hidden during PT so physical overhead area light is unobstructed)
    const overheadStrip = createStudioSoftboxFixture(1.25, 0.26, '#f2f7ff', 1.35);
    overheadStrip.userData.hideInPathtrace = true;
    overheadStrip.position.set(0, 1.24, -0.1);
    root.add(overheadStrip);

    // Side & front enclosure walls
    const sideMat = makeStandardMat({ color: '#0f131b', roughness: 0.8, metalness: 0.1 });
    const rightWall = new THREE.Group();
    addBox(rightWall, 0.04, 2.7, 3.6, 1.65, 0.6, 0.4, sideMat, false, false);
    root.add(rightWall);
    wallGuards.push({ group: rightWall, axis: 'x', threshold: 1.48, keepAbove: false });

    const leftWall = new THREE.Group();
    addBox(leftWall, 0.04, 2.7, 3.6, -1.65, 0.6, 0.4, sideMat, false, false);
    root.add(leftWall);
    wallGuards.push({ group: leftWall, axis: 'x', threshold: -1.48, keepAbove: true });

    const frontWall = new THREE.Group();
    addBox(frontWall, 4.2, 2.7, 0.04, 0, 0.6, 1.95, sideMat, false, false);
    root.add(frontWall);
    wallGuards.push({ group: frontWall, axis: 'z', threshold: 1.78, keepAbove: false });
  } else if (presetId === 'warm-desk') {
    // 1. Solid Oiled Walnut Wood Desk (y = 0 top face, uniform world-scale UVs)
    const deskW = 1.72;
    const deskD = 0.92;
    const deskH = 0.038;
    addBox(root, deskW, deskH, deskD, 0, -deskH / 2, -0.05, primarySurfaceMat, false, true, true);

    // Matte-black steel desk frame & legs
    const legMat = makeStandardMat({ color: '#22262d', metalness: 0.65, roughness: 0.42 });
    addBox(root, deskW - 0.12, 0.03, 0.04, 0, -deskH - 0.015, -0.35, legMat);
    addBox(root, deskW - 0.12, 0.03, 0.04, 0, -deskH - 0.015, 0.25, legMat);
    for (const lx of [-0.74, 0.74]) {
      addBox(root, 0.045, 0.7, 0.045, lx, -deskH - 0.35, -0.05, legMat);
      addBox(root, 0.05, 0.025, 0.64, lx, -deskH - 0.69, -0.05, legMat);
    }

    // Warm room hardwood floor below desk
    const roomFloorMat = makeStandardMat({ color: '#9c8b7a', roughness: 0.76, metalness: 0.02 });
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(7, 7), roomFloorMat);
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = -0.74;
    root.add(floor);

    // Minimalist desk props placed safely outside LP-P8 & explode radius
    const ceramicMat = makeStandardMat({ color: '#dfd9cf', roughness: 0.62, metalness: 0.04 });
    const darkMatteMat = makeStandardMat({ color: '#252930', roughness: 0.48, metalness: 0.35 });
    const brassMat = makeStandardMat({ color: '#c89e64', roughness: 0.3, metalness: 0.85 });
    const foliageMat = makeStandardMat({ color: '#4c6b53', roughness: 0.68, metalness: 0.04 });

    // Right-rear: Ceramic planter + small minimalist audio DAC/amp box
    const planter = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.046, 0.095, 22), ceramicMat);
    planter.position.set(0.62, 0.0475, -0.34);
    planter.castShadow = true;
    planter.receiveShadow = true;
    root.add(planter);
    for (let i = 0; i < 6; i++) {
      const a = (i / 6) * Math.PI * 2;
      const leaf = new THREE.Mesh(new THREE.SphereGeometry(0.026, 12, 10), foliageMat);
      leaf.scale.set(0.7, 1.55, 0.45);
      leaf.position.set(0.62 + Math.cos(a) * 0.026, 0.115, -0.34 + Math.sin(a) * 0.026);
      leaf.rotation.z = -Math.cos(a) * 0.35;
      leaf.rotation.x = Math.sin(a) * 0.35;
      root.add(leaf);
    }

    // Minimalist aluminum DAC + volume knob on right-mid
    addBox(root, 0.13, 0.032, 0.11, 0.56, 0.016, -0.14, darkMatteMat, true, true);
    const knob = new THREE.Mesh(new THREE.CylinderGeometry(0.012, 0.012, 0.014, 18), brassMat);
    knob.rotation.x = Math.PI / 2;
    knob.position.set(0.59, 0.016, -0.08);
    root.add(knob);

    // Left-rear: Warm minimalist architectural globe desk lamp
    const lampBase = new THREE.Mesh(new THREE.CylinderGeometry(0.052, 0.058, 0.024, 20), brassMat);
    lampBase.position.set(-0.62, 0.012, -0.34);
    lampBase.castShadow = true;
    root.add(lampBase);
    const lampStem = new THREE.Mesh(new THREE.CylinderGeometry(0.008, 0.008, 0.14, 12), brassMat);
    lampStem.position.set(-0.62, 0.08, -0.34);
    root.add(lampStem);
    const lampOrbMat = makeStandardMat({
      color: '#fff4df',
      emissive: '#ffdfb0',
      emissiveIntensity: 1.5,
      roughness: 0.28,
    });
    const lampOrb = new THREE.Mesh(new THREE.SphereGeometry(0.068, 22, 18), lampOrbMat);
    lampOrb.position.set(-0.62, 0.185, -0.34);
    root.add(lampOrb);

    // Back wall: Warm plaster + Scandinavian walnut acoustic slat panel (z = -1.04)
    const backWall = new THREE.Group();
    const plasterMat = makeStandardMat({ color: '#dfd8ce', roughness: 0.9, metalness: 0.01 });
    const feltMat = makeStandardMat({ color: '#272422', roughness: 0.95, metalness: 0.02 });
    const slatMat = makeStandardMat({ color: '#8a6244', roughness: 0.62, metalness: 0.05 });

    addBox(backWall, 4.4, 2.7, 0.04, 0, 0.6, -1.06, plasterMat, false, true);
    // Acoustic slat feature panel on right-center of back wall
    addBox(backWall, 1.65, 2.3, 0.012, 0.55, 0.48, -1.034, feltMat, false, true);
    for (let i = 0; i < 24; i++) {
      const sx = -0.22 + i * 0.066;
      addBox(backWall, 0.036, 2.3, 0.024, sx, 0.48, -1.022, slatMat, false, true);
    }
    // Floating walnut shelf on left side of back wall
    addBox(backWall, 0.88, 0.028, 0.16, -0.82, 0.52, -0.96, slatMat, false, true);
    root.add(backWall);
    wallGuards.push({ group: backWall, axis: 'z', threshold: -0.84, keepAbove: true });

    // Left wall: Bright daylight window frame (x = -1.48)
    const leftWall = new THREE.Group();
    addBox(leftWall, 0.04, 2.7, 3.6, -1.5, 0.6, 0.35, plasterMat, false, false);
    const windowGlowMat = makeStandardMat({
      color: '#fff8ec',
      emissive: '#fff3df',
      emissiveIntensity: 1.25,
      roughness: 0.2,
    });
    addBox(leftWall, 0.02, 1.35, 1.25, -1.47, 0.78, 0.15, windowGlowMat, false, false);
    // Window mullion bars
    addBox(leftWall, 0.036, 1.38, 0.035, -1.46, 0.78, 0.15, darkMatteMat, false, false);
    addBox(leftWall, 0.036, 0.035, 1.28, -1.46, 0.78, 0.15, darkMatteMat, false, false);
    root.add(leftWall);
    wallGuards.push({ group: leftWall, axis: 'x', threshold: -1.34, keepAbove: true });

    const rightWall = new THREE.Group();
    addBox(rightWall, 0.04, 2.7, 3.6, 1.65, 0.6, 0.35, plasterMat, false, false);
    root.add(rightWall);
    wallGuards.push({ group: rightWall, axis: 'x', threshold: 1.48, keepAbove: false });

    const frontWall = new THREE.Group();
    addBox(frontWall, 4.4, 2.7, 0.04, 0, 0.6, 1.95, plasterMat, false, false);
    root.add(frontWall);
    wallGuards.push({ group: frontWall, axis: 'z', threshold: 1.78, keepAbove: false });
  } else if (presetId === 'dark-gaming') {
    // 1. Dark Gaming Desk + 3D Stitched Cordura Deskmat (top of deskmat sits at y = 0)
    const matH = 0.004;
    addBox(root, 1.16, matH, 0.58, 0, -matH / 2, 0.02, primarySurfaceMat, false, true, true);

    const deskTopMat = makeStandardMat({ color: '#141822', roughness: 0.52, metalness: 0.2 });
    const legMat = makeStandardMat({ color: '#0d1018', roughness: 0.45, metalness: 0.65 });
    addBox(root, 1.72, 0.036, 0.92, 0, -matH - 0.018, -0.05, deskTopMat, false, true);
    for (const lx of [-0.74, 0.74]) {
      addBox(root, 0.05, 0.72, 0.05, lx, -0.39, -0.05, legMat);
    }

    // Subtle indirect ambient cyan & amber LED strip along rear edge of desk
    const cyanLedMat = makeStandardMat({
      color: '#38bdf8',
      emissive: '#38bdf8',
      emissiveIntensity: 2.0,
      roughness: 0.2,
    });
    const amberLedMat = makeStandardMat({
      color: '#fb923c',
      emissive: '#fb923c',
      emissiveIntensity: 2.0,
      roughness: 0.2,
    });
    registerAccent(cyanLedMat, '#38bdf8', 2.0);
    registerAccent(amberLedMat, '#fb923c', 2.0);

    addBox(root, 0.82, 0.008, 0.012, -0.42, -0.012, -0.515, cyanLedMat, false, false);
    addBox(root, 0.82, 0.008, 0.012, 0.42, -0.012, -0.515, amberLedMat, false, false);

    // Dark room floor
    const roomFloorMat = makeStandardMat({ color: '#090b12', roughness: 0.72, metalness: 0.1 });
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(7, 7), roomFloorMat);
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = -0.74;
    root.add(floor);

    // Back wall with 3D geometric acoustic panels + floating shelf (z = -1.04)
    const backWall = new THREE.Group();
    const wallMat = makeStandardMat({ color: '#0d101a', roughness: 0.82, metalness: 0.12 });
    const panelMat = makeStandardMat({ color: '#171d2c', roughness: 0.78, metalness: 0.16 });
    addBox(backWall, 4.4, 2.7, 0.04, 0, 0.6, -1.06, wallMat, false, true);

    // Sculpted acoustic panel grid
    for (let row = 0; row < 3; row++) {
      for (let col = -4; col <= 4; col++) {
        const depth = (row + col) % 2 === 0 ? 0.032 : 0.018;
        addBox(
          backWall,
          0.26,
          0.26,
          depth,
          col * 0.295,
          0.16 + row * 0.295,
          -1.035 + depth / 2,
          panelMat,
          false,
          true
        );
      }
    }

    // Vertical wall accent light bars
    addBox(backWall, 0.016, 1.35, 0.016, -1.42, 0.45, -1.03, cyanLedMat, false, false);
    addBox(backWall, 0.016, 1.35, 0.016, 1.42, 0.45, -1.03, amberLedMat, false, false);
    root.add(backWall);
    wallGuards.push({ group: backWall, axis: 'z', threshold: -0.9, keepAbove: true });

    const sideMat = makeStandardMat({ color: '#0b0e17', roughness: 0.82, metalness: 0.1 });
    const rightWall = new THREE.Group();
    addBox(rightWall, 0.04, 2.7, 3.6, 1.65, 0.6, 0.35, sideMat, false, false);
    root.add(rightWall);
    wallGuards.push({ group: rightWall, axis: 'x', threshold: 1.48, keepAbove: false });

    const leftWall = new THREE.Group();
    addBox(leftWall, 0.04, 2.7, 3.6, -1.65, 0.6, 0.35, sideMat, false, false);
    root.add(leftWall);
    wallGuards.push({ group: leftWall, axis: 'x', threshold: -1.48, keepAbove: true });

    const frontWall = new THREE.Group();
    addBox(frontWall, 4.4, 2.7, 0.04, 0, 0.6, 1.95, sideMat, false, false);
    root.add(frontWall);
    wallGuards.push({ group: frontWall, axis: 'z', threshold: 1.78, keepAbove: false });
  } else {
    // 'product-rim' — Architectural Concrete Commercial Gallery
    const plinthW = 1.44;
    const plinthD = 0.88;
    const plinthH = 0.075;
    addBox(root, plinthW, plinthH, plinthD, 0, -plinthH / 2, -0.02, primarySurfaceMat, false, true, true);

    const revealMat = makeStandardMat({ color: '#131720', metalness: 0.72, roughness: 0.35 });
    const baseMat = makeStandardMat({ color: '#202632', roughness: 0.72, metalness: 0.12 });
    addBox(root, plinthW - 0.05, 0.015, plinthD - 0.05, 0, -plinthH - 0.0075, -0.02, revealMat);
    addBox(root, plinthW - 0.12, 0.68, plinthD - 0.12, 0, -plinthH - 0.355, -0.02, baseMat);

    // Gallery floor
    const floor = new THREE.Mesh(
      new THREE.PlaneGeometry(8, 8),
      makeStandardMat({ color: '#181e28', roughness: 0.62, metalness: 0.12 })
    );
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = -0.74;
    root.add(floor);

    // Back brutalist concrete architectural colonnade (z = -1.08)
    const backWall = new THREE.Group();
    const concreteWallMat = makeStandardMat({ color: '#1d2431', roughness: 0.82, metalness: 0.08 });
    const pillarMat = makeStandardMat({ color: '#262f3f', roughness: 0.74, metalness: 0.12 });
    addBox(backWall, 4.6, 2.8, 0.05, 0, 0.65, -1.16, concreteWallMat, false, true);

    for (const px of [-1.25, -0.58, 0.58, 1.25]) {
      addBox(backWall, 0.24, 2.6, 0.18, px, 0.56, -1.06, pillarMat, false, true);
    }
    // Overhead architectural concrete header beam
    addBox(backWall, 4.4, 0.24, 0.22, 0, 1.48, -1.04, pillarMat, false, true);

    // Indirect gallery cove light behind outer pillars
    const coveMat = makeStandardMat({
      color: '#f5efe6',
      emissive: '#f0e7d8',
      emissiveIntensity: 1.5,
      roughness: 0.2,
    });
    addBox(backWall, 0.018, 2.1, 0.01, -0.45, 0.45, -1.13, coveMat, false, false);
    addBox(backWall, 0.018, 2.1, 0.01, 0.45, 0.45, -1.13, coveMat, false, false);
    root.add(backWall);
    wallGuards.push({ group: backWall, axis: 'z', threshold: -0.9, keepAbove: true });

    // Overhead commercial strip softbox (hidden during PT so physical area lights are unobstructed)
    const overheadStrip = createStudioSoftboxFixture(1.4, 0.24, '#ffffff', 1.5);
    overheadStrip.userData.hideInPathtrace = true;
    overheadStrip.position.set(0, 1.28, -0.15);
    root.add(overheadStrip);

    const sideWallMat = makeStandardMat({ color: '#181e2a', roughness: 0.82, metalness: 0.08 });
    const rightWall = new THREE.Group();
    addBox(rightWall, 0.05, 2.8, 3.8, 1.72, 0.65, 0.35, sideWallMat, false, false);
    root.add(rightWall);
    wallGuards.push({ group: rightWall, axis: 'x', threshold: 1.52, keepAbove: false });

    const leftWall = new THREE.Group();
    addBox(leftWall, 0.05, 2.8, 3.8, -1.72, 0.65, 0.35, sideWallMat, false, false);
    root.add(leftWall);
    wallGuards.push({ group: leftWall, axis: 'x', threshold: -1.52, keepAbove: true });

    const frontWall = new THREE.Group();
    addBox(frontWall, 4.6, 2.8, 0.05, 0, 0.65, 2.0, sideWallMat, false, false);
    root.add(frontWall);
    wallGuards.push({ group: frontWall, axis: 'z', threshold: 1.82, keepAbove: false });
  }

  return {
    root,
    updateForCamera: (camPos: THREE.Vector3) => {
      for (const wg of wallGuards) {
        const val = wg.axis === 'x' ? camPos.x : camPos.z;
        wg.group.visible = wg.keepAbove ? val > wg.threshold : val < wg.threshold;
      }
    },
    setAccentLightsEnabled: (enabled: boolean) => {
      for (const item of accentMaterials) {
        item.mat.color.set(enabled ? item.color : '#262c36');
        item.mat.emissive.set(enabled ? item.color : '#000000');
        item.mat.emissiveIntensity = enabled ? item.intensity : 0;
      }
    },
    dispose: () => {
      const geos = new Set<THREE.BufferGeometry>();
      const mats = new Set<THREE.Material>();
      root.traverse((obj) => {
        if (obj instanceof THREE.Mesh) {
          geos.add(obj.geometry);
          const ml = Array.isArray(obj.material) ? obj.material : [obj.material];
          for (const m of ml) mats.add(m);
        }
      });
      for (const g of geos) g.dispose();
      for (const m of mats) m.dispose();
    },
  };
}
