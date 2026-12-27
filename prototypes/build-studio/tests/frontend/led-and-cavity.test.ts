import * as THREE from 'three';
import { describe, expect, it, vi } from 'vitest';
import { disposeObject3D } from '../../src/engine/core/disposeThree';
import { cloneRgbConfig } from '../../src/engine/domain/presets';
import { describeCavity, prepareCaseMaterials } from '../../src/engine/rendering/caseMaterials';
import {
  addGlassRimAttribute, CAVITY_CLOSED_FACTOR, cavityEnvironmentFactor, CavityLighting, createTemperedGlass,
  InteriorRgbLighting, type CavityState,
} from '../../src/engine/rendering/interiorLighting';
import { applyLedDiffuserShader, calibrateLedIntensity, RgbController } from '../../src/engine/simulation/rgbController';
import { applyPowerLedMaterials, createFallbackPowerButton } from '../../src/engine/simulation/systemPowerAndRgb';
import { createHeadlessStudioEngine } from './studioEngineFixture';

const FRAGMENT = '#include <common>\n#include <emissivemap_fragment>\n#include <opaque_fragment>\n#include <dithering_fragment>';
const compile = (material: THREE.Material) => {
  const shader = { fragmentShader: FRAGMENT, vertexShader: '#include <common>\n#include <begin_vertex>', uniforms: {} };
  material.onBeforeCompile(shader as unknown as THREE.WebGLProgramParametersWithUniforms, {} as THREE.WebGLRenderer);
  return shader;
};
const rgb = () => ({ ...cloneRgbConfig(), mode: 'sync' as const, effect: 'static' as const, syncColor: '#ff0040', brightness: 1 });
const led = (color: string, extra: THREE.MeshStandardMaterialParameters = {}) => {
  const material = new THREE.MeshStandardMaterial({
    name: 'SFF_LED_ARGB', color, emissive: '#ffffff', emissiveIntensity: 0.3, roughness: 0.2, ...extra,
  });
  material.userData = { isRgb: true, isRealGlbRgb: true, rgbIntensity: 0.3 };
  return { material, mesh: new THREE.Mesh(new THREE.BoxGeometry(), material) };
};

describe('LED calibration', () => {
  it('keeps the reference, narrows the authored spread and preserves order', () => {
    expect(calibrateLedIntensity(2)).toBe(2);
    const spread = [0.06, 0.3, 0.65, 1.42, 2, 2.2, 3.2].map(calibrateLedIntensity);
    expect([...spread].sort((a, b) => a - b)).toEqual(spread);
    expect(Math.min(...spread)).toBeGreaterThanOrEqual(0.9);
    expect(Math.max(...spread)).toBeLessThanOrEqual(2.6);
    for (const bad of [0, -1, Number.NaN]) expect(calibrateLedIntensity(bad)).toBe(2);
  });

  it('turns white diffusers milky and dark lenses smoked while off, and restores them when lit', () => {
    const white = led('#ffffff');
    const dark = led('#050505');
    const controller = new RgbController(1);
    const hosts = [{ object: white.mesh, zone: 'ram' as const }, { object: dark.mesh, zone: 'gpu' as const }];
    const run = (powerOn: boolean, dt: number) => controller.update(dt, { powerOn, rgbEnabled: true, rgb: rgb() });
    controller.sync(hosts);
    run(false, 5);
    const lightness = (m: THREE.MeshStandardMaterial) => m.color.getHSL({ h: 0, s: 0, l: 0 }).l;
    expect(lightness(white.material)).toBeGreaterThan(0.3);
    expect(lightness(dark.material)).toBeLessThan(0.1);
    expect(lightness(dark.material)).toBeGreaterThan(0.02);
    expect(white.material.roughness).toBeGreaterThan(0.5);
    expect(white.material.emissiveIntensity).toBe(0);
    // A rescan while dark must not mistake the frosted look for the authored one.
    controller.sync(hosts);
    run(true, 5);
    expect(white.material.color.getHexString()).toBe('ffffff');
    expect(dark.material.color.getHexString()).toBe('050505');
    expect(white.material.roughness).toBeCloseTo(0.2);
    expect(white.material.emissive.getHexString()).toBe('ff0040');
    expect(white.material.emissiveIntensity).toBeCloseTo(calibrateLedIntensity(0.3));
  });

  it('leaves LEDs with their own artwork untouched', () => {
    const screen = led('#ffffff', { emissiveMap: new THREE.Texture() });
    const before = screen.material.onBeforeCompile;
    const controller = new RgbController(0);
    controller.sync([{ object: screen.mesh, zone: 'cooler' }]);
    controller.update(0, { powerOn: false, rgbEnabled: true, rgb: rgb() });
    expect(screen.material.color.getHexString()).toBe('ffffff');
    expect(screen.material.roughness).toBeCloseTo(0.2);
    expect(screen.material.onBeforeCompile).toBe(before);
  });

  it('drops a rainbow glow baked into a light guide so it goes milky when off', () => {
    const baked = new THREE.Texture();
    const guide = led('#ffffff', { name: 'Light guide', map: baked, emissiveMap: baked });
    const controller = new RgbController(0);
    controller.sync([{ object: guide.mesh, zone: 'ram' }]);
    controller.update(0, { powerOn: false, rgbEnabled: true, rgb: rgb() });
    expect([guide.material.map, guide.material.emissiveMap]).toEqual([null, null]);
    expect(guide.material.color.getHexString()).not.toBe('ffffff');
  });

  it('adds the core falloff once and keeps an existing shader patch', () => {
    const { material } = led('#ffffff');
    const existing = vi.fn();
    material.onBeforeCompile = existing;
    applyLedDiffuserShader(material);
    applyLedDiffuserShader(material);
    const { fragmentShader } = compile(material);
    expect(existing).toHaveBeenCalledTimes(1);
    expect(fragmentShader.match(/float ledCore/g)).toHaveLength(1);
    expect(material.customProgramCacheKey().match(/led-diffuser/g)).toHaveLength(1);
  });

  it('tone maps strips and the power ring instead of clipping them to neon', () => {
    const root = new THREE.Group();
    const marker = new THREE.Group();
    marker.name = 'rgb_strip_interior';
    root.add(marker, new THREE.Mesh(new THREE.BoxGeometry()));
    new RgbController(1).attachCaseAccents(root, new THREE.Box3().setFromObject(root));
    const strip = root.getObjectByName('case_interior_led_strip') as THREE.Mesh;
    const ring = createFallbackPowerButton().getObjectByName('power_led_ring') as THREE.Mesh;
    for (const { material } of [strip, ring]) expect((material as THREE.Material).toneMapped).toBe(true);
    const power = ring.material as THREE.MeshStandardMaterial;
    applyPowerLedMaterials([power], 1, false);
    expect(power.emissiveIntensity).toBeGreaterThan(2);
  });
});

describe('interior bounce', () => {
  const drive = { powerOn: true, rgbEnabled: true, rtLightingEnabled: true, qualityTier: 'high' } as const;

  it('stays inside the chamber and is capped', () => {
    const pool = new InteriorRgbLighting(new THREE.Group());
    const chamber = new THREE.Box3(new THREE.Vector3(-0.1, 0, -0.2), new THREE.Vector3(0.1, 0.3, 0.2));
    pool.sync([{ zone: 'fans', position: [0, 0.29, 0], color: '#ffffff', intensity: 50 }], drive, Infinity, chamber);
    const light = pool.lights.find((l) => l.intensity > 0)!;
    expect(light.position.y).toBeLessThan(0.23);
    expect(light.position.y).toBeGreaterThan(0.18);
    expect(light.intensity).toBeCloseTo(0.06);
    pool.sync([{ zone: 'fans', position: [0, 0.29, 0], color: '#ffffff', intensity: 50 }], { ...drive, explode: 1 }, Infinity, chamber);
    expect(light.intensity).toBeCloseTo(0.015);
    expect(light.decay).toBe(2);
  });
});

describe('interior light switching', () => {
  it('shows and hides the pool as one group, so fades never change the shader light count', () => {
    const pool = new InteriorRgbLighting(new THREE.Group());
    const on = { powerOn: true, rgbEnabled: true, rtLightingEnabled: true, qualityTier: 'high' } as const;
    pool.sync([
      { zone: 'ram', position: [0, 0, 0], color: '#ffffff', intensity: 2 },
      { zone: 'gpu', position: [0, 0, 0], color: '#ffffff', intensity: 0.1 },
    ], on);
    const counts = new Set([pool.lights.filter((l) => l.visible).length]);
    for (let i = 0; i < 200; i++) {
      pool.sync([], { ...on, powerOn: false }, 1 / 60);
      counts.add(pool.lights.filter((l) => l.visible).length);
    }
    expect([...counts]).toEqual([3, 0]);
  });
});

describe('cavityEnvironmentFactor', () => {
  const closed: CavityState = {
    sideOpen: 0, panelDetach: 0, explode: 0, unenclosed: false, perforated: false, glazed: false,
  };

  it('is darkest behind solid panels and lighter behind mesh or glass', () => {
    const solid = cavityEnvironmentFactor(closed);
    expect(solid).toBeCloseTo(CAVITY_CLOSED_FACTOR);
    const mesh = cavityEnvironmentFactor({ ...closed, perforated: true });
    const both = cavityEnvironmentFactor({ ...closed, perforated: true, glazed: true });
    expect(solid).toBeLessThan(mesh);
    expect(mesh).toBeLessThan(both);
    expect(both).toBeLessThan(1);
  });

  it.each([['sideOpen', 0.35], ['panelDetach', 0.35], ['explode', 0.15]] as const)('restores full IBL early on %s', (key, at) => {
    let last = cavityEnvironmentFactor(closed);
    for (let i = 1; i <= 10; i++) {
      const next = cavityEnvironmentFactor({ ...closed, [key]: (at * i) / 10 });
      expect(next).toBeGreaterThanOrEqual(last);
      last = next;
    }
    expect(last).toBe(1);
    expect(cavityEnvironmentFactor({ ...closed, [key]: 1 })).toBe(1);
  });

  it('treats x-ray and isolated views as open', () => {
    expect(cavityEnvironmentFactor({ ...closed, unenclosed: true })).toBe(1);
  });
});

describe('CavityLighting', () => {
  const envA = new THREE.Texture();
  const envB = new THREE.Texture();

  it('scales the scene environment, follows it, and restores the authored state', () => {
    const inside = new THREE.MeshStandardMaterial({ envMapIntensity: 1.15 });
    const glass = createTemperedGlass('SFF_Glass_Clear', 'high');
    const glassIntensity = glass.envMapIntensity;
    const cavity = new CavityLighting();
    cavity.setMaterials([inside, glass, new THREE.MeshBasicMaterial()]);
    expect(cavity.update(0.4, envA, 0.9)).toBe(true);
    expect(inside.envMap).toBe(envA);
    expect(inside.envMapIntensity).toBeCloseTo(0.36);
    expect([glass.envMap, glass.envMapIntensity]).toEqual([null, glassIntensity]);
    expect(cavity.update(0.4, envA, 0.9)).toBe(false);
    cavity.update(0.4, envB, 1);
    expect(inside.envMap).toBe(envB);
    cavity.update(1, envB, 1);
    expect([inside.envMap, inside.envMapIntensity]).toEqual([null, 1.15]);
  });

  it('releases materials that leave the case and paints new ones immediately', () => {
    const a = new THREE.MeshStandardMaterial({ envMapIntensity: 1.2 });
    const b = new THREE.MeshStandardMaterial();
    const cavity = new CavityLighting();
    cavity.setMaterials([a]);
    cavity.update(0.5, envA, 1);
    cavity.setMaterials([b]);
    expect([a.envMap, a.envMapIntensity]).toEqual([null, 1.2]);
    expect(b.envMapIntensity).toBe(0.5);
    cavity.dispose();
    expect(b.envMap).toBeNull();
  });

  it('never lets part disposal free the shared environment', () => {
    const env = new THREE.Texture();
    env.isRenderTargetTexture = true;
    const disposed = vi.fn();
    env.addEventListener('dispose', disposed);
    disposeObject3D(new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({ envMap: env })));
    expect(disposed).not.toHaveBeenCalled();
  });

  it('is driven by the engine from panel, explode and x-ray state', () => {
    const material = new THREE.MeshStandardMaterial();
    const scene = new THREE.Scene();
    scene.environment = envA;
    const group = new THREE.Group();
    group.add(new THREE.Mesh(new THREE.BoxGeometry(), material));
    const { engine } = createHeadlessStudioEngine({
      scene, mountedHardware: new Map([['socket_gpu_pcie', { group }]]), caseNodes: [{ object: new THREE.Group() }],
      isolatedUuid: null, isCurrentlyXray: false, cavityDirty: true, cavityShell: {}, caseMaterials: null,
    });
    const e = engine as unknown as Record<string, unknown> & { updateCavityLighting(): void };
    e.updateCavityLighting();
    expect(material.envMapIntensity).toBeCloseTo(CAVITY_CLOSED_FACTOR);
    for (const [key, open, shut] of [['currentSideOpen', 1, 0], ['currentExplode', 1, 0], ['isCurrentlyXray', true, false]]) {
      e[key as string] = open;
      e.updateCavityLighting();
      expect(material.envMap, String(key)).toBeNull();
      e[key as string] = shut;
      e.updateCavityLighting();
      expect(material.envMap, String(key)).toBe(envA);
    }
  });

  it('collects inner chassis materials, not the outer shell or glass', () => {
    const node = (name: string, partGroup: number) => ({
      object: new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({ name })), partGroup,
    });
    const nodes = [node('SFF_Case_Primary', 1), node('Steel tray', 8), node('SFF_Glass_Clear', 2)];
    const { entries } = prepareCaseMaterials(nodes, 'lp-p8', () => { throw Error(); }, new Set());
    const cavity = describeCavity(entries);
    expect(cavity.materials).toEqual([nodes[1].object.material]);
    expect(cavity).toMatchObject({ perforated: false, glazed: true });
  });
});

describe('tempered glass edge', () => {
  it('stores pane coordinates in metres regardless of node scale', () => {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(4, 200, 300), createTemperedGlass('SFF_Glass_Smoke', 'high'));
    mesh.scale.setScalar(0.001);
    addGlassRimAttribute(mesh);
    const rim = mesh.geometry.getAttribute('glassRim');
    expect(rim.count).toBe(mesh.geometry.getAttribute('position').count);
    expect([rim.getZ(0), rim.getW(0)]).toEqual([expect.closeTo(0.15), expect.closeTo(0.1)]);
    expect(Math.abs(rim.getX(0))).toBeCloseTo(0.15);
    expect(Math.abs(rim.getY(0))).toBeCloseTo(0.1);
  });

  it('keeps single-pass Fresnel and adds the tinted, highlighted edge', () => {
    for (const name of ['SFF_Glass_Smoke', 'SFF_Glass_Clear']) {
      const { fragmentShader, vertexShader } = compile(createTemperedGlass(name, 'high'));
      expect(fragmentShader).toContain('0.04 + 0.96 * pow(edge, 5.0)');
      expect(fragmentShader).not.toContain('#include <opaque_fragment>');
      expect(fragmentShader).toContain('vGlassRim.z > 0.0');
      expect(vertexShader).toContain('attribute vec4 glassRim');
    }
  });
});
