import * as THREE from 'three';
import type { StudioPresetDef } from '../domain/presets';
import type { SurfaceTextureSet } from './pbrTextures';
import type { StudioPresetId } from '../domain/types';
import { buildDarkGamingDesk } from './darkGamingDesk';

export const DESK_WIDTH_M = 1.84;
export const DESK_DEPTH_M = 0.92;
export const DESK_CENTER_Z_M = -0.05;
export const DESK_MONITOR_GLB_URL = '/models/Odyssey-OLED-G8-32.glb?v=2';
export const DESK_KEYBOARD_GLB_URL = '/models/Razer-Huntsman-V3-HE-TKL.glb';
export const DAYLIGHT_DESK_GLB_URL = '/models/Daylight-Oak-Desk.glb';
export const DAYLIGHT_MONITOR_GLB_URL = '/models/Daylight-Creator-Monitor.glb?v=2';
export const DAYLIGHT_LAPTOP_GLB_URL = '/models/Daylight-Laptop-Stand.glb?v=2';
export const DAYLIGHT_KEYBOARD_GLB_URL = '/models/Daylight-Compact-Keyboard.glb';
export const DAYLIGHT_MOUSE_GLB_URL = '/models/Daylight-Wireless-Mouse.glb';
export const DAYLIGHT_GAMEPAD_GLB_URL = '/models/Daylight-Gamepad-Dock.glb';
export const DESK_MONITOR_WIDTH_M = 0.719;
export const DESK_MONITOR_POS = { x: 0, z: -0.25 } as const;
export const DESK_KEYBOARD_POS = { x: 0, z: 0.16 } as const;
export const DESK_CASE_Z_M = -0.08;
export const DESK_MONITOR_CASE_GAP_M = 0.14;
export const DESK_DARK_MAT_THICKNESS_M = 0.003;

export interface DeskPropPlacement {
  url: string;
  name: string;
  position: [number, number, number];
  rotationY?: number;
  /** True for structural furniture (e.g. the desk itself) that stays visible in compare mode. */
  isStructure?: boolean;
}

export const DARK_GAMING_PROP_SPECS: readonly DeskPropPlacement[] = [
  { url: DESK_MONITOR_GLB_URL, name: 'desk_monitor', position: [DESK_MONITOR_POS.x, 0, DESK_MONITOR_POS.z] },
  { url: DESK_KEYBOARD_GLB_URL, name: 'desk_keyboard', position: [DESK_KEYBOARD_POS.x, 0, DESK_KEYBOARD_POS.z] },
];

export const DAYLIGHT_DESK_PROP_SPECS: readonly DeskPropPlacement[] = [
  { url: DAYLIGHT_DESK_GLB_URL, name: 'daylight_oak_desk', position: [0, 0, 0], isStructure: true },
  { url: DAYLIGHT_MONITOR_GLB_URL, name: 'daylight_monitor', position: [-0.02, 0, -0.24] },
  { url: DAYLIGHT_LAPTOP_GLB_URL, name: 'daylight_laptop_stand', position: [-0.62, 0, -0.15], rotationY: 0.22 },
  { url: DAYLIGHT_GAMEPAD_GLB_URL, name: 'daylight_gamepad_dock', position: [-0.28, 0, -0.07], rotationY: 0.2 },
  { url: DAYLIGHT_KEYBOARD_GLB_URL, name: 'daylight_keyboard', position: [-0.14, 0, 0.17], rotationY: 0.05 },
  { url: DAYLIGHT_MOUSE_GLB_URL, name: 'daylight_mouse', position: [0.16, 0, 0.18], rotationY: -0.08 },
];

export function isDeskStudioPreset(presetId: StudioPresetId): boolean {
  return presetId === 'dark-gaming' || presetId === 'daylight-desk';
}

/**
 * Computes the PC case's desk-local (x, z) placement so the monitor & keyboard stay
 * centered on the desk (x = 0) while the PC chassis sits cleanly to their right (+X).
 */
export function computeDeskCaseOffset(
  caseWidthM: number,
  caseDepthM: number,
): { x: number; z: number } {
  const halfW = Math.max(0.05, caseWidthM / 2);
  const desiredX = DESK_MONITOR_WIDTH_M / 2 + DESK_MONITOR_CASE_GAP_M + halfW;
  const maxSafeX = DESK_WIDTH_M / 2 - 0.08 - halfW;
  const minClearX = DESK_MONITOR_WIDTH_M / 2 + 0.08 + halfW;
  const x = Math.min(desiredX, Math.max(minClearX, maxSafeX));

  const halfD = Math.max(0.08, caseDepthM / 2);
  const deskMinZ = DESK_CENTER_Z_M - DESK_DEPTH_M / 2;
  const deskMaxZ = DESK_CENTER_Z_M + DESK_DEPTH_M / 2;
  const z = THREE.MathUtils.clamp(DESK_CASE_Z_M, deskMinZ + halfD + 0.06, deskMaxZ - halfD - 0.06);
  return { x, z };
}

export interface StudioRoomHandle {
  root: THREE.Group;
  /** Mount point for GLB room structure (e.g. Daylight Oak Desk) that stays visible in compare mode. */
  structureMount: THREE.Group | null;
  /** Lightweight fallback hidden automatically once the structure GLB attaches. */
  structureFallback: THREE.Object3D | null;
  /** Mount point for desk-centered peripherals (monitor, keyboard, laptop, mouse, gamepad). */
  peripheralsMount: THREE.Group | null;
  /** Modular GLB placements owned by this room preset. */
  deskPropSpecs: readonly DeskPropPlacement[];
  /** Desk-local shadow bounding box covering mounted peripherals (null for non-desk presets). */
  peripheralShadowBounds: THREE.Box3 | null;
  /** Call whenever camera moves so outer walls never obstruct rear/telephoto orbits */
  updateForCamera: (cameraWorldPos: THREE.Vector3) => void;
  /** Toggle visibility of indirect RGB/accent LEDs inside the room (including desk peripherals) */
  setAccentLightsEnabled: (enabled: boolean) => void;
  /** Register an emissive material owned by a dynamically loaded peripheral (e.g. monitor/keyboard RGB). */
  registerExternalAccentMaterial: (mat: THREE.MeshStandardMaterial) => void;
  /** Show or hide desk peripherals (hidden in multi-case comparison mode so cases never collide). */
  setPeripheralsVisible: (visible: boolean) => void;
  /** Dispose only room-owned geometries and materials (never shared floor PBR textures or cached prop geometries) */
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
 * Builds a seamless 360° radial infinity cyclorama studio sweep (flat circular floor curving
 * smoothly upward in every direction into a tall seamless wall) with seam-free UVs and exact
 * inward/upward normals so orbiting to any angle shows a clean studio backdrop.
 */
function createRadialCycloramaGeometry(
  flatRadius: number,
  coveRadius: number,
  wallTopY: number,
  uvScale: number,
  curveSegments = 24,
  radialSegments = 72
): THREE.BufferGeometry {
  // Profile rings from inner floor to top of vertical wall: [r, y, nr, ny, arcLen]
  const rings: Array<[number, number, number, number, number]> = [
    [flatRadius * 0.5, 0, 0, 1, flatRadius * 0.5],
    [flatRadius, 0, 0, 1, flatRadius],
  ];

  // Smooth quarter-circle cove curving upward toward outer wall radius = flatRadius + coveRadius
  for (let i = 1; i <= curveSegments; i++) {
    const phi = (i / curveSegments) * (Math.PI / 2);
    const r = flatRadius + Math.sin(phi) * coveRadius;
    const y = coveRadius * (1 - Math.cos(phi));
    const nr = -Math.sin(phi);
    const ny = Math.cos(phi);
    const arcLen = flatRadius + phi * coveRadius;
    rings.push([r, y, nr, ny, arcLen]);
  }

  // Tall seamless vertical wall continuing upward from the cove
  const outerRadius = flatRadius + coveRadius;
  const wallArcLen = flatRadius + (Math.PI / 2) * coveRadius + (wallTopY - coveRadius);
  rings.push([outerRadius, wallTopY, -1, 0, wallArcLen]);

  const positions: number[] = [0, 0, 0];
  const normals: number[] = [0, 1, 0];
  const uvs: number[] = [0, 0];
  const indices: number[] = [];

  for (const [r, y, nr, ny, arcLen] of rings) {
    for (let j = 0; j < radialSegments; j++) {
      const theta = (j / radialSegments) * Math.PI * 2;
      const cosT = Math.cos(theta);
      const sinT = Math.sin(theta);
      positions.push(r * cosT, y, r * sinT);
      normals.push(nr * cosT, ny, nr * sinT);
      uvs.push((arcLen * cosT) / uvScale, (arcLen * sinT) / uvScale);
    }
  }

  // Center fan connecting vertex 0 to first ring (winding faces +Y)
  for (let j = 0; j < radialSegments; j++) {
    const jNext = (j + 1) % radialSegments;
    indices.push(0, 1 + jNext, 1 + j);
  }

  // Quad strips between consecutive rings (winding faces +Y on floor and inward on cove/wall)
  for (let k = 0; k < rings.length - 1; k++) {
    const ringStart = 1 + k * radialSegments;
    const nextRingStart = ringStart + radialSegments;
    for (let j = 0; j < radialSegments; j++) {
      const jNext = (j + 1) % radialSegments;
      const a = ringStart + j;
      const b = ringStart + jNext;
      const c = nextRingStart + j;
      const d = nextRingStart + jNext;
      indices.push(a, b, d);
      indices.push(a, d, c);
    }
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('normal', new THREE.Float32BufferAttribute(normals, 3));
  geo.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geo.setIndex(indices);
  return geo;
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
  const accentMaterials: Array<{
    mat: THREE.MeshStandardMaterial;
    color: THREE.Color;
    emissive: THREE.Color;
    intensity: number;
    offColor: string;
  }> = [];
  let accentLightsOn = rgbEnabled;
  let structureMount: THREE.Group | null = null;
  let structureFallback: THREE.Object3D | null = null;
  let peripheralsMount: THREE.Group | null = null;
  let peripheralShadowBounds: THREE.Box3 | null = null;
  let deskPropSpecs: readonly DeskPropPlacement[] = [];
  const ownedTextures: THREE.Texture[] = [];

  const registerAccent = (mat: THREE.MeshStandardMaterial, color: string, intensity: number) => {
    accentMaterials.push({
      mat,
      color: new THREE.Color(color),
      emissive: new THREE.Color(color),
      intensity,
      offColor: '#262c36',
    });
    if (!accentLightsOn) {
      mat.color.set('#262c36');
      mat.emissive.set('#000000');
      mat.emissiveIntensity = 0;
    }
  };

  const registerExternalAccentMaterial = (mat: THREE.MeshStandardMaterial) => {
    const color = mat.color.clone();
    const emissive = mat.emissive.clone();
    const intensity = mat.emissiveIntensity;
    accentMaterials.push({
      mat,
      color,
      emissive,
      intensity,
      offColor: '#1b1f26',
    });
    if (!accentLightsOn) {
      mat.emissive.set('#000000');
      mat.emissiveIntensity = 0;
    }
  };

  const createDeskPeripheralsMount = (
    surfaceY: number,
    specs: readonly DeskPropPlacement[],
    shadowMinX = -DESK_MONITOR_WIDTH_M / 2,
    shadowMaxX = DESK_MONITOR_WIDTH_M / 2,
    shadowMaxY = 0.56,
  ) => {
    const mount = new THREE.Group();
    mount.name = 'desk_peripherals_mount';
    mount.position.set(0, surfaceY, 0);
    root.add(mount);
    peripheralsMount = mount;
    deskPropSpecs = specs;
    peripheralShadowBounds = new THREE.Box3(
      new THREE.Vector3(shadowMinX, surfaceY, DESK_MONITOR_POS.z - 0.14),
      new THREE.Vector3(shadowMaxX, surfaceY + shadowMaxY, DESK_KEYBOARD_POS.z + 0.1),
    );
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
    // Seamless 360° infinity cyclorama bowl — clean studio background from every orbit angle
    const sweepGeo = createRadialCycloramaGeometry(4.2, 3.0, 5.4, 5.6, 24, 72);
    const sweepMesh = new THREE.Mesh(sweepGeo, primarySurfaceMat);
    sweepMesh.name = 'white_cyclorama_sweep';
    sweepMesh.receiveShadow = true;
    root.add(sweepMesh);
  } else if (presetId === 'daylight-desk') {
    // 'daylight-desk' — Natural Left-Window Korean Home Office + Modular Oak Desk Workstation
    const floorY = -0.74;

    // Structure mount for Daylight-Oak-Desk.glb + instant fallback oak tabletop while GLB streams
    structureMount = new THREE.Group();
    structureMount.name = 'daylight_desk_structure_mount';
    root.add(structureMount);

    const fallbackGroup = new THREE.Group();
    fallbackGroup.name = 'daylight_desk_fallback';
    const fallbackOakMat = makeStandardMat({ color: '#9c7f5f', roughness: 0.62, metalness: 0.03 });
    const fallbackSteelMat = makeStandardMat({ color: '#1b1f26', roughness: 0.52, metalness: 0.58 });
    addBox(fallbackGroup, DESK_WIDTH_M, 0.032, DESK_DEPTH_M, 0, -0.016, DESK_CENTER_Z_M, fallbackOakMat, true, true);
    for (const lx of [-0.8, 0.8]) {
      addBox(fallbackGroup, 0.045, 0.708, 0.045, lx, -0.032 - 0.354, DESK_CENTER_Z_M, fallbackSteelMat);
    }
    root.add(fallbackGroup);
    structureFallback = fallbackGroup;

    createDeskPeripheralsMount(0, DAYLIGHT_DESK_PROP_SPECS, -0.82, 0.36, 0.54);

    // Subtle light natural oak apartment floor below desk
    const roomFloorMat = makeStandardMat({ color: '#b59d82', roughness: 0.74, metalness: 0.02 });
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(8, 8), roomFloorMat);
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = floorY;
    floor.receiveShadow = true;
    root.add(floor);

    // Back wall right behind the desk (z = -0.64) with fine woven-linen matte wallpaper
    const backWall = new THREE.Group();
    const baseboardMat = makeStandardMat({ color: '#dcded9', roughness: 0.65, metalness: 0.02 });
    addBox(backWall, 5.4, 2.8, 0.04, 0, 0.66, -0.66, primarySurfaceMat, false, true, true);
    addBox(backWall, 5.4, 0.08, 0.016, 0, floorY + 0.04, -0.635, baseboardMat, false, true);
    root.add(backWall);
    wallGuards.push({ group: backWall, axis: 'z', threshold: -0.52, keepAbove: true });

    // Left daylight window wall (x = -1.24) with dark charcoal surround & diffused overcast daylight pane
    const leftWall = new THREE.Group();
    const darkTrimMat = makeStandardMat({ color: '#272b32', roughness: 0.48, metalness: 0.25 });
    const sashMat = makeStandardMat({ color: '#eaedea', roughness: 0.45, metalness: 0.05 });
    const windowLightMat = makeStandardMat({
      color: '#ffffff',
      emissive: '#f5f8ff',
      emissiveIntensity: 1.65,
      roughness: 0.18,
      metalness: 0,
    });
    // Wallpaper surround segments around the recessed window opening (z ∈ [-0.52, +0.92], y ∈ [-0.08, +1.52])
    addBox(leftWall, 0.06, 2.8, 1.5, -1.27, 0.66, -1.27, primarySurfaceMat, false, true, true);
    addBox(leftWall, 0.06, 2.8, 1.5, -1.27, 0.66, 1.67, primarySurfaceMat, false, true, true);
    addBox(leftWall, 0.06, 0.66, 1.44, -1.27, floorY + 0.33, 0.2, primarySurfaceMat, false, true, true);
    addBox(leftWall, 0.06, 0.56, 1.44, -1.27, 1.8, 0.2, primarySurfaceMat, false, true, true);

    // Dark charcoal outer window casing trim (signature vertical dark frame edge on left of desk)
    addBox(leftWall, 0.09, 1.64, 0.055, -1.245, 0.72, -0.52, darkTrimMat, false, true);
    addBox(leftWall, 0.09, 1.64, 0.055, -1.245, 0.72, 0.92, darkTrimMat, false, true);
    addBox(leftWall, 0.11, 0.04, 1.52, -1.235, -0.09, 0.2, darkTrimMat, false, true);
    addBox(leftWall, 0.09, 0.055, 1.5, -1.245, 1.53, 0.2, darkTrimMat, false, true);

    // Recessed white PVC inner sash + vertical mullion + bright diffused daylight glass pane
    addBox(leftWall, 0.04, 1.56, 0.045, -1.3, 0.72, -0.47, sashMat, false, false);
    addBox(leftWall, 0.04, 1.56, 0.045, -1.3, 0.72, 0.87, sashMat, false, false);
    addBox(leftWall, 0.04, 1.56, 0.036, -1.3, 0.72, 0.18, sashMat, false, false);
    addBox(leftWall, 0.04, 0.045, 1.38, -1.3, -0.05, 0.2, sashMat, false, false);
    addBox(leftWall, 0.04, 0.045, 1.38, -1.3, 1.49, 0.2, sashMat, false, false);
    addBox(leftWall, 0.02, 1.54, 1.38, -1.33, 0.72, 0.2, windowLightMat, false, false);

    root.add(leftWall);
    wallGuards.push({ group: leftWall, axis: 'x', threshold: -1.08, keepAbove: true });

    // Local diffused window daylight spill creating natural left-to-right falloff across the wallpaper & desk
    const windowSpillLight = new THREE.PointLight('#f5f8ff', 1.45, 3.6, 1.55);
    windowSpillLight.position.set(-1.14, 0.68, 0.08);
    windowSpillLight.userData.hideInPathtrace = true;
    root.add(windowSpillLight);

    // Right & front matching linen-wallpaper bounce walls (hidden whenever camera approaches them)
    const rightWall = new THREE.Group();
    addBox(rightWall, 0.04, 2.8, 4.0, 1.92, 0.66, 0.55, primarySurfaceMat, false, true, true);
    root.add(rightWall);
    wallGuards.push({ group: rightWall, axis: 'x', threshold: 1.72, keepAbove: false });

    const bounceWallMat = makeStandardMat({ color: '#d4d7d4', roughness: 0.92, metalness: 0.01 });
    const frontWall = new THREE.Group();
    addBox(frontWall, 5.4, 2.8, 0.04, 0, 0.66, 2.15, bounceWallMat, false, false);
    root.add(frontWall);
    wallGuards.push({ group: frontWall, axis: 'z', threshold: 1.92, keepAbove: false });
  } else {
    // 'dark-gaming' — Flagship Gaming Workstation Desk + Rounded Stitched Cordura Deskmat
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

    const floorY = -0.74;
    const desk = buildDarkGamingDesk({
      deskWidth: DESK_WIDTH_M,
      deskDepth: DESK_DEPTH_M,
      deskCenterZ: DESK_CENTER_Z_M,
      matThickness: DESK_DARK_MAT_THICKNESS_M,
      floorY,
      deskmatSurfaceMat: primarySurfaceMat,
      cyanLedMat,
      amberLedMat,
      registerAccent,
    });
    root.add(desk.group);
    ownedTextures.push(...desk.ownedTextures);
    createDeskPeripheralsMount(DESK_DARK_MAT_THICKNESS_M, DARK_GAMING_PROP_SPECS);

    // Dark room floor
    const roomFloorMat = makeStandardMat({ color: '#090b12', roughness: 0.72, metalness: 0.1 });
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(8, 8), roomFloorMat);
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = floorY;
    floor.receiveShadow = true;
    root.add(floor);

    // Back wall with 3D geometric acoustic panels (z = -1.04)
    const backWall = new THREE.Group();
    const wallMat = makeStandardMat({ color: '#0d101a', roughness: 0.82, metalness: 0.12 });
    const panelMat = makeStandardMat({ color: '#171d2c', roughness: 0.78, metalness: 0.16 });
    const sconceHousingMat = makeStandardMat({ color: '#1d2433', roughness: 0.36, metalness: 0.78 });
    addBox(backWall, 5.2, 2.7, 0.04, 0, 0.6, -1.06, wallMat, false, true);

    // Sculpted acoustic panel grid
    for (let row = 0; row < 3; row++) {
      for (let col = -5; col <= 5; col++) {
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

    // Recessed architectural aluminum wall accent light sconces
    addBox(backWall, 0.028, 1.39, 0.02, -1.65, 0.45, -1.036, sconceHousingMat, false, true);
    addBox(backWall, 0.014, 1.35, 0.014, -1.65, 0.45, -1.024, cyanLedMat, false, false);
    addBox(backWall, 0.028, 1.39, 0.02, 1.65, 0.45, -1.036, sconceHousingMat, false, true);
    addBox(backWall, 0.014, 1.35, 0.014, 1.65, 0.45, -1.024, amberLedMat, false, false);
    root.add(backWall);
    wallGuards.push({ group: backWall, axis: 'z', threshold: -0.9, keepAbove: true });

    const sideMat = makeStandardMat({ color: '#0b0e17', roughness: 0.82, metalness: 0.1 });
    const rightWall = new THREE.Group();
    addBox(rightWall, 0.04, 2.7, 4.0, 1.88, 0.6, 0.35, sideMat, false, false);
    root.add(rightWall);
    wallGuards.push({ group: rightWall, axis: 'x', threshold: 1.68, keepAbove: false });

    const leftWall = new THREE.Group();
    addBox(leftWall, 0.04, 2.7, 4.0, -1.88, 0.6, 0.35, sideMat, false, false);
    root.add(leftWall);
    wallGuards.push({ group: leftWall, axis: 'x', threshold: -1.68, keepAbove: true });

    const frontWall = new THREE.Group();
    addBox(frontWall, 5.2, 2.7, 0.04, 0, 0.6, 2.1, sideMat, false, false);
    root.add(frontWall);
    wallGuards.push({ group: frontWall, axis: 'z', threshold: 1.9, keepAbove: false });
  }

  const localCam = new THREE.Vector3();

  return {
    root,
    structureMount,
    structureFallback,
    peripheralsMount,
    deskPropSpecs,
    peripheralShadowBounds,
    updateForCamera: (camPos: THREE.Vector3) => {
      localCam.copy(camPos);
      if (root.parent) {
        localCam.sub(root.parent.position);
      }
      for (const wg of wallGuards) {
        const val = wg.axis === 'x' ? localCam.x : localCam.z;
        wg.group.visible = wg.keepAbove ? val > wg.threshold : val < wg.threshold;
      }
    },
    setAccentLightsEnabled: (enabled: boolean) => {
      accentLightsOn = enabled;
      for (const item of accentMaterials) {
        if (item.offColor === '#262c36') {
          item.mat.color.copy(enabled ? item.color : new THREE.Color(item.offColor));
        } else {
          item.mat.color.copy(item.color);
        }
        item.mat.emissive.copy(enabled ? item.emissive : new THREE.Color('#000000'));
        item.mat.emissiveIntensity = enabled ? item.intensity : 0;
      }
    },
    registerExternalAccentMaterial,
    setPeripheralsVisible: (visible: boolean) => {
      if (peripheralsMount) peripheralsMount.visible = visible;
    },
    dispose: () => {
      const geos = new Set<THREE.BufferGeometry>();
      const mats = new Set<THREE.Material>();
      root.traverse((obj) => {
        if (obj instanceof THREE.Mesh) {
          if (!obj.userData?._sharedPropGeometry) {
            geos.add(obj.geometry);
          }
          const ml = Array.isArray(obj.material) ? obj.material : [obj.material];
          for (const m of ml) mats.add(m);
        }
      });
      for (const g of geos) g.dispose();
      for (const m of mats) m.dispose();
      for (const t of ownedTextures) t.dispose();
    },
  };
}
