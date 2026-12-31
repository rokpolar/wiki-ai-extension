import * as THREE from 'three';
import { describe, expect, it, vi } from 'vitest';
import { disposeObject3D } from '../../src/engine/core/disposeThree';
import { disposeThreeTree } from '../../src/engine/domain/glbValidator';
import { batchStaticMeshes } from '../../src/engine/core/meshBatcher';
import { applyCaseFinish, applyCaseOpacity, disposeCaseModel, prepareCaseMaterials, reclassifyCaseMaterials } from '../../src/engine/rendering/caseMaterials';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';

describe.each([disposeObject3D, disposeThreeTree])('%s', (dispose) => {
  it('releases unique model resources and retains protected textures', () => {
    const shared = new THREE.Texture();
    const owned = new THREE.Texture();
    const geo = new THREE.BoxGeometry();
    const mat = new THREE.MeshStandardMaterial({ map: owned, normalMap: shared });
    const geoDisposed = vi.spyOn(geo, 'dispose');
    const matDisposed = vi.spyOn(mat, 'dispose');
    const ownedDisposed = vi.spyOn(owned, 'dispose');
    const sharedDisposed = vi.spyOn(shared, 'dispose');
    const group = new THREE.Group().add(new THREE.Mesh(geo, mat), new THREE.Mesh(geo, [mat]));
    dispose(group, new Set([shared]));
    expect(geoDisposed).toHaveBeenCalledOnce();
    expect(matDisposed).toHaveBeenCalledOnce();
    expect(ownedDisposed).toHaveBeenCalledOnce();
    expect(sharedDisposed).not.toHaveBeenCalled();
  });
});

it('normalizes Studio and embed materials equally and restores the original role after late fixed parts', () => {
  const caseDef = getCaseDefinition('formd-t1');
  const finish = caseDef.finishes.find((entry) => entry.id === 'two-tone')!;
  const shared = new THREE.CanvasTexture({} as HTMLCanvasElement);
  const grain = { roughnessMap: shared, bumpMap: shared, dispose: vi.fn() };
  const perf = { alphaMap: shared, normalMap: shared, roughnessMap: shared, dispose: vi.fn() };
  const protectedTextures = new Set<THREE.Texture>([shared]);
  const panel = () => new THREE.Mesh(
    new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({ name: 'T1 Perf Bottom', color: 0x456789 })
  );
  const studio = panel();
  const embed = panel();
  const originalDispose = vi.spyOn(studio.material, 'dispose');
  const studioMaterials = prepareCaseMaterials([{ object: studio, partGroup: 7 }], caseDef.id, () => perf, protectedTextures);
  const embedMaterials = prepareCaseMaterials([{ object: embed, partGroup: 0 }], caseDef.id, () => perf, protectedTextures);
  expect(originalDispose).toHaveBeenCalledOnce();
  const delayedFixed = [{ role: 'bottom', hex: '#123456', materialMatch: ['T1 Perf Bottom'] }];
  const appearance = (mesh: typeof studio) => ({
    color: mesh.material.color.getHexString(), metalness: mesh.material.metalness,
    roughness: mesh.material.roughness, alphaTest: mesh.material.alphaTest,
    normalScale: mesh.material.normalScale.toArray(), roughnessMap: mesh.material.roughnessMap,
  });
  const configure = (materials: typeof studioMaterials, fixed = caseDef.fixedParts) => {
    reclassifyCaseMaterials(materials.entries, fixed, grain);
    applyCaseFinish(materials.entries, finish);
  };
  configure(studioMaterials);
  configure(embedMaterials);
  const baseline = appearance(studio);
  expect(baseline).toEqual(appearance(embed));
  expect(baseline).toMatchObject({
    color: finish.secondaryHex.slice(1), metalness: finish.secondaryMetalness, alphaTest: 0.48, normalScale: [1, 1], roughnessMap: shared,
  });
  configure(studioMaterials, delayedFixed);
  const fixed = appearance(studio);
  expect(fixed).toMatchObject({ color: '123456', metalness: 0.52, roughness: 0.42 });
  configure(studioMaterials, delayedFixed);
  expect(appearance(studio)).toEqual(fixed);
  configure(studioMaterials);
  expect(appearance(studio)).toEqual(baseline);
  const sharedDisposed = vi.spyOn(shared, 'dispose');
  disposeCaseModel(studio, studioMaterials, protectedTextures);
  disposeCaseModel(embed, embedMaterials, protectedTextures);
  expect(sharedDisposed).not.toHaveBeenCalled();
  shared.dispose();
});

it('switches Terra finishes while preserving the walnut front', () => {
  const terra = getCaseDefinition('fractal-design-terra');
  expect(terra.finishes.map(f => f.id)).toEqual(['silver', 'jade', 'graphite']);
  const texture = new THREE.Texture();
  const shell = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({ name: 'SFF_Case_Primary' }));
  const wood = new THREE.Mesh(new THREE.BoxGeometry(), new THREE.MeshStandardMaterial({
    name: 'SFF_Case_Fixed_Walnut', color: '#926346', map: texture,
  }));
  const { entries } = prepareCaseMaterials(
    [{ object: new THREE.Group().add(shell, wood), partGroup: 1 }], terra.id,
    () => { throw new Error('Unexpected perforation texture'); }, new Set([texture])
  );
  for (const finish of [...terra.finishes, terra.finishes[0]]) {
    applyCaseFinish(entries, finish);
    expect(shell.material.color.getHexString()).toBe(finish.albedoHex.slice(1));
    expect(wood.material.color.getHexString()).toBe('926346');
    expect(wood.material.map).toBe(texture);
  }
  disposeObject3D(shell);
  disposeObject3D(wood);
});

it.each(['SFF_Perf_Mesh', 'SFF_Perf_Mesh__2', 'SFF_Case_Fixed_Mesh', 'SFF_Case_Fixed_Mesh_Side'])('keeps authored %s cutouts and quantized UV transforms in both viewers', (name) => {
  const map = new THREE.Texture();
  map.repeat.set(16, 16);
  for (const partGroup of [0, 7]) {
    const panel = new THREE.Mesh(new THREE.PlaneGeometry(), new THREE.MeshStandardMaterial({
      name, map, transparent: true, depthWrite: false,
    }));
    prepareCaseMaterials([{ object: panel, partGroup }], 'fractal-design-era-2',
      () => { throw new Error('Unexpected replacement of authored cutouts'); }, new Set());
    expect(panel.material.map).toBe(map);
    expect(panel.material.map?.repeat.toArray()).toEqual([16, 16]);
    expect(panel.material.alphaMap).toBeNull();
    expect(panel.material.alphaTest).toBe(0.25);
    expect(panel.material.transparent).toBe(false);
    expect(panel.material.depthWrite).toBe(true);
    expect(panel.material.side).toBe(THREE.DoubleSide);
  }
});

function perforatedPanel(name: string, map: THREE.Texture | null = null) {
  const texture = () => new THREE.CanvasTexture({} as HTMLCanvasElement);
  const perf = { alphaMap: texture(), normalMap: texture(), roughnessMap: texture(), dispose: vi.fn() };
  const getPerfTextures = vi.fn(() => perf);
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(), new THREE.MeshStandardMaterial({ name, map, color: 0x456789 }));
  const { entries } = prepareCaseMaterials([{ object: mesh, partGroup: 0 }], 'fractal-design-era-2',
    getPerfTextures, new Set([perf.alphaMap, perf.normalMap, perf.roughnessMap]));
  return { mesh, entries, perf, getPerfTextures };
}

function compile(material: THREE.Material) {
  const shader = {
    uniforms: {} as Record<string, THREE.IUniform>,
    vertexShader: THREE.ShaderLib.physical.vertexShader,
    fragmentShader: THREE.ShaderLib.physical.fragmentShader,
  };
  material.onBeforeCompile(shader as THREE.WebGLProgramParametersWithUniforms, {} as THREE.WebGLRenderer);
  return shader;
}

it.each([
  ['SFF_Perf_Mesh', 'coarse-round'], ['SFF_Case_Fixed_Mesh', 'coarse-round'], ['SFF_Case_Fixed_Mesh_Side', 'fine-hex'],
])('falls back to procedural holes when %s has no texture', (name, variant) => {
  const { mesh, perf, getPerfTextures } = perforatedPanel(name);
  expect(getPerfTextures).toHaveBeenCalledWith(variant);
  expect(mesh.material).toMatchObject({
    map: null, alphaMap: perf.alphaMap, normalMap: perf.normalMap, alphaTest: 0.48, alphaToCoverage: true,
    transparent: false, depthWrite: true,
  });
});

it.each(['SFF_Perf_Mesh', 'SFF_Perf_Mesh__2'])('recolors %s and keeps its authored holes', (name) => {
  const map = new THREE.Texture();
  const { mesh, entries } = perforatedPanel(name, map);
  const finish = getCaseDefinition('formd-t1').finishes.find((entry) => entry.id === 'two-tone')!;
  applyCaseFinish(entries, finish);
  expect(mesh.material.color.getHexString()).toBe(finish.secondaryHex.slice(1));
  expect(mesh.material.map).toBe(map);
});

it('replaces the offline preview texture of T1 panels with procedural holes', () => {
  const { mesh, perf } = perforatedPanel('T1 Perf Side', new THREE.Texture());
  expect(mesh.material.map).toBeNull();
  expect(mesh.material.alphaMap).toBe(perf.alphaMap);
});

it('recolors authored SFF_Perf_Mesh but keeps SFF_Case_Fixed_Mesh, without touching the cutouts', () => {
  const finish = getCaseDefinition('fractal-design-terra').finishes[0];
  for (const [name, hex] of [['SFF_Perf_Mesh', finish.secondaryHex.slice(1)], ['SFF_Case_Fixed_Mesh', '456789']]) {
    const map = new THREE.Texture();
    const { mesh, entries } = perforatedPanel(name, map);
    applyCaseFinish(entries, finish);
    expect(mesh.material.color.getHexString()).toBe(hex);
    expect(mesh.material).toMatchObject({ map, alphaTest: 0.25, alphaToCoverage: true });
  }
});

it('renders perforations with averaged coverage and stays in the opaque, depth-writing pass', () => {
  const map = new THREE.Texture();
  const { mesh } = perforatedPanel('SFF_Perf_Mesh', map);
  // three clamps this to the GPU limit.
  expect(map.anisotropy).toBe(8);
  // Partly covered pixels must not lower the alpha of a transparent canvas.
  expect(mesh.material).toMatchObject({
    alphaToCoverage: true, transparent: false, depthWrite: true, blending: THREE.CustomBlending,
    blendSrc: THREE.OneFactor, blendDst: THREE.ZeroFactor, blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneFactor,
  });
  expect(mesh.castShadow).toBe(true);
  const { fragmentShader } = compile(mesh.material);
  expect(fragmentShader.startsWith('uniform float perfSampleCoverage;')).toBe(true);
  expect(fragmentShader).toContain('textureSize( map, 0 )');
  expect(fragmentShader).not.toContain('#include <alphatest_fragment>');

  const sharper = new THREE.Texture();
  sharper.anisotropy = 16;
  perforatedPanel('SFF_Perf_Mesh', sharper);
  expect(sharper.anisotropy).toBe(16);
});

it.each([
  ['an antialiased canvas', true, null, false, 1],
  ['a canvas without MSAA', false, null, false, 0],
  ['a multisampled target', false, { samples: 4 }, false, 1],
  ['a single-sample target', true, { samples: 0 }, false, 0],
  ['a transparent capture', true, null, true, 0],
])('picks the hole test for %s', (_label, antialias, target, transparentCapture, expected) => {
  const { mesh } = perforatedPanel('SFF_Perf_Mesh');
  const { uniforms } = compile(mesh.material);
  const renderer = {
    getRenderTarget: () => target, getContext: () => ({ getContextAttributes: () => ({ antialias }) }),
  } as unknown as THREE.WebGLRenderer;
  const scene = new THREE.Scene();
  scene.userData.transparentCapture = transparentCapture;
  mesh.material.onBeforeRender(renderer, scene, new THREE.PerspectiveCamera(), mesh.geometry, mesh, {} as THREE.Group);
  expect(uniforms.perfSampleCoverage.value).toBe(expected);
});

it('turns coverage off for the X-ray shell and restores it afterwards', () => {
  const { mesh, entries } = perforatedPanel('SFF_Perf_Mesh');
  applyCaseOpacity(entries, 0.5, true, 'high', false);
  expect(compile(mesh.material).fragmentShader).toContain('if ( diffuseColor.a <= 0.0 ) discard;');
  expect(mesh.material).toMatchObject({
    alphaToCoverage: false, blending: THREE.NormalBlending, transparent: true, depthWrite: false, opacity: 0.5,
  });
  applyCaseOpacity(entries, 1, true, 'high', false);
  expect(mesh.material).toMatchObject({
    alphaToCoverage: true, blending: THREE.CustomBlending, transparent: false, depthWrite: true, opacity: 1,
  });
});

it('still batches perforated panels and keeps both shader patches', () => {
  const { mesh } = perforatedPanel('SFF_Perf_Mesh');
  const unbatchedKey = mesh.material.customProgramCacheKey();
  const root = new THREE.Group().add(mesh, mesh.clone());
  batchStaticMeshes(root);
  expect(root.children).toHaveLength(1);
  expect(mesh.material.customProgramCacheKey()).not.toBe(unbatchedKey);
  const { fragmentShader, uniforms } = compile(mesh.material);
  expect(fragmentShader).toContain('perfSampleCoverage > 0.5');
  expect(fragmentShader).toContain('vOcclusion');
  expect(uniforms).toHaveProperty('perfSampleCoverage');
});

it('keeps the variant name and an authored alpha-only mask after cloning', () => {
  const name = 'SFF_Perf_Mesh__2';
  const alphaMap = new THREE.Texture();
  const panel = new THREE.Mesh(new THREE.PlaneGeometry(), new THREE.MeshStandardMaterial({ name, alphaMap }));
  panel.material.userData.bakedOcclusion = true;
  const { entries } = prepareCaseMaterials([{ object: panel, partGroup: 0 }], 'fractal-design-era-2',
    () => { throw new Error('Unexpected procedural fallback'); }, new Set());
  expect(panel.material.alphaMap).toBe(alphaMap);
  expect(entries[0].source.name).toBe(name);
  expect(panel.material.userData.bakedOcclusion).toBeUndefined();
  expect(compile(panel.material).uniforms).toHaveProperty('perfSampleCoverage');
});

it('applies every T1 finish to the real fascia, base and both mesh panels', async () => {
  const { loadModel } = await import('./datum-scene');
  const def = getCaseDefinition('formd-t1');
  const root = await loadModel(def.glbUrl);
  expect(root.getObjectByName('mate_primary')?.userData.finishes).toEqual(def.finishes);
  const surface = (prefix: string) => {
    const node = root.children.find(o => o.name.startsWith(prefix)) as THREE.Mesh;
    return node.material as THREE.MeshStandardMaterial;
  };
  const texture = new THREE.Texture();
  const grain = { roughnessMap: texture, bumpMap: texture, dispose: vi.fn() };
  const prepared = prepareCaseMaterials(
    root.children.map(object => ({ object, partGroup: object.userData.part })), def.id,
    () => ({ alphaMap: texture, normalMap: texture, roughnessMap: texture, dispose: vi.fn() }), new Set([texture]),
  );
  reclassifyCaseMaterials(prepared.entries, def.fixedParts, grain);
  const combinations = new Set<string>();
  for (const finish of def.finishes) {
    applyCaseFinish(prepared.entries, finish);
    const hex = (name: string) => '#' + surface(name).color.getHexString();
    expect(hex('F01')).toBe(finish.albedoHex);
    expect(hex('F02')).toBe(finish.railHex);
    for (const side of ['P03_GPU_mesh', 'P04_ITX_mesh']) {
      expect(hex(side)).toBe(finish.secondaryHex);
      expect(surface(side).roughness).toBe(finish.secondaryRoughness);
      expect(surface(side).map).toBeTruthy();
    }
    combinations.add([hex('F01'), hex('F02'), hex('P03_GPU_mesh')].join('/'));
  }
  expect(combinations.size).toBe(6);
  disposeCaseModel(root, prepared, new Set([texture]));
  texture.dispose();
});
