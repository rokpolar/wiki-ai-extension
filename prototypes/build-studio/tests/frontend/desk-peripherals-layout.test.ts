import * as THREE from 'three';
import { describe, expect, it, vi } from 'vitest';

vi.mock('../../src/engine/rendering/studioLighting', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  createPresetBackdropTexture: vi.fn(() => new THREE.Texture()),
}));

import { CASE_REGISTRY } from '../../src/engine/domain/caseRegistry';
import { STUDIO_PRESETS } from '../../src/engine/domain/presets';
import type { SurfaceTextureSet } from '../../src/engine/rendering/pbrTextures';
import { EnvironmentController } from '../../src/engine/rendering/environmentController';
import {
  buildStudioRoom,
  computeDeskCaseOffset,
  DESK_CENTER_Z_M,
  DESK_DARK_MAT_THICKNESS_M,
  DESK_DEPTH_M,
  DESK_KEYBOARD_GLB_URL,
  DESK_KEYBOARD_POS,
  DESK_MONITOR_GLB_URL,
  DESK_MONITOR_POS,
  DESK_MONITOR_WIDTH_M,
  DESK_WIDTH_M,
  isDeskStudioPreset,
} from '../../src/engine/rendering/studioRooms';
import { createHeadlessStudioEngine } from './studioEngineFixture';

function makeDummySurface(): SurfaceTextureSet {
  const tex = new THREE.DataTexture(new Uint8Array([255, 255, 255, 255]), 1, 1);
  return {
    map: tex,
    roughnessMap: tex,
    bumpMap: tex,
    bumpScale: 0.002,
    dispose: () => tex.dispose(),
  };
}

describe('desk studio layout & peripherals', () => {
  it('exposes white-studio, dark-gaming, and daylight-desk presets and marks desk presets accurately', () => {
    expect(Object.keys(STUDIO_PRESETS).sort()).toEqual(['dark-gaming', 'daylight-desk', 'white-studio']);
    expect(isDeskStudioPreset('dark-gaming')).toBe(true);
    expect(isDeskStudioPreset('daylight-desk')).toBe(true);
    expect(isDeskStudioPreset('white-studio')).toBe(false);
  });

  it('places every registered chassis to the right of the centered monitor and inside desk bounds', () => {
    const deskMinZ = DESK_CENTER_Z_M - DESK_DEPTH_M / 2;
    const deskMaxZ = DESK_CENTER_Z_M + DESK_DEPTH_M / 2;
    for (const def of Object.values(CASE_REGISTRY)) {
      const [wMm, dMm] = def.summary.dimensionsMm;
      const wM = wMm / 1000;
      const dM = dMm / 1000;
      const offset = computeDeskCaseOffset(wM, dM);
      const caseLeftX = offset.x - wM / 2;
      const caseRightX = offset.x + wM / 2;
      const caseMinZ = offset.z - dM / 2;
      const caseMaxZ = offset.z + dM / 2;

      // Clear of centered 32" monitor right edge (+0.3595m) and dark-gaming deskmat right edge (+0.47m)
      expect(caseLeftX, `${def.id} clears monitor`).toBeGreaterThanOrEqual(DESK_MONITOR_WIDTH_M / 2 + 0.12);
      expect(caseLeftX, `${def.id} clears deskmat`).toBeGreaterThanOrEqual(0.49);
      // Fits comfortably inside desk edges
      expect(caseRightX, `${def.id} within right edge`).toBeLessThanOrEqual(DESK_WIDTH_M / 2 - 0.08);
      expect(caseMinZ, `${def.id} within rear edge`).toBeGreaterThanOrEqual(deskMinZ + 0.05);
      expect(caseMaxZ, `${def.id} within front edge`).toBeLessThanOrEqual(deskMaxZ - 0.05);
    }
  });

  it('builds detailed dark-gaming desk assembly with peripheralsMount and respects shifted roomRoot', () => {
    const surface = makeDummySurface();
    const white = buildStudioRoom('white-studio', STUDIO_PRESETS['white-studio'], surface, true);
    expect(white.peripheralsMount).toBeNull();
    expect(white.peripheralShadowBounds).toBeNull();
    white.dispose();

    const dark = buildStudioRoom('dark-gaming', STUDIO_PRESETS['dark-gaming'], surface, true);
    expect(dark.peripheralsMount).not.toBeNull();
    expect(dark.peripheralsMount!.position.y).toBeCloseTo(DESK_DARK_MAT_THICKNESS_M, 6);
    expect(dark.root.getObjectByName('dark_gaming_desk_assembly')).toBeDefined();
    expect(dark.root.getObjectByName('desk_height_controller')).toBeDefined();
    expect(dark.root.getObjectByName('desk_headphone_hook')).toBeDefined();

    // Register external RGB material and toggle accent lights
    const rgbMat = new THREE.MeshStandardMaterial({
      color: '#ffffff',
      emissive: '#38bdf8',
      emissiveIntensity: 1.5,
    });
    dark.registerExternalAccentMaterial(rgbMat);
    dark.setAccentLightsEnabled(false);
    expect(rgbMat.emissiveIntensity).toBe(0);
    dark.setAccentLightsEnabled(true);
    expect(rgbMat.emissiveIntensity).toBeCloseTo(1.5, 6);

    // Shifting parent roomRoot updates wallGuard local checks cleanly
    const parent = new THREE.Group();
    parent.position.set(-0.6, 0, 0.08);
    parent.add(dark.root);
    dark.updateForCamera(new THREE.Vector3(0, 0.5, 0.8));
    dark.dispose();
    rgbMat.dispose();
    surface.dispose();
  });

  it('loads, mounts, caches, and toggles monitor & keyboard GLBs on dark-gaming', async () => {
    const loadedUrls: string[] = [];
    const makeFakeGltf = (meshName: string, isRgb = false) => {
      const scene = new THREE.Group();
      const mat = new THREE.MeshStandardMaterial({ color: '#ffffff', emissive: '#00ff88', emissiveIntensity: 1.8 });
      if (isRgb) mat.userData.isRgb = true;
      const mesh = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.1, 0.1), mat);
      mesh.name = meshName;
      scene.add(mesh);
      return { scene };
    };
    const fakeLoader = {
      loadAsync: vi.fn(async (url: string) => {
        loadedUrls.push(url);
        if (url.includes('Odyssey')) return makeFakeGltf('Monitor_Core_RGB_Ring');
        return makeFakeGltf('Doubleshot_PBT', true);
      }),
    };

    const roomRoot = new THREE.Group();
    const surface = makeDummySurface();
    const config = { preset: 'dark-gaming' as 'dark-gaming' | 'white-studio', colorTempK: 5500, rgbEnabled: true };
    const env = new EnvironmentController({
      renderer: { capabilities: { getMaxAnisotropy: () => 4 } } as unknown as THREE.WebGLRenderer,
      scene: new THREE.Scene(),
      roomRoot,
      backdropMat: new THREE.MeshBasicMaterial(),
      pmremGenerator: {} as THREE.PMREMGenerator,
      hemiLight: new THREE.HemisphereLight(),
      keyLight: new THREE.DirectionalLight(),
      fillLight: new THREE.DirectionalLight(),
      rimLight: new THREE.DirectionalLight(),
      contactShadowMesh: new THREE.Mesh(),
      contactCore: new THREE.Mesh(new THREE.PlaneGeometry(), new THREE.MeshBasicMaterial()),
      sharedEngineTextures: new Set(),
      gltfLoader: fakeLoader as unknown as import('three/addons/loaders/GLTFLoader.js').GLTFLoader,
      getConfig: () => config as unknown as import('../../src/engine/domain/types').StudioConfig,
      getCameraPosition: () => new THREE.Vector3(0, 0.4, 1),
      isDisposed: () => false,
      markShadowDirty: vi.fn(),
      invalidate: vi.fn(),
    });
    vi.spyOn(env, 'getOrBuildEnvMap').mockReturnValue(new THREE.Texture());
    vi.spyOn(env, 'getOrBuildFloorSurface').mockReturnValue(surface);

    env.applyPreset('dark-gaming');
    await vi.waitFor(() => {
      const mount = env.getActiveRoom()?.peripheralsMount;
      expect(mount?.getObjectByName('desk_monitor')).toBeDefined();
      expect(mount?.getObjectByName('desk_keyboard')).toBeDefined();
    });

    const mount = env.getActiveRoom()!.peripheralsMount!;
    const mon = mount.getObjectByName('desk_monitor')!;
    const kbd = mount.getObjectByName('desk_keyboard')!;
    expect(mon.position.x).toBe(DESK_MONITOR_POS.x);
    expect(mon.position.z).toBe(DESK_MONITOR_POS.z);
    expect(kbd.position.x).toBe(DESK_KEYBOARD_POS.x);
    expect(kbd.position.z).toBe(DESK_KEYBOARD_POS.z);
    expect(loadedUrls).toEqual([DESK_MONITOR_GLB_URL, DESK_KEYBOARD_GLB_URL]);

    // Switching away and back to dark-gaming reuses the exact cached room instance without refetching or duplicating
    const firstDarkRoom = env.getActiveRoom();
    config.preset = 'white-studio';
    env.applyPreset('white-studio');
    config.preset = 'dark-gaming';
    env.applyPreset('dark-gaming');
    expect(env.getActiveRoom()).toBe(firstDarkRoom);
    expect(env.getActiveRoom()!.peripheralsMount!.children).toHaveLength(2);
    expect(fakeLoader.loadAsync).toHaveBeenCalledTimes(2);

    // Pre-warming dark-gaming from white-studio populates both room cache and peripheral GLBs ahead of time
    env.dispose();
    fakeLoader.loadAsync.mockClear();
    config.preset = 'white-studio';
    env.applyPreset('white-studio');
    env.warmPresetCache('dark-gaming');
    await vi.waitFor(() => {
      const prewarmed = env.getOrBuildRoom('dark-gaming').peripheralsMount!;
      expect(prewarmed.getObjectByName('desk_monitor')).toBeDefined();
      expect(prewarmed.getObjectByName('desk_keyboard')).toBeDefined();
    });
    expect(fakeLoader.loadAsync).toHaveBeenCalledTimes(2);
    config.preset = 'dark-gaming';
    env.applyPreset('dark-gaming');
    const darkMount = env.getActiveRoom()!.peripheralsMount!;
    expect(darkMount.getObjectByName('desk_monitor')).toBeDefined();
    expect(darkMount.getObjectByName('desk_keyboard')).toBeDefined();

    // Toggling RGB turns off both named accent rings and userData.isRgb materials
    const ringMesh = darkMount.getObjectByName('Monitor_Core_RGB_Ring') as THREE.Mesh;
    const keycapMesh = darkMount.getObjectByName('Doubleshot_PBT') as THREE.Mesh;
    env.getActiveRoom()!.setAccentLightsEnabled(false);
    expect((ringMesh.material as THREE.MeshStandardMaterial).emissiveIntensity).toBe(0);
    expect((keycapMesh.material as THREE.MeshStandardMaterial).emissiveIntensity).toBe(0);

    env.dispose();
  });

  it('shifts roomRoot in StudioEngine so the PC case sits to the right of desk center on dark-gaming', () => {
    const { engine } = createHeadlessStudioEngine({ config: { preset: 'white-studio', caseId: 'lp-p8' } });
    const roomRoot = (engine as unknown as { roomRoot: THREE.Group }).roomRoot;
    const env = (engine as unknown as { envController: EnvironmentController }).envController;
    vi.spyOn(env, 'applyPreset').mockImplementation(() => {});

    engine.updateConfig({ preset: 'dark-gaming' });
    // Desk center moves to -X so caseRoot at x=0 stands on the right side of the desk (+X in desk-local)
    expect(roomRoot.position.x).toBeLessThan(-0.5);
    expect(roomRoot.position.z).toBeGreaterThan(0);

    engine.updateConfig({ preset: 'daylight-desk' });
    expect(roomRoot.position.x).toBeLessThan(-0.5);
    expect(roomRoot.position.z).toBeGreaterThan(0);

    engine.updateConfig({ preset: 'white-studio' });
    expect(roomRoot.position.x).toBe(0);
    expect(roomRoot.position.z).toBe(0);
  });

  it('mounts modular daylight-desk structure + 5 peripheral GLBs and hides fallback oak slab', async () => {
    const fakeLoader = {
      loadAsync: vi.fn(async (url: string) => {
        const scene = new THREE.Group();
        const mesh = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.1, 0.1), new THREE.MeshStandardMaterial());
        if (url.includes('Daylight-Creator-Monitor')) mesh.name = 'Monitor_Screen';
        else if (url.includes('Daylight-Laptop-Stand')) mesh.name = 'Laptop_Screen';
        else mesh.name = url.split('/').pop() ?? 'prop';
        scene.add(mesh);
        return { scene };
      }),
    };
    const roomRoot = new THREE.Group();
    const surface = makeDummySurface();
    const config = { preset: 'daylight-desk' as const, colorTempK: 5500, rgbEnabled: true };
    const env = new EnvironmentController({
      renderer: { capabilities: { getMaxAnisotropy: () => 4 } } as unknown as THREE.WebGLRenderer,
      scene: new THREE.Scene(),
      roomRoot,
      backdropMat: new THREE.MeshBasicMaterial(),
      pmremGenerator: {} as THREE.PMREMGenerator,
      hemiLight: new THREE.HemisphereLight(),
      keyLight: new THREE.DirectionalLight(),
      fillLight: new THREE.DirectionalLight(),
      rimLight: new THREE.DirectionalLight(),
      contactShadowMesh: new THREE.Mesh(),
      contactCore: new THREE.Mesh(new THREE.PlaneGeometry(), new THREE.MeshBasicMaterial()),
      sharedEngineTextures: new Set(),
      gltfLoader: fakeLoader as unknown as import('three/addons/loaders/GLTFLoader.js').GLTFLoader,
      getConfig: () => config as unknown as import('../../src/engine/domain/types').StudioConfig,
      getCameraPosition: () => new THREE.Vector3(0, 0.4, 1),
      isDisposed: () => false,
      markShadowDirty: vi.fn(),
      invalidate: vi.fn(),
    });
    vi.spyOn(env, 'getOrBuildEnvMap').mockReturnValue(new THREE.Texture());
    vi.spyOn(env, 'getOrBuildFloorSurface').mockReturnValue(surface);

    env.applyPreset('daylight-desk');
    await vi.waitFor(() => {
      const room = env.getActiveRoom()!;
      expect(room.structureMount?.getObjectByName('daylight_oak_desk')).toBeDefined();
      expect(room.peripheralsMount?.children).toHaveLength(5);
    });
    const room = env.getActiveRoom()!;
    expect(room.structureFallback?.visible).toBe(false);
    expect(room.peripheralsMount?.getObjectByName('daylight_monitor')).toBeDefined();
    expect(room.peripheralsMount?.getObjectByName('daylight_laptop_stand')).toBeDefined();
    expect(room.peripheralsMount?.getObjectByName('daylight_gamepad_dock')).toBeDefined();
    expect(room.peripheralsMount?.getObjectByName('daylight_keyboard')).toBeDefined();
    expect(room.peripheralsMount?.getObjectByName('daylight_mouse')).toBeDefined();
    expect(fakeLoader.loadAsync).toHaveBeenCalledTimes(6);

    // Self-emissive display screens disable shadow acne reception/casting and enable polygonOffset
    const monitorScreen = room.peripheralsMount?.getObjectByName('Monitor_Screen') as THREE.Mesh;
    const laptopScreen = room.peripheralsMount?.getObjectByName('Laptop_Screen') as THREE.Mesh;
    const mouseProp = room.peripheralsMount?.getObjectByName('daylight_mouse')!.children[0] as THREE.Mesh;
    expect(monitorScreen.castShadow).toBe(false);
    expect(monitorScreen.receiveShadow).toBe(false);
    expect((monitorScreen.material as THREE.Material).polygonOffset).toBe(true);
    expect(laptopScreen.castShadow).toBe(false);
    expect(laptopScreen.receiveShadow).toBe(false);
    expect((laptopScreen.material as THREE.Material).polygonOffset).toBe(true);
    expect(mouseProp.castShadow).toBe(true);
    expect(mouseProp.receiveShadow).toBe(true);

    env.dispose();
  });
});
