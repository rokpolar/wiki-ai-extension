import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import {
  buildExternalDeskCables, externalRunFits, findAcInlet, findDisplayOutput, type ExternalCableInput, type ExternalRoute,
} from '../../src/engine/assembly/externalDeskCables';
import { caseLocalGeometryBounds } from '../../src/engine/assembly/cableRouter3D';
import { computeDeskCaseOffset } from '../../src/engine/rendering/studioRooms';
import type { CaseId, StudioPresetId } from '../../src/engine/domain/types';
import { assemble, cableScene, loadDeskProps, meshesOf } from './cable-scene';

async function onDesk(caseId: CaseId, preset: StudioPresetId) {
  const scene = await cableScene(caseId);
  const shell = new THREE.Box3();
  for (const part of scene.caseParts) shell.union(caseLocalGeometryBounds(part, new THREE.Matrix4()));
  const size = shell.getSize(new THREE.Vector3());
  const { x, z } = computeDeskCaseOffset(size.x, size.z);
  const deskRoot = new THREE.Group();
  deskRoot.position.set(-x, shell.min.y, -z);
  const input: ExternalCableInput = {
    preset, caseId, deskRoot, caseRoot: scene.context.caseRoot, caseParts: scene.caseParts,
    psu: scene.context.mountedHardware.get('psu'), gpu: scene.context.mountedHardware.get('gpu'),
  };
  return { scene, input, shell: shell.translate(deskRoot.position.clone().negate()) };
}

const CASES: CaseId[] = ['formd-t1', 'dan-a4-h2o', 'lp-p8', 'ncase-m2-round', 'jonsplus-z20', 'fractal-design-meshify-2', 'fractal-design-ridge'];

describe('desk cables', () => {
  it.each(CASES.flatMap(id => (['dark-gaming', 'daylight-desk'] as const).map(preset => [id, preset] as const)))(
    '%s on %s: AC cord and display cable reach the desk opening without touching anything', async (caseId, preset) => {
      const { input, shell } = await onDesk(caseId, preset);
      const root = buildExternalDeskCables(input)!;
      const routes = root.userData.routes as ExternalRoute[];
      expect(routes.map(r => r.name)).toEqual(['external_ac_cord', 'external_display_cable']);
      expect(root.children.length).toBeLessThanOrEqual(3);

      const [ac, video] = routes;
      const plugged = (route: ExternalRoute, target: THREE.Vector3) => {
        const start = route.runs[0].getPointAt(0);
        expect(Math.hypot(start.x - target.x, start.y - target.y)).toBeLessThan(.001);
        expect(target.z - start.z).toBeCloseTo(.032, 3);
      };
      plugged(ac, findAcInlet(input)!.position);
      plugged(video, findDisplayOutput(input)!);
      // The second run of the display cable ends on the back of the monitor.
      expect(video.runs).toHaveLength(2);
      expect(video.runs[1].getPointAt(0).y).toBeGreaterThan(.15);
      for (const { runs } of routes) for (const run of runs) expect(run.getPointAt(1).y).toBeLessThan(-.08);

      const all = routes.flatMap(route => route.runs.map(run => ({ run, radius: route.radius })));
      for (const item of all) expect(externalRunFits(item.run, item.radius, preset, shell, all.filter(o => o !== item))).toBe(true);
    }, 30_000);

  it('clears the real desk and monitor models, not just their keep-out boxes', async () => {
    const { input } = await onDesk('formd-t1', 'daylight-desk');
    const props = await loadDeskProps('daylight-desk');
    const jackets = buildExternalDeskCables(input)!.getObjectByName('external_jackets') as THREE.Mesh;
    const { array } = jackets.geometry.getAttribute('position');
    const point = new THREE.Vector3();
    const boxes: THREE.Box3[] = [];
    props.traverse(node => { if (node instanceof THREE.Mesh) boxes.push(new THREE.Box3().setFromObject(node, true)); });
    const hits = new Set<number>();
    for (let i = 0; i < array.length; i += 3) {
      point.fromArray(array, i);
      boxes.forEach((box, k) => { if (box.containsPoint(point)) hits.add(k); });
    }
    expect([...hits]).toEqual([]);
  }, 30_000);

  it('exists only on the two desk presets', async () => {
    const { input } = await onDesk('lp-p8', 'dark-gaming');
    expect(buildExternalDeskCables({ ...input, preset: 'white-studio' })).toBeNull();
    expect(buildExternalDeskCables({ ...input, gpu: undefined })!.userData.routes).toHaveLength(1);
  }, 30_000);

  it('draws no AC cord without a power supply, with or without an inlet in the chassis', async () => {
    // Meshify 2 has no inlet of its own; the FormD T1 brings a modelled pass-through.
    for (const caseId of ['fractal-design-meshify-2', 'formd-t1'] as CaseId[]) {
      const { input } = await onDesk(caseId, 'dark-gaming');
      expect(findAcInlet(input), caseId).toMatchObject({ bezel: caseId !== 'formd-t1' });
      const withoutPsu = { ...input, psu: undefined };
      expect(findAcInlet(withoutPsu), caseId).toBeNull();
      expect(buildExternalDeskCables(withoutPsu)!.userData.routes.map((r: ExternalRoute) => r.name)).toEqual(['external_display_cable']);
      expect(buildExternalDeskCables({ ...withoutPsu, gpu: undefined }), caseId).toBeNull();
    }
  }, 30_000);

  it('keeps everything together at ten draw calls or fewer', async () => {
    for (const caseId of ['dan-a4-h2o', 'formd-t1'] as CaseId[]) {
      const { scene, input } = await onDesk(caseId, 'dark-gaming');
      const internal = meshesOf(assemble(scene, 'full', 'black-vermilion')).length;
      const external = meshesOf(buildExternalDeskCables(input)!).length;
      expect(internal + external, caseId).toBeLessThanOrEqual(10);
    }
  }, 40_000);
});
