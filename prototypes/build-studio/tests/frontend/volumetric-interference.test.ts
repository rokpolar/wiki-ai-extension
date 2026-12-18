import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { CATEGORY_SOCKET_PREFIX, RAD_SOCKET_PREFIX } from '../../src/engine/matingSystem';
import { getCaseDefinition } from '../../src/engine/caseRegistry';
import { DEFAULT_BUILD_SELECTION } from '../../src/engine/presets';
import { CASE_IDS, type PartCategory } from '../../src/engine/types';
import {
  analyzeVolumetricInterferences, buildInterferenceOverlayGroup, disposeInterferenceOverlay,
  type MountedVolumeEntry,
} from '../../src/engine/volumetricInterference';
import { mountBuild, type MountedBuild } from './datum-scene';

function categoryOf(socket: string): MountedVolumeEntry['category'] | null {
  if (socket.startsWith(RAD_SOCKET_PREFIX)) return 'aio_radiator';
  for (const [cat, prefix] of Object.entries(CATEGORY_SOCKET_PREFIX)) if (socket.startsWith(prefix)) return cat as PartCategory;
  return null;
}

function entriesOf(build: MountedBuild): MountedVolumeEntry[] {
  const out: MountedVolumeEntry[] = [];
  for (const [socketId, root] of build.mounted) {
    const category = categoryOf(socketId);
    if (category) out.push({ socketId, category, label: socketId, root });
  }
  return out;
}

/** Unshrunk assembled shell (mountBuild's own box is inset 6 mm for other tests). */
function shell(build: MountedBuild): THREE.Box3 {
  return build.caseBox.clone().expandByScalar(0.006);
}

function box(x: number, y: number, z: number, w: number, h: number, d: number, name = 'm'): THREE.Mesh {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), new THREE.MeshBasicMaterial());
  mesh.position.set(x, y, z);
  mesh.name = name;
  return mesh;
}
const entry = (socketId: string, category: MountedVolumeEntry['category'], mesh: THREE.Mesh): MountedVolumeEntry => {
  const root = new THREE.Group();
  root.add(mesh);
  return { socketId, category, label: socketId, root };
};

describe('synthetic', () => {
  it('detects GPU/PSU overlap with exact depth, box and severity', () => {
    const gpu = entry('socket_gpu_pcie', 'gpu', box(0, 0, 0, 0.1, 0.1, 0.1));
    const psu = entry('socket_psu_sfx', 'psu', box(0.094, 0, 0, 0.1, 0.1, 0.1)); // 6 mm in x
    const [item, ...rest] = analyzeVolumetricInterferences([gpu, psu]);
    expect(rest).toHaveLength(0);
    expect(item.penetrationMm).toBeCloseTo(6, 3);
    expect(item.severity).toBe('critical');
    expect(item.boxMin[0]).toBeCloseTo(0.044, 5);
    expect(item.boxMax[0]).toBeCloseTo(0.05, 5);
    expect(item.message).toContain('6.0mm 겹침');
  });

  it('warns for 3 mm overlap', () => {
    const gpu = entry('a', 'gpu', box(0, 0, 0, 0.1, 0.1, 0.1));
    const psu = entry('b', 'psu', box(0.097, 0, 0, 0.1, 0.1, 0.1));
    expect(analyzeVolumetricInterferences([gpu, psu])[0].severity).toBe('warn');
  });

  it('ignores mating pairs and sub-threshold touches', () => {
    const mobo = entry('m', 'mobo', box(0, 0, 0, 0.17, 0.01, 0.17));
    const ram = entry('r', 'ram', box(0, 0, 0, 0.02, 0.05, 0.1));
    const cooler = entry('c', 'cooler', box(0, 0.05, 0, 0.1, 0.1, 0.1));
    expect(analyzeVolumetricInterferences([mobo, ram])).toEqual([]);
    expect(analyzeVolumetricInterferences([mobo, cooler])).toEqual([]);
    const gpu = entry('g', 'gpu', box(0, 0, 0, 0.1, 0.1, 0.1));
    const psu = entry('p', 'psu', box(0.099, 0, 0, 0.1, 0.1, 0.1)); // 1 mm
    expect(analyzeVolumetricInterferences([gpu, psu])).toEqual([]);
  });

  it('ignores LED/cable/tube tokens without dropping normal words like cooled/sealed, and checks vertical GPU↔mobo and GPU↔RAM', () => {
    const gpu = entry('socket_gpu_vertical', 'gpu', box(0, 0, 0, 0.1, 0.1, 0.1, 'air_cooled_shroud'));
    const psuLed = entry('p', 'psu', box(0.05, 0, 0, 0.1, 0.1, 0.1, 'rgb_led_strip'));
    expect(analyzeVolumetricInterferences([gpu, psuLed])).toEqual([]);
    const psuSolid = entry('p2', 'psu', box(0.094, 0, 0, 0.1, 0.1, 0.1, 'sealed_housing'));
    expect(analyzeVolumetricInterferences([gpu, psuSolid])).toHaveLength(1);
    const mobo = entry('socket_mobo_itx', 'mobo', box(0.094, 0, 0, 0.1, 0.1, 0.1));
    expect(analyzeVolumetricInterferences([gpu, mobo])).toHaveLength(1);
    const ram = entry('socket_dimm_1', 'ram', box(0.094, 0, 0, 0.1, 0.1, 0.1));
    expect(analyzeVolumetricInterferences([gpu, ram])).toHaveLength(1);
    const l = new THREE.Group();
    l.add(box(0, 0, 0, 0.2, 0.01, 0.01), box(0.095, 0.1, 0, 0.01, 0.2, 0.01));
    const cooler = { socketId: 'c', category: 'cooler' as const, label: 'c', root: l };
    const ramClear = entry('r', 'ram', box(-0.05, 0.1, 0, 0.02, 0.02, 0.02)); // in the empty crook of the L
    expect(analyzeVolumetricInterferences([cooler, ramClear])).toEqual([]);
  });

  it('detects case protrusion', () => {
    const gpu = entry('g', 'gpu', box(0, 0, 0, 0.1, 0.1, 0.1));
    const caseBox = new THREE.Box3(new THREE.Vector3(-0.1, -0.1, -0.1), new THREE.Vector3(0.044, 0.1, 0.1));
    const [item] = analyzeVolumetricInterferences([gpu], caseBox);
    expect(item.kind).toBe('case-protrusion');
    expect(item.penetrationMm).toBeCloseTo(6, 3);
    expect(item.severity).toBe('critical');
    expect(item.boxMin[0]).toBeCloseTo(0.044, 5);
    expect(analyzeVolumetricInterferences([gpu], new THREE.Box3(new THREE.Vector3(-1, -1, -1), new THREE.Vector3(1, 1, 1)))).toEqual([]);
  });

  it('builds and disposes the overlay without leaks', () => {
    const gpu = entry('g', 'gpu', box(0, 0, 0, 0.1, 0.1, 0.1));
    const psu = entry('p', 'psu', box(0.094, 0, 0, 0.1, 0.1, 0.1));
    const group = buildInterferenceOverlayGroup(analyzeVolumetricInterferences([gpu, psu]));
    expect(group.children).toHaveLength(2);
    const disposables: THREE.EventDispatcher<{ dispose: object }>[] = [];
    group.traverse(n => {
      const o = n as THREE.Mesh;
      if (o.geometry) disposables.push(o.geometry);
      if (o.material) disposables.push(o.material as THREE.Material);
    });
    let count = 0;
    for (const d of disposables) d.addEventListener('dispose', () => count++);
    disposeInterferenceOverlay(group);
    expect(count).toBe(disposables.length);
    expect(group.children).toHaveLength(0);
  });
});

describe('real GLB', () => {
  it.each(CASE_IDS)('default build in %s has zero interferences', async id => {
    const build = await mountBuild(id, getCaseDefinition(id).defaultSelection);
    const found = analyzeVolumetricInterferences(entriesOf(build), shell(build));
    expect(found.map(f => f.message + ' ' + f.id)).toEqual([]);
  }, 60_000);

  it('detects a tall tower cooler protruding from FormD T1 at 3.25 slots', async () => {
    const build = await mountBuild('formd-t1', { ...DEFAULT_BUILD_SELECTION, cooler: 'pa120-mini' }, 3.25);
    const found = analyzeVolumetricInterferences(entriesOf(build), shell(build));
    expect(found.length).toBeGreaterThan(0);
    expect(found[0].penetrationMm).toBeGreaterThan(5);
    expect(found[0].severity).toBe('critical');
  }, 60_000);
});
