import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { CableCombGeometry, MolexHousingGeometry, mergeParts } from '../../src/engine/assembly/cableConnectors';
import { CABLE_STYLES, createCableMaterials, disposeUnusedCableMaterials } from '../../src/engine/assembly/cableStyles';
import { mulberry32, spanSag, STRAND_WANDER_M } from '../../src/engine/assembly/powerCables';
import { translateCableStyle } from '../../src/i18n';
import type { CableStyleId } from '../../src/engine/domain/types';

const size = (geometry: THREE.BufferGeometry) => {
  geometry.computeBoundingBox();
  return geometry.boundingBox!;
};

describe('Molex housings', () => {
  it.each([
    ['24-pin ATX', { width: .0525, height: .0115, depth: .014, columns: 12, pitch: .0042 }, 24],
    ['EPS 4+4', { width: .0186, height: .0115, depth: .014, columns: 4, pitch: .0042, splitAt: 2 }, 8],
    ['PCIe 6+2', { width: .0186, height: .0115, depth: .014, columns: 4, pitch: .0042, splitAt: 3 }, 8],
    ['12V-2x6', { width: .0215, height: .0115, depth: .014, columns: 6, pitch: .003, series: 'micro-fit' as const }, 12],
  ])('%s has one recessed chamber per pin inside its envelope', (_, options, pins) => {
    const housing = new MolexHousingGeometry(options);
    expect(housing.parameters.chambers).toBe(pins);
    const { min, max } = size(housing);
    expect(max.x - min.x).toBeLessThanOrEqual(options.width + 1e-9);
    expect(max.y - min.y).toBeLessThanOrEqual(options.height + 1e-9);
    expect(max.z - min.z).toBeLessThanOrEqual(options.depth + 1e-9);

    // Rays into the mating face at each pin must pass the front plane and land deeper inside.
    const mesh = new THREE.Mesh(housing, new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }));
    mesh.updateMatrixWorld(true);
    let recessed = 0;
    for (let c = 0; c < options.columns; c++) for (const row of [-.5, .5]) {
      const ray = new THREE.Raycaster(new THREE.Vector3((c - (options.columns - 1) / 2) * options.pitch, row * options.pitch, -1), new THREE.Vector3(0, 0, 1));
      const hit = ray.intersectObject(mesh)[0];
      if (hit && hit.point.z > min.z + .002) recessed++;
    }
    expect(recessed).toBe(pins);
  });

  it('splits the 4+4 housing with a visible gap and keeps the solid one closed', () => {
    const options = { width: .0186, height: .0115, depth: .014, columns: 4, pitch: .0042 };
    const crosses = (geometry: THREE.BufferGeometry) => {
      const mesh = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }));
      mesh.updateMatrixWorld(true);
      return new THREE.Raycaster(new THREE.Vector3(0, 0, -1), new THREE.Vector3(0, 0, 1)).intersectObject(mesh)[0]?.point.z ?? 1;
    };
    expect(crosses(new MolexHousingGeometry({ ...options, splitAt: 2 }))).toBeGreaterThan(crosses(new MolexHousingGeometry(options)));
  });
});

describe('combs', () => {
  it('has one slot per strand, wide enough for it, in a rounded bar', () => {
    const comb = new CableCombGeometry(12, 2, .0042, .00125, .0032, .0011);
    expect(comb.parameters.slots).toBe(24);
    const { min, max } = size(comb);
    expect(max.x - min.x).toBeCloseTo(comb.parameters.width, 5);
    const mesh = new THREE.Mesh(comb, new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }));
    mesh.updateMatrixWorld(true);
    const through = (x: number, y: number) => !new THREE.Raycaster(new THREE.Vector3(x, y, -1), new THREE.Vector3(0, 0, 1)).intersectObject(mesh).length;
    for (let c = 0; c < 12; c++) for (const row of [-.5, .5]) {
      const [x, y] = [(c - 5.5) * .0042, row * .0042];
      for (let a = 0; a < 8; a++) expect(through(x + .00124 * Math.cos(a * Math.PI / 4), y + .00124 * Math.sin(a * Math.PI / 4))).toBe(true);
    }
    // Rounded corners
    expect(through(max.x - .00005, max.y - .00005)).toBe(true);
  });
});

describe('styles and strand variation', () => {
  it('keeps the first three styles and adds silicone, silver and white', () => {
    expect(Object.keys(CABLE_STYLES)).toEqual(expect.arrayContaining([
      'carbon-black', 'black-vermilion', 'unsleeved-silicon', 'silver-plated', 'pure-white',
    ]));
    expect(Object.keys(CABLE_STYLES)).toHaveLength(6);
    for (const id of Object.keys(CABLE_STYLES) as CableStyleId[]) {
      expect(translateCableStyle(id, 'en')).not.toMatch(/[가-힣]/);
      const materials = createCableMaterials(id);
      expect(materials.accent === materials.sleeve).toBe(id !== 'black-vermilion');
    }
    expect(createCableMaterials('silver-plated').sleeve).toBeInstanceOf(THREE.MeshPhysicalMaterial);
    expect((createCableMaterials('silver-plated').sleeve as THREE.MeshPhysicalMaterial).transparent).toBe(false);
    expect((createCableMaterials('unsleeved-silicon').sleeve as THREE.MeshStandardMaterial).metalness).toBe(0);
    expect(CABLE_STYLES['unsleeved-silicon'].strandScale).toBeLessThan(CABLE_STYLES['silver-plated'].strandScale!);
  });

  it('frees only the materials that ended up unused', () => {
    const materials = createCableMaterials('carbon-black');
    const freed: string[] = [];
    for (const [name, material] of Object.entries(materials) as [string, THREE.Material][]) material.addEventListener('dispose', () => freed.push(name));
    disposeUnusedCableMaterials(materials, new THREE.Group().add(new THREE.Mesh(new THREE.BufferGeometry(), materials.sleeve)));
    expect(new Set(freed)).toEqual(new Set(['plastic', 'metal', 'lead', 'ribbonDark', 'ribbonLight']));
  });

  it('is deterministic, sub-millimetre, and sags more on longer spans', () => {
    const run = () => { const next = mulberry32(24); return Array.from({ length: 32 }, next); };
    expect(run()).toEqual(run());
    expect(new Set(run()).size).toBe(32);
    expect(STRAND_WANDER_M).toBeLessThan(.001);
    expect(spanSag(.03)).toBeLessThan(spanSag(.12));
    expect(spanSag(.12)).toBeLessThan(spanSag(.24));
    expect(spanSag(1)).toBeLessThan(.02);
  });

  it('merges indexed and non-indexed parts into one indexed geometry', () => {
    const merged = mergeParts([new THREE.BoxGeometry(), new THREE.BoxGeometry().toNonIndexed()]);
    expect(merged.index!.count).toBe(72);
    expect(merged.getAttribute('position').count).toBe(24 + 36);
  });
});
