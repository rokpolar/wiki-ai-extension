import * as T from 'three';
import { expect, it } from 'vitest';
import { batchStaticMeshes } from '../../src/engine/core/meshBatcher';
import { buildPowerCables } from '../../src/engine/assembly/powerCables';
import { collectCableObstacles } from '../../src/engine/assembly/cableRouter3D';
import { configureGlass, createTemperedGlass, preparePathtraceLighting } from '../../src/engine/rendering/interiorLighting';
import { contactShadowScales } from '../../src/engine/StudioEngine';
import { DEFAULT_STUDIO_CONFIG, DEFAULT_BUILD_SELECTION } from '../../src/engine/domain/presets';
import { mountBuild } from './datum-scene';

it('merges static draws in root space without losing indexed or UV-less triangles', () => {
  const root = new T.Group();
  root.position.x = 3;
  const mat = new T.MeshStandardMaterial();
  for (let i = 0; i < 12; i++) {
    const box = new T.BoxGeometry(.04,.02,.01);
    const mesh = new T.Mesh(i % 2 ? box : box.toNonIndexed().deleteAttribute('uv'), mat);
    mesh.position.x = i * .06;
    root.add(mesh);
  }
  const before = new T.Box3().setFromObject(root);
  batchStaticMeshes(root);
  expect(root.children).toHaveLength(1);
  const batch = root.children[0] as T.Mesh;
  expect(batch.geometry.index?.count).toBe(12 * 36);
  expect(batch.geometry.attributes.uv.count).toBe(batch.geometry.attributes.position.count);
  expect(Math.max(...batch.geometry.attributes.bakedOcclusion.array)).toBeGreaterThan(0);
  expect(batch.matrixAutoUpdate).toBe(false);
  expect(new T.Box3().setFromObject(root).max.distanceTo(before.max)).toBeLessThan(1e-6);
});

it('keeps rotor clusters, markers, switches, RGB and glass individually addressable', () => {
  const root = new T.Group();
  const mat = new T.MeshStandardMaterial();
  for (const name of ['fan_rotor','Impeller','Axial_blade','ROG_emblem','Hub001','case_power_button','port_cpu','mate_primary','socket_fan','glass']) {
    const parent = new T.Group();
    parent.name = name;
    parent.add(new T.Mesh(new T.BoxGeometry(), mat));
    root.add(parent);
  }
  for (const name of ['SFF_LED_ARGB','SFF_LED_Fixed_Power','SFF_Glass_Clear']) {
    const shared = new T.MeshStandardMaterial({name});
    root.add(new T.Mesh(new T.BoxGeometry(), shared), new T.Mesh(new T.BoxGeometry(), shared));
  }
  const original = [...root.children];
  batchStaticMeshes(root);
  expect(root.children).toEqual(original);
  expect(original.every(o => o.matrixAutoUpdate)).toBe(true);
});

it('restores shared single-pass glass after a path traced X-ray snapshot', () => {
  const scene = new T.Scene();
  const mat = createTemperedGlass('glass_smoke', 'standard');
  configureGlass(mat, 'standard', .41);
  scene.add(new T.Mesh(new T.BoxGeometry(), mat), new T.Mesh(new T.BoxGeometry(), mat));
  const capture = preparePathtraceLighting(scene, DEFAULT_STUDIO_CONFIG);
  expect(mat).toMatchObject({ transmission: 1, transparent: false, blending: T.NormalBlending });
  capture.restore();
  expect(mat).toMatchObject({ transmission: 0, transparent: true, blending: T.CustomBlending, opacity: .41 });
  expect(mat.userData.singlePassPhysicalGlass).toBe(true);
  const shader = {fragmentShader: T.ShaderLib.physical.fragmentShader};
  mat.onBeforeCompile(shader as never, {} as never);
  expect(shader.fragmentShader).toContain('0.04 + 0.96 * pow(edge, 5.0)');
  expect(shader.fragmentShader).not.toContain('#include <opaque_fragment>');
});

it('scales both contact layers independently in width and depth', () => {
  const small = contactShadowScales(.135, .335);
  const large = contactShadowScales(.24, .54);
  for (const axis of [0,1]) {
    expect(small.soft[axis]).toBeGreaterThan(small.core[axis]);
    for (const layer of ['core','soft'] as const)
      expect(large[layer][axis]/small[layer][axis]).toBeCloseTo(axis ? .54/.335 : .24/.135);
  }
});

it('reduces static hardware submissions in the default LP-P8 build', async () => {
  const { mounted } = await mountBuild('lp-p8', DEFAULT_BUILD_SELECTION);
  let before = 0, after = 0;
  for (const part of mounted.values()) {
    part.traverse(o => { if (o instanceof T.Mesh) before++; });
    batchStaticMeshes(part, { rigidHardware: true });
    part.traverse(o => { if (o instanceof T.Mesh) after++; });
  }
  expect(after).toBeLessThan(before / 2);
});

it('separates motion groups and excludes sub-6mm details from shadow maps', () => {
  const root = new T.Group();
  const mat = new T.MeshStandardMaterial();
  for (const part of [1, 2]) for (const size of [.004, .012]) for (let i = 0; i < 2; i++) {
    const mesh = new T.Mesh(new T.BoxGeometry(size, size, size), mat);
    mesh.userData.part = part;
    mesh.castShadow = true;
    root.add(mesh);
  }
  batchStaticMeshes(root);
  expect(root.children).toHaveLength(4);
  expect(root.children.filter(m => m.castShadow)).toHaveLength(2);
});

it('preserves ATX 24-pin and GPU power cable routing after rigid hardware batching and pool cloning', async () => {
  const sel = { ...DEFAULT_BUILD_SELECTION, gpu: 'msi-rtx-5080-inspire-3x-oc' };
  const { caseRoot, caseBox, byCategory } = await mountBuild('lp-p8', sel);
  caseRoot.updateMatrixWorld(true);
  const rawCtx = { caseRoot, caseBox, mountedHardware: byCategory };
  rawCtx.obstacles = collectCableObstacles(rawCtx);
  const rawCables = buildPowerCables(sel, 'carbon-black', undefined, undefined, 0, rawCtx);
  expect(rawCables.children.map(c => c.name)).toEqual(['cable_atx_24pin', 'cable_gpu_12v2x6']);

  const batchedMap = new Map<string, T.Object3D>();
  for (const [key, part] of byCategory) {
    batchStaticMeshes(part, { rigidHardware: true });
    // Mirror StudioEngine's glbHardwarePool.clone(true) behavior
    const cloned = part.clone(true);
    part.parent!.add(cloned);
    part.removeFromParent();
    batchedMap.set(key, cloned);
  }
  caseRoot.updateMatrixWorld(true);
  const context = { caseRoot, caseBox, mountedHardware: batchedMap };
  context.obstacles = collectCableObstacles(context);
  const cables = buildPowerCables(sel, 'carbon-black', undefined, undefined, 0, context);
  const bundleNames = cables.children.map(c => c.name);
  expect(bundleNames).toEqual(['cable_atx_24pin', 'cable_gpu_12v2x6']);
  let cableMeshes = 0;
  cables.traverse(o => { if (o instanceof T.Mesh) cableMeshes++; });
  expect(cableMeshes).toBeGreaterThan(20);

  // Also verify ATX tower (Meshify 2 + RTX 5090 FE + Seasonic Focus GX-1000) routes both ATX & GPU cables
  const m2 = await mountBuild('fractal-design-meshify-2', {
    mobo: 'atx-x870e', ram: 'trident-z5-rgb', gpu: 'rtx-5090-fe',
    psu: 'seasonic-focus-gx-1000', cooler: 'nh-u12a-chromax-black', fan_top: 'nf-a12x25-brown', fan_rear: null,
  });
  m2.caseRoot.updateMatrixWorld(true);
  const m2Ctx = { caseRoot: m2.caseRoot, caseBox: m2.caseBox, mountedHardware: m2.byCategory };
  m2Ctx.obstacles = collectCableObstacles(m2Ctx);
  const m2Cables = buildPowerCables(
    { mobo: 'atx-x870e', ram: 'trident-z5-rgb', gpu: 'rtx-5090-fe', psu: 'seasonic-focus-gx-1000', cooler: 'nh-u12a-chromax-black', fan_top: 'nf-a12x25-brown', fan_rear: null },
    'carbon-black', undefined, undefined, 0, m2Ctx
  );
  expect(m2Cables.children.map(c => c.name)).toEqual(['cable_atx_24pin', 'cable_gpu_12v2x6']);
}, 15_000);
