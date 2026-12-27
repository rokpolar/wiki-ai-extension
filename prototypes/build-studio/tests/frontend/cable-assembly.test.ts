import * as THREE from 'three';
import { describe, expect, it, vi } from 'vitest';
import { mergeByMaterial } from '../../src/engine/assembly/cableAssembly';
import { collectCableObstacles, renderedRouteFits, type CableRoute } from '../../src/engine/assembly/cableRouter3D';
import { CABLE_STYLES } from '../../src/engine/assembly/cableStyles';
import { MolexHousingGeometry } from '../../src/engine/assembly/cableConnectors';
import { buildPowerCables, resolveCablePorts } from '../../src/engine/assembly/powerCables';
import type { CableStyleId, CaseId } from '../../src/engine/domain/types';
import { assemble, cableScene, meshesOf } from './cable-scene';

/** Internal cables may use seven materials; the desk cables add three more. */
const INTERNAL_DRAWS = 7;

describe('EPS 8-pin', () => {
  it.each(['lp-p8', 'formd-t1', 'fractal-design-ridge'] as CaseId[])('runs from the board header to the PSU in %s, only at full', async caseId => {
    const { context, selection } = await cableScene(caseId);
    const build = (density: 'essential' | 'full') => buildPowerCables(selection, 'carbon-black', undefined, undefined, 0, context, density);
    expect(build('essential').children.map(c => c.name)).not.toContain('cable_eps_8pin');
    const root = build('full');
    const eps = root.children.find(c => c.name === 'cable_eps_8pin')!;
    expect(eps).toBeDefined();
    const route = eps.userData.route as CableRoute;
    const { board, psu } = resolveCablePorts(context).eps!;
    const ends = route.ports.map(port => port.position);
    expect(Math.min(...ends.map(p => p.distanceTo(board!.position)))).toBeLessThan(.03);
    expect(Math.min(...psu.flatMap(q => ends.map(p => p.distanceTo(q.position))))).toBeLessThan(.03);
    const housings = meshesOf(eps).filter(m => m.geometry instanceof MolexHousingGeometry)
      .map(m => (m.geometry as MolexHousingGeometry).parameters);
    expect(housings).toHaveLength(2);
    for (const p of housings) expect(p).toMatchObject({ columns: 4, rows: 2, chambers: 8, splitAt: 2 });
    expect(renderedRouteFits(eps, route, context.caseBox, collectCableObstacles(context), [])).toBe(true);
  }, 30_000);

  it('is left out when the board model buries the header in its I/O shroud', async () => {
    const { context, selection } = await cableScene('fractal-design-meshify-2');
    const root = buildPowerCables(selection, 'carbon-black', undefined, undefined, 0, context, 'full');
    expect(root.children.map(c => c.name)).toEqual(['cable_atx_24pin', 'cable_gpu_12v2x6']);
  }, 30_000);
});

describe('merged assembly', () => {
  it('stays within the draw-call budget with every cable type present', async () => {
    const scene = await cableScene('dan-a4-h2o');
    const root = assemble(scene, 'full', 'black-vermilion');
    expect(root.userData.leads).toEqual(expect.arrayContaining([
      'cable_pcie_riser', 'cable_atx_24pin', 'cable_gpu_12v2x6', 'cable_eps_8pin', 'aux_pump_lead',
    ]));
    const meshes = meshesOf(root);
    expect(meshes.length).toBe(INTERNAL_DRAWS);
    expect(new Set(meshes.map(m => m.material)).size).toBe(meshes.length);
    for (const mesh of meshes) {
      expect(mesh.castShadow && mesh.receiveShadow).toBe(true);
      expect(mesh.geometry.index).not.toBeNull();
      const { array } = mesh.geometry.getAttribute('position');
      expect(array.every(Number.isFinite)).toBe(true);
    }
  }, 30_000);

  it('grows with the density', async () => {
    const scene = await cableScene('formd-t1');
    expect(assemble(scene, 'off').children).toHaveLength(0);
    const essential = assemble(scene, 'essential').userData.leads as string[];
    expect(essential).toEqual(['cable_pcie_riser', 'cable_atx_24pin', 'cable_gpu_12v2x6']);
    const full = assemble(scene, 'full').userData;
    expect(full.leads).toEqual(expect.arrayContaining([...essential, 'cable_eps_8pin', 'aux_fan_top_1', 'aux_fan_top_2', 'aux_front_panel']));
    expect(full.swaps.size).toBeGreaterThan(0);
    // While parts stream in only the main power leads follow.
    const preview = assemble(scene, 'full', 'carbon-black', true).userData;
    expect(preview.leads).toEqual(['cable_atx_24pin', 'cable_gpu_12v2x6']);
    expect(preview.swaps.size).toBe(0);
  }, 40_000);

  it('routes the same leads in every style', async () => {
    const scene = await cableScene('lp-p8', { selection: { gpu: 'msi-rtx-5080-inspire-3x-oc' } });
    for (const style of Object.keys(CABLE_STYLES) as CableStyleId[]) {
      const root = assemble(scene, 'essential', style);
      expect(root.userData.leads, style).toEqual(['cable_atx_24pin', 'cable_gpu_12v2x6']);
      expect(root.children.length).toBeLessThanOrEqual(INTERNAL_DRAWS);
    }
  }, 40_000);

  it('bakes transforms and frees the source geometry', () => {
    const material = new THREE.MeshStandardMaterial();
    const parts = [1, 2, 3].map(x => {
      const mesh = new THREE.Mesh(new THREE.BoxGeometry(.1, .1, .1), material);
      mesh.position.x = x;
      return mesh;
    });
    const disposed = vi.fn();
    parts.forEach(mesh => mesh.geometry.addEventListener('dispose', disposed));
    const target = new THREE.Group();
    mergeByMaterial(new THREE.Group().add(...parts), target);
    expect(target.children).toHaveLength(1);
    expect(disposed).toHaveBeenCalledTimes(3);
    const box = new THREE.Box3().setFromObject(target);
    expect([box.min.x, box.max.x]).toEqual([expect.closeTo(.95, 5), expect.closeTo(3.05, 5)]);
  });
});
