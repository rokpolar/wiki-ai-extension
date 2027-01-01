import * as THREE from 'three';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { extractSocketFrames } from '../../src/engine/assembly/matingSystem';
import type { TrackedNode } from '../../src/engine/core/engineInternals';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import { DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';
import type { CaseId, StudioConfig } from '../../src/engine/domain/types';
import { computeDeskCaseOffset } from '../../src/engine/rendering/studioRooms';
import { cableScene, meshesOf } from './cable-scene';
import { createHeadlessStudioEngine } from './studioEngineFixture';

/** Headless engine around a real, fully mounted scene; cable code runs for real. */
async function liveEngine(caseId: CaseId, config: Partial<StudioConfig>) {
  const scene = await cableScene(caseId);
  const { caseRoot } = scene.context;
  const cableRoot = new THREE.Group();
  const aioTubeRoot = new THREE.Group();
  const roomRoot = new THREE.Group();
  const externalCableRoot = new THREE.Group();
  roomRoot.add(externalCableRoot);
  const shellBounds = new THREE.Box3();
  scene.caseParts.forEach(part => shellBounds.expandByObject(part));
  const size = shellBounds.getSize(new THREE.Vector3());
  const offset = computeDeskCaseOffset(size.x, size.z);
  roomRoot.position.set(-offset.x, shellBounds.min.y, -offset.z);
  const frames = extractSocketFrames(caseRoot);
  const sockets = new Map([...frames].map(([id, frame]) =>
    [id, { id, frame, anchor: scene.anchors.get(id)!, basePosition: frame.position.clone() }]));
  const caseNodes = scene.caseParts.map(object => ({
    kind: 'case', object, basePosition: object.position.clone(), travelMeters: new THREE.Vector3(), partGroup: 0,
    label: String(object.userData.label ?? object.name), userHidden: false, spineFactor: 0,
  }) as TrackedNode);
  const { engine } = createHeadlessStudioEngine({
    config: { caseId, cableDensity: 'full', preset: 'dark-gaming', ...config }, selection: scene.selection,
    caseRoot, cableRoot, aioTubeRoot, roomRoot, externalCableRoot, externalCableKey: '', shellBounds, feetBottomY: shellBounds.min.y,
    caseNodes, sockets, mountedHardware: scene.mounted, hardwarePending: 0, isolatedUuid: null, spineAnimating: false,
    aioTubesDirty: false, untrimmed: new Map(), riserSwaps: new Map(), cableRebuildTimer: null,
    markShadowDirty: vi.fn(), invalidate: vi.fn(), refreshSocketOverlay: vi.fn(), recomputeHardwareMetrics: vi.fn(),
  });
  const e = engine as unknown as Record<string, any>;
  e.caseDef = getCaseDefinition(caseId);
  e.epdmSleeveTex = new THREE.Texture(); // the real one needs a canvas
  e.motionController = undefined;
  e.interactiveController = undefined;
  return { engine, e, scene, cableRoot, externalCableRoot, frames };
}

afterEach(() => { vi.useRealTimers(); });

it('publishes final lengths, clears incomplete previews and restores stock values', async () => {
  const { engine, e, cableRoot } = await liveEngine('formd-t1', {
    cableDensity: 'essential', preset: 'white-studio', cableStudy: true, cableLengthsMm: { atx24: 40 },
  });
  const onPowerReport = vi.fn();
  e.callbacks = { ...e.callbacks, onPowerReport };
  e.rebuildPowerCables();
  expect(onPowerReport).toHaveBeenLastCalledWith(expect.arrayContaining([
    expect.objectContaining({ connector: 'atx24', targetMm: 40, status: 'overrun' }),
  ]));
  expect(onPowerReport.mock.lastCall![0]).toEqual(cableRoot.children[0].userData.powerReport);
  e.hardwarePending = 1;
  e.rebuildPowerCables();
  expect(onPowerReport).toHaveBeenLastCalledWith(null);
  e.hardwarePending = 0;
  engine.updateConfig({ cableLengthsMm: {} });
  expect(onPowerReport).toHaveBeenLastCalledWith(expect.arrayContaining([
    expect.objectContaining({ connector: 'atx24', targetMm: 300, status: 'matched' }),
  ]));
  engine.updateConfig({ cableDensity: 'off' });
  expect(onPowerReport).toHaveBeenLastCalledWith(null);
}, 40_000);

describe('fan rail changes', () => {
  const fanSocket = 'socket_fan_top_1';
  const leadGap = (cableRoot: THREE.Group, fan: THREE.Object3D) => {
    const start = cableRoot.children[0].userData.terminals.aux_fan_top_1[0] as THREE.Vector3;
    fan.updateWorldMatrix(true, true);
    return new THREE.Box3().setFromObject(fan, true).distanceToPoint(start);
  };

  it.each([
    ['the global offset', (mm: number) => ({ fanRailOffsetMm: mm })],
    ['a per-slot offset', (mm: number) => ({ fanSlots: { [fanSocket]: { railOffsetMm: mm } } })],
  ])('fan leads follow %s', async (_, patch) => {
    const { engine, e, scene, cableRoot } = await liveEngine('ncase-m2-round', { preset: 'white-studio' });
    const { mountOptions } = DEFAULT_STUDIO_CONFIG;
    vi.useFakeTimers();
    e.rebuildPowerCables();
    const fan = scene.mounted.get(fanSocket)!.group;
    const before = fan.getWorldPosition(new THREE.Vector3());
    const oldStart = cableRoot.children[0].userData.terminals.aux_fan_top_1[0].clone() as THREE.Vector3;
    expect(leadGap(cableRoot, fan)).toBeLessThan(.004);

    const rebuilt = vi.spyOn(e as { rebuildPowerCables(): void }, 'rebuildPowerCables');
    // A dragged slider: many steps, one re-route.
    for (const mm of [5, 10, 15]) engine.updateConfig({ mountOptions: { ...mountOptions, ...patch(mm) } });
    expect(rebuilt).not.toHaveBeenCalled();
    vi.runAllTimers();
    expect(rebuilt).toHaveBeenCalledTimes(1);

    const moved = fan.getWorldPosition(new THREE.Vector3()).sub(before);
    expect(moved.length()).toBeCloseTo(.015, 4);
    const start = cableRoot.children[0].userData.terminals.aux_fan_top_1[0] as THREE.Vector3;
    expect(leadGap(cableRoot, fan)).toBeLessThan(.004);
    expect(start.clone().sub(oldStart).distanceTo(moved)).toBeLessThan(.0005);
  }, 30_000);

  it('drops a pending re-route when the case goes away', async () => {
    vi.useFakeTimers();
    const { engine } = createHeadlessStudioEngine({
      cableRebuildTimer: null, riserSwaps: new Map(), untrimmed: new Map(), caseBatches: [], caseNodes: [], caseMaterials: null,
      invalidate: vi.fn(), markShadowDirty: vi.fn(), refreshSocketOverlay: vi.fn(), rebuildPowerCables: vi.fn(),
    });
    const e = engine as unknown as Record<string, any>;
    e.scheduleCableRebuild();
    e.clearCaseNodes();
    vi.runAllTimers();
    expect(e.rebuildPowerCables).not.toHaveBeenCalled();
  });
});

describe('modelled-in riser of the DAN A4-H2O', () => {
  it('gives way to the routed riser and comes back, keeping the spine and standoffs', async () => {
    const { engine, e, scene } = await liveEngine('dan-a4-h2o', { cableDensity: 'essential', preset: 'white-studio' });
    const spine = scene.caseParts.find(part => /riser/i.test(part.name))!;
    const mesh = (suffix: string) => meshesOf(spine).find(m => m.name.endsWith(suffix))!;
    const [coal, gold, pcb, plastic] = ['coal', 'gold', 'pcb', 'plastic'].map(mesh);
    const authored = gold.geometry;
    const state = () => [coal.visible, gold.visible, gold.geometry === authored, pcb.visible, plastic.visible];
    const original = [true, true, true, true, true];
    const swapped = [true, true, false, false, false];
    expect(state()).toEqual(original);

    e.rebuildPowerCables();
    expect(state()).toEqual(swapped);
    // Four standoffs stay, the riser's contact strip goes.
    expect(gold.geometry.index!.count).toBeLessThan(authored.index!.count);
    expect(gold.geometry.index!.count).toBeGreaterThan(authored.index!.count / 2);
    // The trimmed copy is cached for the model's lifetime, so hiding the cables must not free it.
    const trimmed = gold.geometry;
    const freed = vi.fn();
    trimmed.addEventListener('dispose', freed);

    e.currentExplode = .4;
    e.syncCableVisibility();
    expect(state()).toEqual(original);
    e.currentExplode = 0;
    e.syncCableVisibility();
    expect(state()).toEqual(swapped);
    engine.updateConfig({ cableDensity: 'off' });
    expect(state()).toEqual(original);
    engine.updateConfig({ cableDensity: 'essential' });
    expect(gold.geometry).toBe(trimmed);
    e.dropRiserSwaps();
    expect(state()).toEqual(original);
    expect(spine.visible).toBe(true);
    expect(freed).not.toHaveBeenCalled();
    authored.dispose();
    expect(freed).toHaveBeenCalledOnce();
  }, 30_000);
});

describe('desk cable resources', () => {
  async function withDeskCables() {
    const live = await liveEngine('lp-p8', {});
    live.e.rebuildPowerCables();
    const meshes = meshesOf(live.externalCableRoot);
    expect(meshes).toHaveLength(3);
    const freed = vi.fn();
    for (const mesh of meshes) {
      mesh.geometry.addEventListener('dispose', freed);
      (mesh.material as THREE.Material).addEventListener('dispose', freed);
    }
    return { ...live, freed };
  }

  it.each([
    ['cables off', { cableDensity: 'off' }], ['the legacy switch', { showPowerCables: false }], ['essential', { cableDensity: 'essential' }],
  ] as [string, Partial<StudioConfig>][])('frees geometry and materials with %s', async (_, patch) => {
    const { engine, externalCableRoot, freed } = await withDeskCables();
    engine.updateConfig(patch);
    expect(externalCableRoot.children).toHaveLength(0);
    expect(freed).toHaveBeenCalledTimes(6);
    engine.updateConfig({ cableDensity: 'full' });
    expect(meshesOf(externalCableRoot)).toHaveLength(3);
  }, 30_000);

  it('only hides them while exploded, and frees them with the build', async () => {
    const { e, externalCableRoot, freed } = await withDeskCables();
    e.currentExplode = .5;
    e.syncCableVisibility();
    expect(externalCableRoot.visible).toBe(false);
    expect(freed).not.toHaveBeenCalled();
    e.currentExplode = 0;
    e.syncCableVisibility();
    expect(externalCableRoot.visible).toBe(true);
    expect(freed).not.toHaveBeenCalled();
    // Cleared while hidden: nothing may linger until they are shown again.
    e.currentExplode = .5;
    e.syncCableVisibility();
    e.mountedHardware = new Map();
    e.rebuildPowerCables();
    expect(externalCableRoot.children).toHaveLength(0);
    expect(freed).toHaveBeenCalledTimes(6);
  }, 30_000);
});
