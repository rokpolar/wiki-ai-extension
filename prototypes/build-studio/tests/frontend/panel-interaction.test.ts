import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import type { TrackedNode } from '../../src/engine/core/engineInternals';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import { openMoodPanel } from '../../src/engine/assembly/variableMounting';
import {
  applyDetachedPanelOffsets,
  getDetachedPanelInfos,
  hasActivePanelDetach,
  isRemovableCasePanel,
  stepPanelDetachStates,
  type PanelDetachEntry,
} from '../../src/engine/simulation/panelInteraction';
import { poseCaseNodes, type ExplodeState } from '../../src/engine/simulation/explodeAnimator';

const m2 = getCaseDefinition('ncase-m2-round');
const mood = getCaseDefinition('fractal-design-mood');

function makeNode(over: Partial<Omit<TrackedNode, 'object'>> & { travel?: [number, number, number] } = {}): TrackedNode {
  const object = new THREE.Object3D();
  const basePosition = new THREE.Vector3(0.01, 0.02, 0.03);
  object.position.copy(basePosition);
  const { travel = [0, 0, 0], ...rest } = over;
  return {
    kind: 'case',
    object,
    basePosition,
    travelMeters: new THREE.Vector3(...travel),
    partGroup: 1,
    label: 'Panel',
    userHidden: false,
    spineFactor: 0,
    ...rest,
  };
}

describe('isRemovableCasePanel', () => {
  it('accepts declared side panels even without explode travel', () => {
    const side = makeNode({ partGroup: m2.sidePanelGroups[0].group, label: 'Side_L' });
    expect(isRemovableCasePanel(side, m2)).toBe(true);
  });

  it('accepts top/front panels (partGroup >= 2) with travel', () => {
    expect(isRemovableCasePanel(makeNode({ partGroup: 2, label: 'Top', travel: [0, 0.1, 0] }), m2)).toBe(true);
    expect(isRemovableCasePanel(makeNode({ partGroup: 3, label: 'Front', travel: [0, 0, 0.08] }), m2)).toBe(true);
    expect(isRemovableCasePanel(makeNode({ partGroup: 2, label: 'Top' }), m2)).toBe(false);
  });

  it('rejects frame core / floor feet, internal brackets and hardware', () => {
    expect(isRemovableCasePanel(makeNode({ partGroup: 0, label: 'Frame', travel: [0, 0.1, 0] }), m2)).toBe(false);
    expect(isRemovableCasePanel(makeNode({ partGroup: 1, label: 'Feet', travel: [0, -0.1, 0] }), m2)).toBe(false);
    expect(isRemovableCasePanel(makeNode({ partGroup: 2, label: 'S01_SFX_Bracket', travel: [0, 0.1, 0] }), m2)).toBe(false);
    expect(isRemovableCasePanel(makeNode({ partGroup: 4, label: 'f01_fan_stock' }), m2)).toBe(false);
    expect(isRemovableCasePanel(makeNode({ kind: 'hardware', partGroup: 4, label: 'GPU' }), m2)).toBe(false);
  });
});

describe('stepPanelDetachStates', () => {
  it('eases open 0→1 and snaps at the end', () => {
    const states = new Map<string, PanelDetachEntry>([['a', { target: 1, current: 0 }]]);
    const first = stepPanelDetachStates(states, 1 / 60);
    expect(first).toEqual({ changed: true, animating: true });
    expect(states.get('a')!.current).toBeCloseTo(0.2, 5);
    for (let i = 0; i < 200; i += 1) stepPanelDetachStates(states, 1 / 60);
    expect(states.get('a')!.current).toBe(1);
    expect(stepPanelDetachStates(states, 1 / 60)).toEqual({ changed: false, animating: false });
  });

  it('eases closed 1→0 and removes the finished entry', () => {
    const states = new Map<string, PanelDetachEntry>([
      ['a', { target: 0, current: 1 }],
      ['b', { target: 1, current: 1 }],
    ]);
    stepPanelDetachStates(states, 1 / 60);
    expect(states.get('a')!.current).toBeCloseTo(0.8, 5);
    let guard = 0;
    while (states.has('a') && guard++ < 500) stepPanelDetachStates(states, 1 / 60);
    expect(states.has('a')).toBe(false);
    expect(states.get('b')).toEqual({ target: 1, current: 1 });
  });

  it('snaps immediately with a large dt and cleans up target=0', () => {
    const states = new Map<string, PanelDetachEntry>([['a', { target: 0, current: 0.5 }]]);
    expect(stepPanelDetachStates(states, 1)).toEqual({ changed: true, animating: false });
    expect(states.size).toBe(0);
  });
});

describe('applyDetachedPanelOffsets', () => {
  it('slides declared side panels along X by dirX * sidePanelTravelM * progress', () => {
    const panel = m2.sidePanelGroups[0];
    const node = makeNode({ partGroup: panel.group });
    const states = new Map([[node.object.uuid, { target: 1 as const, current: 0.5 }]]);
    applyDetachedPanelOffsets([node], m2, states, 0, null);
    expect(node.object.position.x).toBeCloseTo(0.01 + panel.dirX * m2.sidePanelTravelM * 0.5, 9);
    expect(node.object.position.y).toBeCloseTo(0.02, 9);
    expect(node.object.visible).toBe(true);
  });

  it('moves other panels along travelMeters * progress * 1.15', () => {
    const node = makeNode({ partGroup: 2, travel: [0, 0.1, 0] });
    const states = new Map([[node.object.uuid, { target: 1 as const, current: 0.4 }]]);
    applyDetachedPanelOffsets([node], m2, states, 0, null);
    expect(node.object.position.y).toBeCloseTo(0.02 + 0.1 * 0.4 * 1.15, 9);
  });

  it('skips movement while exploded but still applies visibility', () => {
    const node = makeNode({ partGroup: 2, travel: [0, 0.1, 0] });
    const states = new Map([[node.object.uuid, { target: 1 as const, current: 1 }]]);
    applyDetachedPanelOffsets([node], m2, states, 0.5, null);
    expect(node.object.position.y).toBeCloseTo(0.02, 9);
    expect(node.object.visible).toBe(false);
  });

  it('hides panels once progress >= 0.96 and ignores negligible progress', () => {
    const gone = makeNode({ partGroup: 2, travel: [0, 0.1, 0] });
    const idle = makeNode({ partGroup: 2, travel: [0, 0.1, 0] });
    idle.object.visible = false;
    const states = new Map<string, PanelDetachEntry>([
      [gone.object.uuid, { target: 1, current: 0.96 }],
      [idle.object.uuid, { target: 0, current: 0.0004 }],
    ]);
    applyDetachedPanelOffsets([gone, idle], m2, states, 0, null);
    expect(gone.object.visible).toBe(false);
    expect(idle.object.position.y).toBeCloseTo(0.02, 9);
    expect(idle.object.visible).toBe(false);
  });

  it('uses openMoodPanel for the Fractal Design Mood shell', () => {
    for (const panel of mood.sidePanelGroups) {
      const node = makeNode({ partGroup: panel.group });
      const states = new Map([[node.object.uuid, { target: 1 as const, current: 0.7 }]]);
      applyDetachedPanelOffsets([node], mood, states, 0, null);
      const expected = node.basePosition.clone();
      openMoodPanel(expected, panel.group, 0.7);
      expect(node.object.position.toArray()).toEqual(expected.toArray());
      expect(node.object.position.x).toBeCloseTo(0.01, 9);
    }
  });

  it('respects isolatedUuid and userHidden', () => {
    const a = makeNode({ partGroup: 2, travel: [0, 0.1, 0] });
    const b = makeNode({ partGroup: 3, travel: [0, 0, 0.1] });
    const hidden = makeNode({ partGroup: 3, travel: [0, 0, 0.1], userHidden: true });
    const states = new Map<string, PanelDetachEntry>([
      [a.object.uuid, { target: 1, current: 0.5 }],
      [b.object.uuid, { target: 1, current: 0.5 }],
      [hidden.object.uuid, { target: 1, current: 0.5 }],
    ]);
    applyDetachedPanelOffsets([a, b, hidden], m2, states, 0, a.object.uuid);
    expect(a.object.visible).toBe(true);
    expect(b.object.visible).toBe(false);
    expect(hidden.object.visible).toBe(false);
  });
});

describe('applyDetachedPanelOffsets with sideOpen', () => {
  it('adds only the travel beyond sideOpen and keeps panels hidden once fully side-opened', () => {
    const panel = m2.sidePanelGroups[0];
    const node = makeNode({ partGroup: panel.group });
    const travel = panel.dirX * m2.sidePanelTravelM;
    poseCaseNodes([node], m2, { explode: 0, sideOpen: 1, spineDeltaX: 0 }, null);
    const states = new Map([[node.object.uuid, { target: 0 as const, current: 0.5 }]]);
    applyDetachedPanelOffsets([node], m2, states, 0, null, 1);
    expect(node.object.position.x).toBeCloseTo(0.01 + travel, 9);
    expect(node.object.visible).toBe(false);

    const partial = makeNode({ partGroup: panel.group });
    poseCaseNodes([partial], m2, { explode: 0, sideOpen: 0.3, spineDeltaX: 0 }, null);
    const partialStates = new Map([[partial.object.uuid, { target: 1 as const, current: 0.8 }]]);
    applyDetachedPanelOffsets([partial], m2, partialStates, 0, null, 0.3);
    expect(partial.object.position.x).toBeCloseTo(0.01 + travel * 0.8, 9);
  });

  it('matches openMoodPanel(max(sideOpen, progress)) for the Mood shell', () => {
    for (const panel of mood.sidePanelGroups) {
      const node = makeNode({ partGroup: panel.group });
      poseCaseNodes([node], mood, { explode: 0, sideOpen: 0.2, spineDeltaX: 0 }, null);
      const states = new Map([[node.object.uuid, { target: 1 as const, current: 0.7 }]]);
      applyDetachedPanelOffsets([node], mood, states, 0, null, 0.2);
      const expected = node.basePosition.clone();
      openMoodPanel(expected, panel.group, 0.7);
      for (let i = 0; i < 3; i += 1) expect(node.object.position.getComponent(i)).toBeCloseTo(expected.getComponent(i), 9);
    }
  });
});

describe('poseCaseNodes with panelDetachStates', () => {
  const closed: ExplodeState = { explode: 0, sideOpen: 0, spineDeltaX: 0 };
  const sideOpened: ExplodeState = { explode: 0, sideOpen: 1, spineDeltaX: 0 };

  it('applies side travel once (no double add) when sideOpen and detach are both 1', () => {
    const panel = m2.sidePanelGroups[0];
    const node = makeNode({ partGroup: panel.group });
    const states = new Map([[node.object.uuid, { target: 1 as const, current: 1 }]]);
    poseCaseNodes([node], m2, sideOpened, null, states);
    expect(node.object.position.x).toBeCloseTo(0.01 + panel.dirX * m2.sidePanelTravelM, 9);
    expect(node.object.visible).toBe(false);
  });

  it('keeps the side panel hidden while restoring an individual detach under sideOpen = 1', () => {
    const panel = m2.sidePanelGroups[0];
    const node = makeNode({ partGroup: panel.group });
    const states = new Map<string, PanelDetachEntry>([[node.object.uuid, { target: 0, current: 0.5 }]]);
    poseCaseNodes([node], m2, sideOpened, null, states);
    expect(node.object.visible).toBe(false);
    expect(node.object.position.x).toBeCloseTo(0.01 + panel.dirX * m2.sidePanelTravelM, 9);
    states.get(node.object.uuid)!.current = 0;
    poseCaseNodes([node], m2, sideOpened, null, states);
    expect(node.object.visible).toBe(false);
    states.delete(node.object.uuid);
    poseCaseNodes([node], m2, sideOpened, null, states);
    expect(node.object.visible).toBe(false);
  });

  it('uses openMoodPanel(max(sideOpen, detach)) for the Mood shell', () => {
    for (const panel of mood.sidePanelGroups) {
      for (const [sideOpen, detach] of [
        [0.3, 0.8],
        [0.9, 0.4],
      ] as const) {
        const node = makeNode({ partGroup: panel.group });
        const states = new Map([[node.object.uuid, { target: 1 as const, current: detach }]]);
        poseCaseNodes([node], mood, { explode: 0, sideOpen, spineDeltaX: 0 }, null, states);
        const expected = node.basePosition.clone();
        openMoodPanel(expected, panel.group, Math.max(sideOpen, detach));
        expect(node.object.position.toArray()).toEqual(expected.toArray());
      }
    }
  });

  it('moves non-side panels by travel * detach * 1.15 and restores visibility after returning', () => {
    const node = makeNode({ partGroup: 2, travel: [0, 0.1, 0] });
    const states = new Map<string, PanelDetachEntry>([[node.object.uuid, { target: 1, current: 1 }]]);
    poseCaseNodes([node], m2, closed, null, states);
    expect(node.object.position.y).toBeCloseTo(0.02 + 0.1 * 1.15, 9);
    expect(node.object.visible).toBe(false);
    states.set(node.object.uuid, { target: 0, current: 0 });
    poseCaseNodes([node], m2, closed, null, states);
    expect(node.object.position.y).toBeCloseTo(0.02, 9);
    expect(node.object.visible).toBe(true);
    states.delete(node.object.uuid);
    node.object.visible = false;
    poseCaseNodes([node], m2, closed, null, states);
    expect(node.object.visible).toBe(true);
  });

  it('stays backward compatible without panelDetachStates', () => {
    const panel = m2.sidePanelGroups[0];
    const node = makeNode({ partGroup: panel.group });
    poseCaseNodes([node], m2, { explode: 0, sideOpen: 0.5, spineDeltaX: 0 }, null);
    expect(node.object.position.x).toBeCloseTo(0.01 + panel.dirX * m2.sidePanelTravelM * 0.5, 9);
    expect(node.object.visible).toBe(true);
  });
});

describe('detached panel queries', () => {
  it('lists target=1 panels sorted by partGroup then label', () => {
    const nodes = [
      makeNode({ partGroup: 4, label: 'Side_L' }),
      makeNode({ partGroup: 2, label: 'Top_B' }),
      makeNode({ partGroup: 2, label: 'Top_A' }),
      makeNode({ partGroup: 3, label: 'Closing' }),
    ];
    const states = new Map<string, PanelDetachEntry>([
      [nodes[0].object.uuid, { target: 1, current: 0.2 }],
      [nodes[1].object.uuid, { target: 1, current: 1 }],
      [nodes[2].object.uuid, { target: 1, current: 1 }],
      [nodes[3].object.uuid, { target: 0, current: 0.5 }],
    ]);
    expect(getDetachedPanelInfos(nodes, states)).toEqual([
      { uuid: nodes[2].object.uuid, label: 'Top_A', partGroup: 2 },
      { uuid: nodes[1].object.uuid, label: 'Top_B', partGroup: 2 },
      { uuid: nodes[0].object.uuid, label: 'Side_L', partGroup: 4 },
    ]);
  });

  it('reports active detach only for open targets or residual progress', () => {
    expect(hasActivePanelDetach(new Map())).toBe(false);
    expect(hasActivePanelDetach(new Map([['a', { target: 0, current: 0.0004 }]]))).toBe(false);
    expect(hasActivePanelDetach(new Map([['a', { target: 0, current: 0.3 }]]))).toBe(true);
    expect(hasActivePanelDetach(new Map([['a', { target: 1, current: 0 }]]))).toBe(true);
  });
});
