import * as T from 'three';
import { expect, it } from 'vitest';
import { mountBuild, worldBoxMm } from './datum-scene';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import { applyCaseFinish, prepareCaseMaterials } from '../../src/engine/rendering/caseMaterials';
import { parseInitialStateFromUrl } from '../../src/utils/studioConfig';
const id = 'fractal-design-north',
  north = getCaseDefinition(id);
it('seats the North ATX assembly behind the intake and under the fan rails', async () => {
  const { caseRoot, byCategory, mounted, unmounted } = await mountBuild(id, {
    ...north.defaultSelection,
    fan_rear: 'nf-a12x25-brown',
  });
  expect(unmounted).toEqual([]);
  expect(north.supportsPowerCables).toBe(false);
  for (const [k, o] of mounted)
    if (k.startsWith('socket_fan_top')) {
      const fan = worldBoxMm(o);
      expect(fan.max.y).toBeCloseTo(463, 2);
      expect(fan.min.y).toBeGreaterThan(worldBoxMm(byCategory.get('cooler')!).max.y);
    }
  const rear = worldBoxMm(mounted.get('socket_fan_rear_1')!);
  expect(rear.min.z).toBeCloseTo(-219.5, 2);
  expect(rear.max.z).toBeLessThan(worldBoxMm(byCategory.get('cooler')!).min.z);
  const board = byCategory.get('mobo')!;
  const posts = caseRoot.getObjectByName('ATX_standoffs')! as T.Mesh;
  const vertices = posts.geometry.getAttribute('position');
  const tips = Array.from({ length: vertices.count }, (_, i) =>
    new T.Vector3().fromBufferAttribute(vertices, i).applyMatrix4(posts.matrixWorld),
  );
  // Seven plated holes of the X870E model, measured in PCB coordinates.
  for (const z of [7, 155, 298])
    for (const x of z === 298 ? [7, 155, 237] : [7, 237]) {
      const center = board.localToWorld(new T.Vector3(x, 0, z).multiplyScalar(0.001));
      expect(tips.some((p) => p.distanceTo(center) < 0.00002)).toBe(true);
    }
  const part = (name: string) => worldBoxMm(byCategory.get(name)!);
  const bounds = (name: string) => worldBoxMm(caseRoot.getObjectByName(name)!);
  expect(part('psu').min.z).toBeCloseTo(-220.5, 2);
  expect(part('psu').max.y).toBeLessThan(108);
  expect(part('gpu').min.z).toBeCloseTo(-211.5, 2);
  expect(part('gpu').max.z).toBeLessThan(bounds('Aspect_140_215').min.z);
  expect(part('cooler').min.x).toBeGreaterThan(-103.5);
  expect(bounds('ATX_standoffs').min.x).toBeCloseTo(75.5, 2);
});
it('switches all North panels and timber without losing grain', async () => {
  const { caseRoot } = await mountBuild(id, {});
  const { entries } = prepareCaseMaterials(
    [{ object: caseRoot, partGroup: 1 }],
    id,
    () => {
      throw Error('unexpected perf');
    },
    new Set(),
  );
  const mat = (name: string) =>
    entries.find((e) => e.source.name === name)!.material as T.MeshStandardMaterial;
  expect(north.finishes).toHaveLength(4);
  for (const f of [...north.finishes, north.finishes[0]]) {
    expect(parseInitialStateFromUrl('case=' + id + '&finish=' + f.id, () => false).config.caseFinish).toBe(
      f.id,
    );
    applyCaseFinish(entries, f);
    expect(mat('SFF_North_Side').visible).toBe(f.id.endsWith('mesh'));
    expect(mat('SFF_Glass_North_LightTint').visible).toBe(!f.id.endsWith('mesh'));
    expect(mat('SFF_Case_Secondary').map).toBeTruthy();
    expect(mat('SFF_Case_Secondary').color.getHexString()).toBe(f.secondaryHex.slice(1));
  }
});
it('aligns the North vents and top rail holes with their mounting planes', async () => {
  const { caseRoot } = await mountBuild(id, {});
  const solid = (group: string, x: number, z: number, y: number) => {
    const ray = new T.Raycaster(
      new T.Vector3(x, y + 5, z).multiplyScalar(0.001),
      new T.Vector3(0, -1, 0),
      0,
      0.01,
    );
    return ray.intersectObject(caseRoot.getObjectByName(group + '_SFF_Case_Primary')!).length > 0;
  };
  expect(solid('P02_Top', 0, 158, 466)).toBe(true);
  expect(solid('P02_Top', 0, -180, 466)).toBe(false);
  expect(solid('P03_Base', 0, -160, 19)).toBe(false);
  expect(solid('S01_PSU', 0, -160, 109)).toBe(false);
  for (const x of [-72.5, 32.5]) {
    for (const z of [-102.5, 2.5, 17.5, 122.5]) {
      expect(solid('C05_ATX_Tray', x, z, 463)).toBe(false);
      expect(solid('C05_ATX_Tray', x + 3, z, 463)).toBe(true);
    }
  }
});
it('keeps the North audio and USB sockets open down to the connector floor', async () => {
  const { caseRoot } = await mountBuild(id, {});
  const lid = caseRoot.getObjectByName('P02_Top')!;
  const surface = (x: number, z: number) => {
    const ray = new T.Raycaster(new T.Vector3(x / 1000, 0.48, z / 1000), new T.Vector3(0, -1, 0));
    return ray.intersectObject(lid, true)[0].point.y * 1000;
  };
  for (const x of [-44, -29]) expect(surface(x, 158)).toBeCloseTo(455.05, 1);
  for (const x of [-11, 11]) {
    for (const dx of [-5, 0, 5]) expect(surface(x + dx, 158.8)).toBeCloseTo(453.75, 1);
    expect(surface(x, 156.68)).toBeCloseTo(466.8, 1);
    expect(surface(x, 163)).toBeCloseTo(468, 1);
  }
  for (const z of [157.1, 158.9]) expect(surface(32, z)).toBeCloseTo(459.25, 1);
  expect(surface(32, 158)).toBeCloseTo(466.8, 1);
});
