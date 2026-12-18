import * as THREE from 'three';
import { expect, it } from 'vitest';
import { mountBuild, worldBoxMm } from './datum-scene';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import { getCatalogItem, ridgeStockFansFit } from '../../src/engine/domain/hardwareCatalog';
import { applyCaseFinish, prepareCaseMaterials } from '../../src/engine/rendering/caseMaterials';
import { parseInitialStateFromUrl } from '../../src/utils/studioConfig';

const id = 'fractal-design-ridge';
const ridge = getCaseDefinition(id);
const center = (o: THREE.Object3D) => worldBoxMm(o).getCenter(new THREE.Vector3());
const datum = (o: THREE.Object3D) => o.getWorldPosition(new THREE.Vector3()).multiplyScalar(1000);

it.each(['sf1000', 'loki-1000-sfxl'])(
  'seats %s with its IEC end down between the Ridge flanges',
  async (psu) => {
    const { caseRoot, byCategory } = await mountBuild(id, { psu });
    const unit = byCategory.get('psu')!;
    const seat = caseRoot.getObjectByName('Ridge_SFX_seat')!;
    const point = center(seat);
    point.y = worldBoxMm(seat).max.y;
    expect(point.distanceTo(datum(unit.getObjectByName('mate_primary')!))).toBeLessThan(0.01);
    const bounds = worldBoxMm(unit);
    expect(bounds.min.z).toBeGreaterThan(27);
    expect(bounds.max.z).toBeLessThan(153);
    expect(bounds.max.y).toBeLessThan(207);
    expect(bounds.min.y).toBeGreaterThan(44);
    if (psu === 'sf1000') {
      const inlet = unit.getObjectByName('R01_AC_인렛')!;
      const plug = caseRoot.getObjectByName('Ridge_AC_plug')!;
      expect(center(plug).x).toBeCloseTo(center(inlet).x, 2);
      expect(center(plug).z).toBeCloseTo(center(inlet).z, 2);
      expect(worldBoxMm(plug).max.y).toBeCloseTo(worldBoxMm(inlet).min.y, 2);
    }
  },
);

it('locates all four ITX posts, both riser ends, fans and rear I/O on the assembled Ridge', async () => {
  const { caseRoot, byCategory, unmounted } = await mountBuild(id, ridge.defaultSelection);
  expect(unmounted).toEqual([]);
  const board = byCategory.get('mobo')!;
  const io = worldBoxMm(board.getObjectByName('24__Integrated_rear_IO')!);
  expect(io.min.x).toBeGreaterThan(-40.4);
  expect(io.max.x).toBeLessThan(5.6);
  expect(io.min.y).toBeGreaterThan(32);
  expect(io.max.y).toBeLessThan(192);
  expect(io.min.z).toBeLessThan(-171);
  const posts: THREE.Object3D[] = [];
  caseRoot.traverse((o) => {
    if (o.name.startsWith('Ridge_post_')) posts.push(o);
  });
  expect(posts).toHaveLength(4);
  for (const [x, z] of [
    [165, 6.35],
    [165, 163.8],
    [33, 6.35],
    [10.2, 163.8],
  ]) {
    const ring = board.localToWorld(new THREE.Vector3(x, 0, z).multiplyScalar(0.001)).multiplyScalar(1000);
    expect(
      posts.some((p) => {
        const v = center(p);
        v.x = worldBoxMm(p).max.x;
        return v.distanceTo(ring) < 0.01;
      }),
    ).toBe(true);
  }
  const input = caseRoot.getObjectByName('Ridge_riser_input')!;
  const foot = center(input);
  foot.y = worldBoxMm(input).min.y;
  expect(foot.distanceTo(datum(board.getObjectByName('socket_gpu_pcie')!))).toBeLessThan(0.01);
  const output = caseRoot.getObjectByName('Ridge_PCIe_seat')!;
  const end = center(output);
  end.y = worldBoxMm(output).max.y;
  const gpu = byCategory.get('gpu')!;
  expect(end.distanceTo(datum(gpu.getObjectByName('mate_primary')!))).toBeLessThan(0.01);
  for (const k of [-1, 1]) {
    const fan = caseRoot.getObjectByName('Ridge_fan_' + k)!;
    const face = center(fan);
    face.x = worldBoxMm(fan).min.x;
    expect(
      face.distanceTo(datum(caseRoot.getObjectByName('socket_fan_side_' + (k === -1 ? 1 : 2))!)),
    ).toBeLessThan(0.01);
    expect(worldBoxMm(gpu).min.x - worldBoxMm(fan).max.x).toBeGreaterThan(10);
  }
  expect(worldBoxMm(byCategory.get('cooler')!).max.x).toBeLessThan(46.3);
});

it('keeps textile nonmetallic in both Ridge finishes and removes stock fans for thick GPUs or radiators', async () => {
  const { caseRoot } = await mountBuild(id, {});
  const { entries } = prepareCaseMaterials(
    [{ object: caseRoot, partGroup: 1 }],
    id,
    () => {
      throw Error('physical vents expected');
    },
    new Set(),
  );
  expect(ridge.finishes.map((f) => f.id)).toEqual(['obsidian', 'white']);
  for (const finish of ridge.finishes) {
    expect(
      parseInitialStateFromUrl('case=' + id + '&finish=' + finish.id, () => false).config.caseFinish,
    ).toBe(finish.id);
    applyCaseFinish(entries, finish);
    const fabric = caseRoot.getObjectByName('P01_Front_SFF_Ridge_Textile') as THREE.Mesh<
      THREE.BufferGeometry,
      THREE.MeshStandardMaterial
    >;
    expect(fabric.material.color.getHexString()).toBe(finish.secondaryHex.slice(1));
    expect(fabric.material.metalness).toBe(0);
    expect(fabric.material.map).toBeTruthy();
  }
  expect(ridgeStockFansFit(getCatalogItem(ridge.defaultSelection.gpu), false)).toBe(true);
  expect(ridgeStockFansFit(getCatalogItem('sapphire-rx-9070-xt-pulse'), false)).toBe(false);
  expect(ridgeStockFansFit(null, true)).toBe(false);
});
