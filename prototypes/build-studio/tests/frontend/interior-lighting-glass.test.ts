import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { prepareCaseMaterials } from '../../src/engine/rendering/caseMaterials';
import { configureGlass, createTemperedGlass, InteriorRgbLighting, preparePathtraceLighting } from '../../src/engine/rendering/interiorLighting';
import { RgbController, type InteriorRgbSample } from '../../src/engine/simulation/rgbController';
import { DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';

const samples: InteriorRgbSample[] = [
  { zone: 'ram', position: [1, 0.1, 0], intensity: 2, color: '#ff0000' },
  { zone: 'gpu', position: [1, 0, 0], intensity: 1, color: '#00ff00' },
  { zone: 'case_interior', position: [1, 0.2, 0], intensity: 1, color: '#0000ff' },
];
const drive = { powerOn: true, rgbEnabled: true, rtLightingEnabled: true, qualityTier: 'high' } as const;

describe('tempered glass', () => {
  it.each(['high', 'standard', 'mobile'] as const)('upgrades named and transparent panels on %s', tier => {
    const nodes = ['SFF_Glass_Smoke', 'SFF_Glass_Clear', ''].map(name => {
      const object = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({ name, transparent: true }));
      if (!name) object.name = 'Side_Window';
      return { object, partGroup: 2 };
    });
    prepareCaseMaterials(nodes, 'lp-p8', () => { throw Error(); }, new Set(), tier);
    for (const { object } of nodes) {
      const mat = object.material as THREE.MeshPhysicalMaterial;
      expect(mat).toBeInstanceOf(THREE.MeshPhysicalMaterial);
      expect(mat.ior).toBeCloseTo(1.5);
      expect(mat.clearcoat).toBe(0);
      expect(mat.thickness).toBe(0);
      expect(mat.side).toBe(THREE.FrontSide);
      expect(mat.roughness).toBe(0);
      expect(mat.envMapIntensity).toBeGreaterThanOrEqual(0.5);
      expect(mat).toMatchObject({
        transmission: 0, transparent: true, depthWrite: false, blending: THREE.CustomBlending,
        blendSrc: THREE.OneFactor, blendDst: THREE.OneMinusSrcAlphaFactor, blendEquation: THREE.AddEquation,
      });
      configureGlass(mat, 'mobile', 0.5);
      expect(mat.opacity).toBeCloseTo(0.5);
      expect(mat.transparent).toBe(true);
      configureGlass(mat, 'high');
      expect(mat.transmission).toBe(0);
      expect(mat.opacity).toBe(1);
      expect(mat.transparent).toBe(true);
    }
  });

  it('preserves glass and animated controller colors while boosting shared emitters only once', () => {
    const scene = new THREE.Scene();
    const glass = createTemperedGlass('SFF_Glass_Smoke', 'high');
    const led = new THREE.MeshStandardMaterial({ name: 'SFF_LED_ARGB', emissive: '#ffffff', emissiveIntensity: 2 });
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(), led);
    scene.add(mesh, mesh.clone(), new THREE.Mesh(mesh.geometry, glass));
    const controller = new RgbController(1);
    controller.sync([{ object: mesh, zone: 'ram' }]);
    const rgb = { ...DEFAULT_STUDIO_CONFIG.rgbConfig, mode: 'sync', effect: 'static', syncColor: '#36afff' } as const;
    controller.update(0, { ...drive, rgb });
    const before = led.emissiveIntensity;
    expect(DEFAULT_STUDIO_CONFIG.systemPowerOn).toBe(false);
    const capture = preparePathtraceLighting(scene, { ...DEFAULT_STUDIO_CONFIG, systemPowerOn: true, rgbConfig: rgb });
    expect(capture.glassMeshes).toHaveLength(1);
    expect(glass).toMatchObject({ transmission: 1, thickness: 0, clearcoat: 0, roughness: 0, ior: 1.5 });
    expect(led.emissive.getHexString()).toBe('36afff');
    expect(led.emissiveIntensity).toBe(before * 1.25);
    capture.restore();
    expect(led.emissiveIntensity).toBe(before);
    const dark = preparePathtraceLighting(scene, { ...DEFAULT_STUDIO_CONFIG, systemPowerOn: false });
    expect(led.emissiveIntensity).toBe(0);
    dark.restore();
  });
});

describe('InteriorRgbLighting', () => {
  it('transforms world samples and reuses the pool across quality changes', () => {
    const root = new THREE.Group();
    root.position.x = 1;
    const pool = new InteriorRgbLighting(root);
    pool.sync(samples, drive);
    pool.lights.forEach((light, i) => {
      expect(light).toBeInstanceOf(THREE.PointLight);
      expect(light.decay).toBe(2);
      expect(light.position.x).toBe(0);
      expect(light.position.y).toBeCloseTo(samples[i].position[1]);
      expect(light.color.getHexString()).toBe(samples[i].color.slice(1));
      expect(light.intensity).toBeGreaterThan(0);
    });
    for (const qualityTier of ['standard', 'mobile', 'high'] as const) {
      pool.sync(samples, { ...drive, qualityTier });
      expect(pool.lights.filter(l => l.visible && l.intensity > 0)).toHaveLength({ high: 3, standard: 2, mobile: 1 }[qualityTier]);
      expect(root.children).toHaveLength(3);
    }
  });

  it.each(['powerOn', 'rgbEnabled', 'rtLightingEnabled'])('fades fully out when %s is disabled', key => {
    const pool = new InteriorRgbLighting(new THREE.Group());
    pool.sync(samples, drive);
    const before = pool.lights[0].intensity;
    const off = { ...drive, [key]: false };
    expect(pool.sync(samples, off, 0.016)).toBe(true);
    expect(pool.lights[0].intensity).toBeLessThan(before);
    expect(pool.lights[0].intensity).toBeGreaterThan(0);
    expect(pool.sync(samples, off, 1)).toBe(false);
    expect(pool.lights.every(l => !l.visible && l.intensity === 0)).toBe(true);
  });
});
