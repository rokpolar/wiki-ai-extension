import { describe, expect, it } from 'vitest';
import { createCableMaterials } from '../../src/engine/assembly/cableStyles';
import { renderedRouteFits } from '../../src/engine/assembly/cableRouter3D';
import { RIBBON_STRIPS, buildRiserCable, detectRiserLayout, isPlaceholderRiser } from '../../src/engine/assembly/riserCableBuilder';
import type { CaseId, SpineSlotMode } from '../../src/engine/domain/types';
import { cableScene, meshesOf, type CableScene } from './cable-scene';

const materials = createCableMaterials('carbon-black');
const build = (scene: CableScene) => buildRiserCable({ context: scene.context, gpuPlate: scene.gpuPlate, caseParts: scene.caseParts }, materials);

function expectClear(scene: CableScene, riser: NonNullable<ReturnType<typeof build>>) {
  const { context } = scene;
  const hosts = new Set(['mobo', 'gpu']);
  const others = context.obstacles!.filter(o => !hosts.has(o.key));
  expect(renderedRouteFits(riser.group, riser.route, context.caseBox.clone().expandByScalar(.006), others, context.previous ?? [])).toBe(true);
  // Both ends sit on the slot and the card edge.
  const { curve } = riser.route;
  expect(curve.getPointAt(0).distanceTo(riser.layout.board.position)).toBeLessThan(.035);
  expect(curve.getPointAt(1).distanceTo(riser.layout.gpu.position)).toBeLessThan(.035);
}

describe('PCIe riser ribbon', () => {
  it('follows the FormD T1 spine through its slot modes and replaces the rigid riser socket', async () => {
    const lengths: number[] = [];
    const spans: number[] = [];
    for (const spine of [2.25, 2.5, 2.75, 3, 3.25] as SpineSlotMode[]) {
      const scene = await cableScene('formd-t1', { spine });
      const riser = build(scene)!;
      expect(riser, `spine ${spine}`).not.toBeNull();
      expect(riser.layout.kind).toBe('sandwich');
      // Only the socket is supplied by the chassis. Studio routes the ribbon.
      expect(scene.caseParts.filter(isPlaceholderRiser)).toHaveLength(0);
      const socket = scene.caseParts.find(part => part.name.startsWith('E01'))!;
      expect([...riser.swaps]).toEqual(meshesOf(socket).map(mesh => [mesh, null]));
      expectClear(scene, riser);
      lengths.push(riser.route.curve.getLength());
      spans.push(riser.layout.board.position.distanceTo(riser.layout.gpu.position));
    }
    expect(new Set(lengths.map(l => l.toFixed(5))).size).toBe(5);
    expect(new Set(spans.map(l => l.toFixed(5))).size).toBe(5);
    for (const length of lengths) expect(length).toBeLessThan(.25);
  }, 60_000);

  it('leaves the 2.0-slot T1 alone, where no ribbon clears the cooler', async () => {
    const scene = await cableScene('formd-t1', { spine: 2 });
    expect(detectRiserLayout({ context: scene.context, caseParts: scene.caseParts })).not.toBeNull();
    expect(build(scene)).toBeNull();
  }, 30_000);

  it('builds light and dark strips with housings and a latch in the DAN A4', async () => {
    const scene = await cableScene('dan-a4-h2o');
    const riser = build(scene)!;
    expectClear(scene, riser);
    const used = new Set(meshesOf(riser.group).map(mesh => mesh.material));
    for (const material of [materials.ribbonDark, materials.ribbonLight, materials.plastic]) expect(used).toContain(material);
    expect(RIBBON_STRIPS.some(strip => strip.light) && RIBBON_STRIPS.some(strip => !strip.light)).toBe(true);
    expect(riser.obstacles.length).toBeGreaterThan(2);
    // A flat ribbon: every point keeps the slot's width axis.
    expect(Math.abs(riser.layout.widthAxis.z)).toBeCloseTo(1, 3);
  }, 30_000);

  it.each(['lp-p8', 'ncase-m2-round'] as CaseId[])('reaches the vertical bracket in %s', async caseId => {
    const scene = await cableScene(caseId, { vertical: true });
    const riser = build(scene)!;
    expect(riser).not.toBeNull();
    expect(riser.layout.kind).toBe('vertical');
    expectClear(scene, riser);
  }, 30_000);

  it('draws nothing for a card seated in the board or on a rigid riser card', async () => {
    for (const caseId of ['lp-p8', 'jonsplus-z20', 'fractal-design-ridge'] as CaseId[]) {
      const scene = await cableScene(caseId);
      expect(detectRiserLayout({ context: scene.context, caseParts: scene.caseParts }), caseId).toBeNull();
    }
    const scene = await cableScene('formd-t1', { selection: { gpu: null } });
    expect(build(scene)).toBeNull();
  }, 30_000);
});
