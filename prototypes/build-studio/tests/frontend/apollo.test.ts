import { expect, it } from 'vitest';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import { parseInitialStateFromUrl } from '../../src/utils/studioConfig';
import { mountBuild, worldBoxMm } from './datum-scene';

const id = 'mcprue-apollo-s-v5';
const apollo = getCaseDefinition(id);

it('opens the Apollo in both finishes and mounts its inverted ITX build', async () => {
  for (const finish of ['obsidian', 'silver']) {
    const { config } = parseInitialStateFromUrl('?case=' + id + '&finish=' + finish, () => false);
    expect([config.caseId, config.caseFinish]).toEqual([id, finish]);
  }
  const { byCategory, unmounted, caseRoot } = await mountBuild(id, apollo.defaultSelection);
  expect(unmounted).toEqual([]);
  for (const { group, dirX } of apollo.sidePanelGroups) {
    const panel = caseRoot.children.find(node => node.userData.part === group)!;
    expect(Math.sign(worldBoxMm(panel).min.x)).toBe(dirX);
  }
  const bounds = (part: string) => worldBoxMm(byCategory.get(part)!);
  expect(bounds('gpu').min.y).toBeGreaterThan(bounds('psu').max.y);
  expect(bounds('gpu').min.y).toBeGreaterThan(bounds('cooler').max.y);
  expect(bounds('psu').min.z).toBeGreaterThan(bounds('mobo').max.z);
});
