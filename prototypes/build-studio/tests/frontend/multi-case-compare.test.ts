// @vitest-environment jsdom
import { act, createElement } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it, vi } from 'vitest';
import { Box3, Group, Vector3, type Mesh } from 'three';
import { CaseCompareBar } from '../../src/components/CaseCompareBar';
import { createHeadlessStudioEngine } from './studioEngineFixture';
import { evaluateCompatibility } from '../../src/engine/domain/hardwareCatalog';
import { getCaseDefinition, getCaseDefaultSpineMode } from '../../src/engine/domain/caseRegistry';
import {
  addSlot, compareIds, compareSize, dimensions, layoutCases, makeSlot, parseCompare, removeSlot, replaceSlotCase,
} from '../../src/engine/domain/multiCaseCompare';

describe('case comparison', () => {
  it.each([2,3,4])('centers %i cases with a common front and floor', count => {
    const row = layoutCases(compareIds.slice(0,count));
    expect(row).toHaveLength(count);
    expect(row[0].x - row[0].w/2).toBe(-(row[count-1].x + row[count-1].w/2));
    row.forEach(({x,y,z,d,w},i) => {
      expect(y).toBe(0);
      expect(z+d/2).toBe(row[0].z+row[0].d/2);
      if (i) expect(x-w/2-row[i-1].x-row[i-1].w/2).toBe(90);
    });
  });

  it('uses W/D/H and computes signed envelope deltas before rounding', () => {
    expect(dimensions('dan-a4-h2o')).toEqual([140,326,244]);
    const size = compareSize('formd-t1','lp-p8');
    expect(size.diff).toEqual([-35,5,-42]);
    expect(size.volume).toBeCloseTo(9.9495,4);
    expect(size.delta).toBeCloseTo(-4.7487,4);
    expect(size.percent).toBeCloseTo(-32.31,2);
    expect(compareSize('lp-p8','formd-t1').delta).toBe(-size.delta);
    expect(compareSize('lp-p8','lp-p8').percent).toBe(0);
  });

  it('clones nested settings, replaces a case independently and enforces limits', () => {
    const first = makeSlot('formd-t1');
    const original = structuredClone(first);
    const pair = addSlot([first], 0);
    pair[1].selection.gpu = null;
    pair[1].mountOptions.psuFlip = !first.mountOptions.psuFlip;
    pair[1].spineSlotMode = 2;
    expect(first).toEqual(original);
    pair[1] = makeSlot('lp-p8');
    expect(removeSlot(pair,0)).toBe(pair);
    const full = addSlot(addSlot(pair));
    expect(full.map(s => s.caseId)).toEqual(['formd-t1','lp-p8','ncase-m2-round','dan-a4-h2o']);
    expect(addSlot(full)).toBe(full);
    expect(removeSlot(full,1)).toEqual([first,full[2],full[3]]);
  });

  it('accepts valid ordered IDs and same-case builds, discards invalid IDs and caps at four', () => {
    expect(parseCompare('?compare=lp-p8%2Cformd-t1')).toEqual(compareIds.slice(0,2));
    expect(parseCompare('?compare=bad,lp-p8,lp-p8')).toEqual(['lp-p8','lp-p8']);
    expect(parseCompare('?compare='+compareIds.join(',')+',lp-p8')).toEqual(compareIds.slice(0, 4));
    expect(compareIds).toHaveLength(14);
    expect(parseCompare("?compare=jonsplus-z20,deepcool-ch170")).toEqual(["jonsplus-z20", "deepcool-ch170"]);
    for (const query of ['', '?compare=', '?compare=lp-p8,unknown']) expect(parseCompare(query)).toEqual([]);
  });

  it('lets the user pick specific cases to add, swap inline, duplicate, toggle details, remove and close', () => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
    const host = document.createElement('div');
    const root = createRoot(host);
    const addCase = vi.fn(), duplicate = vi.fn(), changeCase = vi.fn(), focus = vi.fn(), remove = vi.fn(), close = vi.fn();
    try {
      // 1-slot entry automatically opens the case picker so no random case is forced
      act(() => root.render(createElement(CaseCompareBar, {
        slots: [makeSlot('lp-p8')], active: 0, catalog: [],
        warnings: () => [], focus, addCase, duplicate, changeCase, remove, close,
      })));
      expect(host.querySelector('.compare-picker')).not.toBeNull();
      const meshifyBtn = [...host.querySelectorAll<HTMLButtonElement>('.compare-choice-btn')]
        .find(b => b.textContent?.includes('Meshify 2'));
      expect(meshifyBtn).toBeDefined();
      act(() => meshifyBtn!.click());
      expect(addCase).toHaveBeenCalledWith('fractal-design-meshify-2');

      // 3-slot active comparison view
      act(() => root.render(createElement(CaseCompareBar, {
        slots: compareIds.slice(0, 3).map(makeSlot), active: 1, catalog: [],
        warnings: () => ['warning'], focus, addCase, duplicate, changeCase, remove, close,
      })));
      const click = (selector: string) => act(() => host.querySelector<HTMLButtonElement>(selector)!.click());
      expect(host.querySelector('.editing')?.textContent).toContain('-4.75L');
      expect(host.querySelector('.editing')?.textContent).toContain('⚠ 1');
      click('.compare-card .compare-slot-badge');
      click('.editing .compare-remove-btn');
      expect(focus).toHaveBeenCalledWith(0);
      expect(remove).toHaveBeenCalledWith(1);

      // Inline case switch
      const select = host.querySelectorAll<HTMLSelectElement>('.compare-case-select')[1];
      act(() => {
        select.value = 'fractal-design-north';
        select.dispatchEvent(new Event('change', { bubbles: true }));
      });
      expect(changeCase).toHaveBeenCalledWith(1, 'fractal-design-north');

      // Open picker to duplicate active build
      click('.compare-add-card');
      click('.compare-clone-btn');
      expect(duplicate).toHaveBeenCalledOnce();

      // Expand details & close
      expect(host.querySelector('.compare-card-details')).toBeNull();
      click('.compare-bar-actions .compare-util-btn:first-child');
      expect(host.textContent).toContain('호환성 경고 1건');
      click('.compare-bar-actions .compare-util-btn:last-child');
      expect(close).toHaveBeenCalledOnce();

      // Pure helper checks for replaceSlotCase and removeSlot(..., 1)
      const swapped = replaceSlotCase([makeSlot('lp-p8'), makeSlot('formd-t1')], 1, 'fractal-design-north');
      expect(swapped[1].caseId).toBe('fractal-design-north');
      expect(removeSlot(swapped, 1, 1)).toHaveLength(1);
    } finally {
      act(() => root.unmount());
      vi.unstubAllGlobals();
    }
  });

  it('positions actual Three groups, remounts only edited hardware and disposes peers on exit', () => {
    const slots = compareIds.slice(0,2).map(makeSlot);
    const unitState = (slot: typeof slots[number]) => ({
      config: {...slot, explodeAmount: 0}, requestedCaseId: slot.caseId,
      caseRoot: new Group(), contactShadowMesh: new Group() as unknown as Mesh,
      shellBounds: new Box3(new Vector3(-.08,-.006,-.16), new Vector3(.08,.26,.17)),
      selection: {...slot.selection}, setBuildSelection: vi.fn(), updateConfig: vi.fn(), dispose: vi.fn(),
    });
    const hostState = { ...unitState(slots[0]), roomRoot: new Group(), feetBottomY: -.006,
      invalidate: vi.fn(), markShadowDirty: vi.fn(), updateOrbitDistanceLimits: vi.fn(), setCameraAngle: vi.fn() };
    const { engine, comparison } = createHeadlessStudioEngine(hostState);
    const peerState = unitState(slots[1]);
    const peer = { ...peerState, getMountWarnings: () => [], loadCaseById: vi.fn(async () => {}),
      animateBuild: () => false };
    comparison.setPeersForTest([peer]);
    const frameComparison = vi.spyOn(comparison, 'frameComparison').mockImplementation(() => {});
    const host = { ...hostState, syncComparison: engine.syncComparison.bind(engine), frameComparison };
    expect(Object.hasOwn(slots[1], 'customFinish')).toBe(true);
    expect(slots[1].customFinish).toBeUndefined();
    slots[1].selection.gpu = null;
    host.syncComparison(slots, vi.fn(), vi.fn());
    expect(peer.updateConfig).toHaveBeenCalledWith(expect.objectContaining({ customFinish: undefined }));
    expect(peer.caseRoot.position.x-host.caseRoot.position.x).toBeCloseTo(.2425);
    expect(peer.caseRoot.position.y).toBe(.006);
    expect(peer.caseRoot.position.z).toBeCloseTo(host.caseRoot.position.z);
    expect(host.setBuildSelection).not.toHaveBeenCalled();
    expect(peer.setBuildSelection).toHaveBeenCalledWith(slots[1].selection);
    expect(host.frameComparison).toHaveBeenCalled();
    host.syncComparison([], vi.fn(), vi.fn());
    expect(peer.dispose).toHaveBeenCalledOnce();
    expect(host.caseRoot.position.length()).toBe(0);
    // Calling syncComparison([]) again when already outside compare mode must NOT reset the camera!
    host.setCameraAngle.mockClear();
    host.syncComparison([], vi.fn(), vi.fn());
    expect(host.setCameraAngle).not.toHaveBeenCalled();
  });

  it('flags physically impossible GPU/cooler clearance violations and keeps default builds clean', () => {
    for (const id of compareIds) {
      const def = getCaseDefinition(id);
      const warns = evaluateCompatibility(def.defaultSelection, id, getCaseDefaultSpineMode(id) ?? 3.0)
        .filter(n => n.level === 'warn');
      expect(warns, `${id} default build should have no compatibility warnings`).toEqual([]);
    }
    const lpAstral = evaluateCompatibility({ ...getCaseDefinition('lp-p8').defaultSelection, gpu: 'rog-astral-5090' }, 'lp-p8')
      .filter(n => n.level === 'warn').map(n => n.message);
    expect(lpAstral.some(m => m.includes('GPU'))).toBe(true);

    const terraAstral = evaluateCompatibility({ ...getCaseDefinition('fractal-design-terra').defaultSelection, gpu: 'rog-astral-5090' }, 'fractal-design-terra')
      .filter(n => n.level === 'warn').map(n => n.message);
    expect(terraAstral.some(m => m.includes('GPU'))).toBe(true);

    const t1Tower = evaluateCompatibility({ ...getCaseDefinition('formd-t1').defaultSelection, cooler: 'nh-u12a-chromax-black' }, 'formd-t1', 3.0)
      .filter(n => n.level === 'warn').map(n => n.message);
    expect(t1Tower.some(m => m.includes('쿨러'))).toBe(true);
  });
});
