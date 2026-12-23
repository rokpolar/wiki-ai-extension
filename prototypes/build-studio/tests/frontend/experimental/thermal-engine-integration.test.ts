import * as THREE from 'three';
import { describe, expect, it, vi } from 'vitest';
import { ThermalVolumeRenderer } from '../../../src/experimental/thermal/thermalVolumeRenderer';
import {
  DEFAULT_THERMAL_CONFIG,
  THERMAL_MAX_SIM_SEC,
  type ThermalHotspot,
  type VoxelFieldVolume,
} from '../../../src/experimental/thermal/thermalTypes';
import { createHeadlessStudioEngine } from '../studioEngineFixture';

const config = { ...DEFAULT_THERMAL_CONFIG, enabled: true, voxelResolution: 16 as const };
const spot: ThermalHotspot = {
  zone: 'gpu',
  positionNormalized: [0.5, 0.5, 0.5],
  worldPosition: [1, 2, 3],
  deltaC: 5,
};

function field(): VoxelFieldVolume {
  return {
    nx: 2,
    ny: 3,
    nz: 4,
    deltaT: new Float32Array(24).fill(4),
    solidMask: new Uint8Array(24),
    boundsMin: [0, 0, 0],
    boundsMax: [2, 4, 6],
    maxScaleDeltaC: 8,
    version: 1,
  };
}

function meshes(root: THREE.Object3D) {
  const [cube, slice, ...markers] = root.children as THREE.Mesh<THREE.BufferGeometry, THREE.ShaderMaterial>[];
  return { cube, slice, markers, texture: cube.material.uniforms.uField.value as THREE.Data3DTexture };
}

describe('ThermalVolumeRenderer', () => {
  it('packs x-fastest bytes, skips duplicate versions, and disposes replaced and active resources', () => {
    const renderer = new ThermalVolumeRenderer();
    const volume = field();
    volume.deltaT.set([-1, 4, 10]);
    renderer.syncVolume(volume, config, [spot, { ...spot, deltaC: 1.99 }], 'standard');
    const { cube, texture, markers, slice } = meshes(renderer.group);
    expect(renderer.group.layers.mask).toBe(1);
    expect(cube.scale.toArray()).toEqual([2, 4, 6]);
    expect(cube.position.toArray()).toEqual([1, 2, 3]);
    expect(texture).toBeInstanceOf(THREE.Data3DTexture);
    expect(texture.image).toMatchObject({ width: 2, height: 3, depth: 4 });
    expect(Array.from(texture.image.data!.slice(0, 3))).toEqual([0, 128, 255]);
    expect(slice.visible).toBe(false);
    expect(markers.filter((m) => m.visible)).toHaveLength(1);
    expect(markers[0].position.toArray()).toEqual(spot.worldPosition);
    const version = texture.version;
    volume.deltaT[0] = 8;
    renderer.syncVolume(volume, { ...config, showHeatmap: false }, [], 'mobile');
    expect(texture.version).toBe(version);
    expect(texture.image.data![0]).toBe(0);
    expect(renderer.group.visible).toBe(false);
    expect(cube.material.uniforms.uSteps.value).toBe(24);
    renderer.setVisible(true);
    expect(renderer.group.visible).toBe(true);
    volume.version++;
    renderer.syncVolume(volume, config, [], 'high');
    expect(meshes(renderer.group).texture).toBe(texture);
    expect(texture.version).toBe(version + 1);
    expect(texture.image.data![0]).toBe(255);
    const replaced = vi.spyOn(texture, 'dispose');
    renderer.syncVolume({ ...volume, nx: 3, ny: 2 }, config, [], 'high');
    expect(replaced).toHaveBeenCalledOnce();
    const cleanup = [meshes(renderer.group).texture, cube.material, slice.geometry, markers[0].material].map(
      (resource) => vi.spyOn(resource, 'dispose'),
    );
    renderer.dispose();
    cleanup.forEach((spy) => expect(spy).toHaveBeenCalledOnce());
    expect(renderer.group.children).toHaveLength(0);
  });

  it.each(['x', 'y', 'z'] as const)('aligns the %s plane with the shared zone texture', (sliceAxis) => {
    const renderer = new ThermalVolumeRenderer();
    renderer.syncZoneFallback(
      [0, 0, 0],
      [2, 4, 6],
      [spot],
      { ...config, sliceAxis, slicePosition: 0.25 },
      'standard',
    );
    const { cube, slice, texture } = meshes(renderer.group);
    expect(texture.image).toMatchObject({ width: 12, height: 12, depth: 12 });
    const data = texture.image.data!;
    expect(data[5 + 12 * (5 + 12 * 5)]).toBeGreaterThan(data[0]);
    expect(slice.visible).toBe(true);
    expect(slice.material.uniforms.uField.value).toBe(texture);
    expect(cube.material.uniforms.uOpacity.value).toBeCloseTo(config.heatmapOpacity / 4);
    expect(slice.position[sliceAxis]).toBeCloseTo(cube.scale[sliceAxis] / 4);
    expect(new THREE.Vector3(0, 0, 1).applyQuaternion(slice.quaternion)[sliceAxis]).toBeCloseTo(1);
    renderer.dispose();
  });
});

function setup() {
  const onThermalSnapshot = vi.fn();
  const releaseAirflowCache = vi.fn();
  const { engine, motion } = createHeadlessStudioEngine({
    callbacks: { onThermalSnapshot },
    renderLoop: { releaseAirflowCache },
    invalidate: vi.fn(),
    syncEffectivePixelRatio: vi.fn(),
  });
  const root = () => motion.getAirflowRoot().parent!.getObjectByName('thermal_heatmap_root')!;
  return { engine, motion, onThermalSnapshot, releaseAirflowCache, root };
}

describe('StudioEngine thermal playback', () => {
  it.each(['zone', 'voxel'] as const)(
    'steps and throttles %s, pauses, refreshes the cache and tears down',
    async (mode) => {
      const { engine, motion, onThermalSnapshot, root, releaseAirflowCache } = setup();
      expect(root()).toBeUndefined();
      engine.setThermalConfig({ ...config, mode, running: true });
      await vi.waitFor(() => expect(root()).toBeDefined());
      expect(root().visible).toBe(true);
      expect(onThermalSnapshot).toHaveBeenCalledWith(expect.objectContaining({ mode, running: true }));
      const { texture } = meshes(root());
      const version = texture.version;
      onThermalSnapshot.mockClear();
      for (let i = 0; i < 5; i++) expect(motion.animate(1 / 60)).toBe(true);
      expect(onThermalSnapshot).not.toHaveBeenCalled();
      motion.animate(1 / 60);
      expect(onThermalSnapshot).toHaveBeenCalledOnce();
      expect(engine.getThermalSnapshot()?.elapsedSec).toBeCloseTo(3);
      expect(texture.version).toBeGreaterThan(version);
      motion.animate(20);
      expect(engine.getThermalSnapshot()?.elapsedSec).toBeCloseTo(4.5);
      engine.setThermalConfig({ ...config, mode });
      expect(motion.animate(0.05)).toBe(false);
      releaseAirflowCache.mockClear();
      engine.setThermalConfig({ ...config, mode, sliceAxis: 'x' });
      expect(releaseAirflowCache).toHaveBeenCalled();
      expect(meshes(root()).slice.visible).toBe(true);
      expect(engine.getThermalSnapshot()?.elapsedSec).toBeCloseTo(4.5);
      engine.setThermalConfig({ ...config, enabled: false });
      expect(onThermalSnapshot).toHaveBeenLastCalledWith(null);
      expect(engine.getThermalSnapshot()).toBeNull();
      expect(root().visible).toBe(false);
      const group = root();
      const dispose = vi.spyOn(texture, 'dispose');
      motion.dispose();
      motion.dispose();
      expect(group.parent).toBeNull();
      expect(dispose).toHaveBeenCalledOnce();
    },
  );

  it('invalidates paused particle frames without replacing the particle system', async () => {
    const { engine, motion, releaseAirflowCache, root } = setup();
    engine.setAirflowConfig({ ...motion.getAirflowConfig(), showParticles: true });
    const particles = motion.getAirflowParticleSystem();
    expect(particles).toBeTruthy();
    engine.setThermalConfig(config);
    await vi.waitFor(() => expect(root()).toBeDefined());
    engine.seekThermalSimulation(10);
    const { texture } = meshes(root());
    const version = texture.version;
    releaseAirflowCache.mockClear();
    engine.setThermalConfig({ ...config, sliceAxis: 'z', slicePosition: 0.8 });
    expect(texture.version).toBe(version);
    expect(releaseAirflowCache).toHaveBeenCalledOnce();
    expect(motion.getAirflowParticleSystem()).toBe(particles);
    expect(motion.animate(0.05)).toBe(false);
    motion.dispose();
  });

  it('maps a mounted GPU to the case-local heat source even in a translated comparison build', async () => {
    const group = new THREE.Group();
    group.add(new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.1, 0.1)));
    group.position.set(0.2, 0.3, 0.4);
    const { engine, motion } = createHeadlessStudioEngine({
      shellBounds: new THREE.Box3(new THREE.Vector3(), new THREE.Vector3(1, 1, 1)),
      mountedHardware: new Map([['socket_gpu', { group, pooled: false }]]),
      mountMeta: new Map([['socket_gpu', { category: 'gpu', partId: 'test' }]]),
      invalidate: vi.fn(),
    });
    const parent = motion.getAirflowRoot().parent!;
    parent.position.x = 2;
    parent.add(group);
    engine.setThermalConfig(config);
    await vi.waitFor(() => expect(engine.getThermalSnapshot()).not.toBeNull());
    const gpu = engine.getThermalSnapshot()!.hotspots.find((h) => h.zone === 'gpu')!;
    gpu.worldPosition.forEach((v, i) => expect(v).toBeCloseTo(group.position.getComponent(i)));
    motion.dispose();
  });

  it('seeks, jumps, resets and immediately emits the terminal frame', async () => {
    const { engine, motion, onThermalSnapshot } = setup();
    engine.setThermalConfig({ ...config, running: true });
    await vi.waitFor(() => expect(engine.getThermalSnapshot()).not.toBeNull());
    engine.seekThermalSimulation(120);
    expect(onThermalSnapshot).toHaveBeenLastCalledWith(expect.objectContaining({ elapsedSec: 120 }));
    engine.jumpThermalToSteadyState();
    expect(engine.getThermalSnapshot()).toMatchObject({ elapsedSec: THERMAL_MAX_SIM_SEC, running: false });
    engine.resetThermalSimulation();
    expect(engine.getThermalSnapshot()?.current.avgDeltaC).toBe(0);
    engine.seekThermalSimulation(THERMAL_MAX_SIM_SEC - 0.1);
    onThermalSnapshot.mockClear();
    expect(motion.animate(0.02)).toBe(false);
    expect(onThermalSnapshot).toHaveBeenCalledWith(
      expect.objectContaining({ elapsedSec: THERMAL_MAX_SIM_SEC, running: false }),
    );
    expect(motion.animate(0.02)).toBe(false);
    expect(onThermalSnapshot).toHaveBeenCalledOnce();
    motion.dispose();
  });

  it('preserves playback across solver switches and live ventilation edits', async () => {
    const { engine, motion, root } = setup();
    engine.setThermalConfig({ ...config, running: true });
    await vi.waitFor(() => expect(root()).toBeDefined());
    engine.seekThermalSimulation(5);
    const group = root();
    engine.setThermalConfig({ ...config, mode: 'voxel', running: true });
    expect(engine.getThermalSnapshot()).toMatchObject({ elapsedSec: 5, mode: 'voxel', running: true });
    const hash = () => engine.getThermalSnapshot()!.configHash;
    const closed = hash();
    engine.updateConfig({ sidePanelOpen: true });
    expect(hash()).not.toBe(closed);
    const open = hash();
    motion.setFanDirections('intake', 'intake');
    expect(hash()).not.toBe(open);
    expect(motion.animate(0.05)).toBe(true);
    engine.setThermalConfig({ ...config, running: true });
    expect(engine.getThermalSnapshot()).toMatchObject({ elapsedSec: 6.5, mode: 'zone', running: true });
    expect(root()).toBe(group);
    expect(meshes(group).texture.image.width).toBe(12);
    motion.dispose();
  });
});
