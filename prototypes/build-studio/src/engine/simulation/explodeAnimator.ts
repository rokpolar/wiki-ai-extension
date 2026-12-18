import type { CaseDefinition } from '../domain/caseRegistry';
import type { TrackedNode } from '../core/engineInternals';
import { openMoodPanel } from '../assembly/variableMounting';

/** Animated explode / side-panel / spine-slide amounts. */
export interface ExplodeState {
  explode: number;
  sideOpen: number;
  spineDeltaX: number;
}

/**
 * Eases `current` toward `target` (snapping once within tolerance). Returns null when nothing has to move and the
 * layout is not dirty, i.e. the caller can skip re-posing entirely.
 */
export function stepExplodeState(
  current: ExplodeState,
  target: ExplodeState,
  dtSec: number,
  layoutDirty: boolean,
): ExplodeState | null {
  const explodeDiff = Math.abs(current.explode - target.explode);
  const sideDiff = Math.abs(current.sideOpen - target.sideOpen);
  const spineDiff = Math.abs(current.spineDeltaX - target.spineDeltaX);

  if (!layoutDirty && explodeDiff <= 0.0005 && sideDiff <= 0.0005 && spineDiff <= 0.00002) {
    return null;
  }

  const lerpRate = Math.min(1, dtSec * 10);
  return {
    explode: explodeDiff > 0.0008 ? current.explode + (target.explode - current.explode) * lerpRate : target.explode,
    sideOpen: sideDiff > 0.0008 ? current.sideOpen + (target.sideOpen - current.sideOpen) * lerpRate : target.sideOpen,
    spineDeltaX:
      spineDiff > 0.00004
        ? current.spineDeltaX + (target.spineDeltaX - current.spineDeltaX) * lerpRate
        : target.spineDeltaX,
  };
}

/**
 * position = base + spine slide + explode travel + side-panel slide, recomputed from scratch every frame
 * (never accumulated, so base positions and the spine offset can never be overwritten or dropped).
 */
export function poseCaseNodes(
  nodes: readonly TrackedNode[],
  caseDef: CaseDefinition,
  state: ExplodeState,
  isolatedUuid: string | null,
): void {
  const sidePanels = caseDef.sidePanelGroups;
  for (const node of nodes) {
    node.object.position.copy(node.basePosition);
    if (node.spineFactor) {
      node.object.position.x += state.spineDeltaX * node.spineFactor;
    }
    if (state.explode > 0) {
      node.object.position.addScaledVector(node.travelMeters, state.explode);
    }
    const panel = sidePanels.find((p) => p.group === node.partGroup);
    if (panel && state.sideOpen > 0 && state.explode < 0.05) {
      if (caseDef.id === 'fractal-design-mood') {
        openMoodPanel(node.object.position, panel.group, state.sideOpen);
      } else {
        node.object.position.x += panel.dirX * caseDef.sidePanelTravelM * state.sideOpen;
      }
      node.object.visible =
        !node.userHidden &&
        state.sideOpen < 0.96 &&
        (!isolatedUuid || isolatedUuid === node.object.uuid);
    } else if (panel && !isolatedUuid) {
      node.object.visible = !node.userHidden;
    }
  }
}

/** Floor drop (m) that keeps the exploded bottom panel above the studio floor. */
export function explodeFloorDrop(caseDef: CaseDefinition, explode: number): number {
  const bottomTravelMm = caseDef.fallbackGroupTravelMm?.[3]?.[1] ?? -125;
  return bottomTravelMm * 0.001 * explode;
}
