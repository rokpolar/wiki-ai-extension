import * as T from 'three';
import { expect, it } from 'vitest';
import { mountBuild, worldBoxMm } from './datum-scene';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import { openMoodPanel } from '../../src/engine/assembly/variableMounting';
import { applyCaseFinish, prepareCaseMaterials } from '../../src/engine/rendering/caseMaterials';
import { parseInitialStateFromUrl } from '../../src/utils/studioConfig';

const id = 'fractal-design-mood';
const mood = getCaseDefinition(id);
const datum = (o: T.Object3D) => o.getWorldPosition(new T.Vector3()).multiplyScalar(1000);
function face(o: T.Object3D, axis: 'x' | 'y' | 'z', side: 'min' | 'max') {
  const box = worldBoxMm(o),
    p = box.getCenter(new T.Vector3());
  p[axis] = box[side][axis];
  return p;
}
it.each(['sf1000', 'loki-1000-sfxl'])(
  'Mood seats %s on its side without an IEC extension',
  async (psu) => {
    const { caseRoot, byCategory } = await mountBuild(id, { psu });
    const unit = byCategory.get('psu')!;
    const seat = caseRoot.getObjectByName('Mood_SFX_seat')!;
    expect(face(seat, 'x', 'max').distanceTo(datum(unit.getObjectByName('mate_primary')!))).toBeLessThan(
      0.01,
    );
    expect(mood.supportsPowerCables).toBe(false);
    expect(caseRoot.getObjectByName('Mood_AC_plug')).toBeUndefined();
    expect(caseRoot.getObjectByName('C05_ITX_Tray_SFF_Case_Fixed_Dynamic')).toBeUndefined();
    const box = worldBoxMm(unit);
    expect(box.min.y).toBeGreaterThan(256);
    expect(box.max.y).toBeLessThan(382);
    expect(box.max.x).toBeLessThan(87);
    expect(box.min.z).toBeGreaterThan(-29);
  },
);
it('matches the ITX rings, bottom ports, folded riser, GPU and 180mm fan', async () => {
  const { caseRoot, byCategory, unmounted } = await mountBuild(id, mood.defaultSelection);
  expect(unmounted).toEqual([]);
  const board = byCategory.get('mobo')!,
    gpu = byCategory.get('gpu')!;
  const posts: T.Object3D[] = [];
  caseRoot.traverse((o) => {
    if (o.name.startsWith('Mood_post_')) posts.push(o);
  });
  expect(posts).toHaveLength(4);
  for (const [depth, across] of [
    [165, 6.35],
    [165, 163.8],
    [33, 6.35],
    [10.2, 163.8],
  ]) {
    const ring = board
      .localToWorld(new T.Vector3(depth, 0, across).multiplyScalar(0.001))
      .multiplyScalar(1000);
    expect(posts.some((p) => face(p, 'z', 'max').distanceTo(ring) < 0.01)).toBe(true);
  }
  const io = worldBoxMm(board.getObjectByName('24__Integrated_rear_IO')!);
  expect(io.min.y).toBeLessThan(44);
  expect(io.min.x).toBeGreaterThan(-86);
  expect(io.max.x).toBeLessThan(76);
  expect(io.min.z).toBeGreaterThan(-27.5);
  expect(io.max.z).toBeLessThan(20.5);
  const deck = caseRoot.getObjectByName('Mood_IO_deck') as T.Mesh;
  const ray = new T.Raycaster();
  // Sample the actual GLB opening at each IO shield corner, just inside its perimeter.
  for (const x of [io.min.x + 0.05, io.max.x - 0.05])
    for (const z of [io.min.z + 0.05, io.max.z - 0.05]) {
      ray.set(new T.Vector3(x * 0.001, 0.04, z * 0.001), new T.Vector3(0, 1, 0));
      expect(ray.intersectObject(deck, false)).toHaveLength(0);
    }
  const input = face(caseRoot.getObjectByName('Mood_riser_input')!, 'z', 'min');
  expect(input.distanceTo(datum(board.getObjectByName('socket_gpu_pcie')!))).toBeLessThan(0.01);
  const output = face(caseRoot.getObjectByName('Mood_GPU_seat')!, 'x', 'max');
  expect(output.distanceTo(datum(gpu.getObjectByName('mate_primary')!))).toBeLessThan(0.01);
  const box = worldBoxMm(gpu);
  expect(box.max.z).toBeLessThan(-37);
  expect(box.min.z).toBeGreaterThan(-103.4);
  expect(box.max.y).toBeLessThan(406);
  const fan = face(caseRoot.getObjectByName('Mood_180_frame')!, 'y', 'max');
  expect(fan.distanceTo(datum(caseRoot.getObjectByName('socket_fan_top_1')!))).toBeLessThan(0.01);
  expect(worldBoxMm(byCategory.get('cooler')!).max.z).toBeLessThan(96);
});
it('switches both sleeve finishes, retaining the textile map and black chassis', async () => {
  const { caseRoot } = await mountBuild(id, {});
  const { entries } = prepareCaseMaterials(
    [{ object: caseRoot, partGroup: 1 }],
    id,
    () => {
      throw Error('unexpected perf');
    },
    new Set(),
  );
  const material = (name: string) =>
    entries.find((e) => e.source.name === name)!.material as T.MeshStandardMaterial;
  const textile = material('SFF_Mood_Textile'),
    frame = material('SFF_Case_Fixed_Chassis'),
    original = frame.color.clone();
  expect(mood.finishes.map((f) => f.id)).toEqual(['obsidian', 'light-gray']);
  for (const f of mood.finishes) {
    expect(parseInitialStateFromUrl('case=' + id + '&finish=' + f.id, () => false).config.caseFinish).toBe(
      f.id,
    );
    applyCaseFinish(entries, f);
    expect(textile.color.getHexString()).toBe(f.secondaryHex.slice(1));
    expect(textile.map).toBeTruthy();
    expect(textile.metalness).toBe(0);
    expect(material('SFF_Mood_Grille').color.getHexString()).toBe(f.albedoHex.slice(1));
    expect(frame.color.equals(original)).toBe(true);
  }
});
it('removes the GPU vent before lifting the sleeve', () => {
  const rear = new T.Vector3(),
    shell = new T.Vector3();
  openMoodPanel(rear, 5, 0.2);
  openMoodPanel(shell, 4, 0.2);
  expect(rear.z).toBeLessThan(0);
  expect(shell.y).toBe(0);
  openMoodPanel(shell, 4, 1);
  expect(shell.toArray()).toEqual([0, 0.44, 0]);
});
