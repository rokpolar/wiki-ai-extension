import * as THREE from 'three';
import { describe, expect, it, vi } from 'vitest';
import { disposeObject3D } from '../../src/engine/disposeThree';
import { disposeThreeTree } from '../../src/engine/glbValidator';
import { applyCaseFinish, disposeCaseModel, prepareCaseMaterials, reclassifyCaseMaterials } from '../../src/engine/caseMaterials';
import { getCaseDefinition } from '../../src/engine/caseRegistry';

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
    color: finish.secondaryHex.slice(1), metalness: 0.7, alphaTest: 0.48, normalScale: [1, 1], roughnessMap: shared,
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
