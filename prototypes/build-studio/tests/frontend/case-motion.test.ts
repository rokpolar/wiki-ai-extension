import { Group } from 'three';
import { afterEach, expect, it } from 'vitest';
import { adoptCaseNodes } from '../../src/engine/assembly/caseLoader';
import { normalizeCaseMotion } from '../../src/engine/domain/caseMotion.mjs';
import { getCaseDefinition, syncApprovedCases } from '../../src/engine/domain/caseRegistry';
import { poseCaseNodes } from '../../src/engine/simulation/explodeAnimator';
import { isRemovableCasePanel } from '../../src/engine/simulation/panelInteraction';
import { loadModel } from './datum-scene';

const base = getCaseDefinition('mcprue-apollo-s-v5');
const id = 'mcprue-apollo-se-air';
function register() {
  syncApprovedCases([{
    id, name: 'MCPRUE Apollo SE Air', brand: 'MCPRUE', layout: 'direct', subtitle: '15.6L',
    dimensionsMm: [171.8, 357.6, 252.7], volumeL: 15.6, maxGpuLengthMm: 330, maxGpuSlots: 0,
    maxCoolerHeightMm: 148, supportedPsuFormFactors: ['SFX'], supportedCategories: ['mobo'],
    glbUrl: '/models/MCPRUE-Apollo-SE-Air.glb', finishes: base.finishes, defaultFinish: 'obsidian',
    defaultSelection: base.defaultSelection,
  }]);
  return getCaseDefinition(id);
}
afterEach(() => syncApprovedCases([]));

it.each([['SE Air', 85, 90], ['S v5', 95, 100]] as const)(
  'opens and closes both Apollo %s panels and restores all exploded groups', async (name, front, lid) => {
    const source = name === 'SE Air' ? register() : base;
    const { nodes, caseDef } = adoptCaseNodes(await loadModel(source.glbUrl), source, new Group());
    const pose = (sideOpen: number, explode: number) =>
      poseCaseNodes(nodes, caseDef, { sideOpen, explode, spineDeltaX: 0 }, null);
    const offset = (group: number) => {
      const node = nodes.find(n => n.partGroup === group)!;
      return node.object.position.clone().sub(node.basePosition).multiplyScalar(1000).toArray().map(Math.round);
    };
    expect(caseDef.sidePanelGroups).toHaveLength(2);
    pose(.5, 0);
    expect(offset(2)[0]).toBeGreaterThan(0);
    expect(offset(3)[0]).toBeLessThan(0);
    pose(1, 0);
    expect(nodes.filter(n => !n.object.visible).map(n => n.partGroup).sort()).toEqual([2, 3]);
    pose(0, 0);
    expect(nodes.every(n => n.object.visible && n.object.position.equals(n.basePosition))).toBe(true);
    pose(0, 1);
    expect(offset(1)).toEqual([0, 0, front]);
    expect(offset(7)).toEqual([0, 0, -65]);
    expect(offset(4)).toEqual([0, lid, 0]);
    expect(offset(8)).toEqual([0, 0, 0]);
    expect(isRemovableCasePanel(nodes.find(n => n.partGroup === 1)!, caseDef)).toBe(true);
    pose(0, 0);
    expect(nodes.every(n => n.object.visible && n.object.position.equals(n.basePosition))).toBe(true);
  });

it('supports nested legacy panels with arbitrary group numbers without leaking across revisions', () => {
  const def = register();
  const scene = new Group(), wrapper = new Group();
  scene.add(wrapper);
  for (const [part, label, travel] of [[31, 'Side', [-105, 0, 0]], [12, 'Side', [105, 0, 0]],
    [2, 'PSU mount', [55, 0, 0]], [8, 'Front', [0, 0, 90]], [9, 'Rear', [0, 75, 0]]]) {
    const partNode = new Group();
    partNode.userData = { part, label, travel };
    wrapper.add(partNode);
  }
  const { caseDef, nodes } = adoptCaseNodes(scene, def, new Group());
  expect(caseDef.sidePanelGroups).toEqual([{ group: 31, dirX: -1 }, { group: 12, dirX: 1 }]);
  expect(def.sidePanelGroups).toEqual([]);
  expect(nodes.find(n => n.partGroup === 8)!.travelMeters.z).toBeCloseTo(.09);
  expect(nodes.find(n => n.partGroup === 9)!.travelMeters.z).toBeCloseTo(-.075);
});

it('converts explicit Y-up motion exactly once and ignores malformed vectors', () => {
  const data = normalizeCaseMotion({ travelSpace: 'gltf', travel: [2, 3, 4] });
  expect(data?.travel).toEqual([2, -4, 3]);
  expect(normalizeCaseMotion(data!)).toEqual(data);
  expect(normalizeCaseMotion({ travel: [0, NaN, 4] })).toBeNull();
});

it('honors explicit panel groups on replacements of seeded cases', () => {
  const scene = new Group();
  for (const [part, role, x] of [[21, 'left', -100], [22, 'right', 100]] as const) {
    const obj = new Group();
    obj.userData = { part, panelRole: role, label: role, travelSpace: 'gltf', travel: [x, 0, 0] };
    scene.add(obj);
  }
  const { caseDef } = adoptCaseNodes(scene, base, new Group());
  expect(caseDef.sidePanelGroups.map(p => p.group)).toEqual([21, 22]);
  expect(base.sidePanelGroups.map(p => p.group)).toEqual([2, 3]);
});
