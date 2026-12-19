import * as T from 'three';
import { expect, it } from 'vitest';
import { mountBuild, worldBoxMm } from './datum-scene';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import { applyCaseFinish, prepareCaseMaterials } from '../../src/engine/rendering/caseMaterials';
import { parseInitialStateFromUrl } from '../../src/utils/studioConfig';

const id = 'hyte-x50';
const x50 = getCaseDefinition(id);
it('seats the X50 ATX build below the top PSU', async () => {
  const { byCategory, unmounted } = await mountBuild(id, x50.defaultSelection);
  expect(unmounted).toEqual([]);
  const bounds = (part: string) => worldBoxMm(byCategory.get(part)!);
  expect(bounds('psu').min.y).toBeGreaterThan(bounds('mobo').max.y);
  expect(bounds('cooler').min.x).toBeGreaterThan(-123);
  expect(bounds('gpu').max.z).toBeLessThan(200);
});
it('restores all seven X50 finishes and switches feet with the paint', async () => {
  const { caseRoot } = await mountBuild(id, {});
  const tex = new T.CanvasTexture(null!);
  const { entries } = prepareCaseMaterials(
    [{ object: caseRoot, partGroup: 1 }],
    id,
    () => ({ alphaMap: tex, normalMap: tex, roughnessMap: tex, dispose() {} }),
    new Set(),
  );
  const mat = (name: string) =>
    entries.find((e) => e.source.name === name)!.material as T.MeshStandardMaterial;
  expect(x50.finishes).toHaveLength(7);
  for (const f of [...x50.finishes, x50.finishes[0]]) {
    expect(parseInitialStateFromUrl('case=' + id + '&finish=' + f.id, () => false).config.caseFinish).toBe(
      f.id,
    );
    applyCaseFinish(entries, f);
    const loop = ['snow-white', 'pitch-black', 'wild-cherry'].includes(f.id);
    expect(mat('SFF_X50_Foot_Loop').visible).toBe(loop);
    expect(mat('SFF_X50_Foot_Round').visible).toBe(!loop);
    expect(mat('SFF_Perf_Mesh').color.getHexString()).toBe(f.albedoHex.slice(1));
  }
});
