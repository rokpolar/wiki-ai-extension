import * as THREE from 'three';
import type { CaseDefinition } from '../domain/caseRegistry';
import type { TrackedNode } from '../core/engineInternals';
import type { DetachedPanelInfo } from '../domain/interactionTypes';
import { openMoodPanel } from '../assembly/variableMounting';

/** Per-panel detach animation: `target` is the requested state, `current` the eased progress (0 = seated, 1 = off). */
export interface PanelDetachEntry {
  target: 0 | 1;
  current: number;
}

/** Internal brackets, stock fans and slot covers that ride on panel groups but must never be clicked off. */
const INTERNAL_PART_PATTERN = /^(S01_(ATX|Side|SFX)_Bracket|F01_|Ridge_(AC_plug|slot_))/i;
const SNAP_EPSILON = 0.002;
const ACTIVE_EPSILON = 0.0005;
const LERP_PER_SEC = 12;
const TRAVEL_SCALE = 1.15;
const HIDE_THRESHOLD = 0.96;

export function isRemovableCasePanel(node: TrackedNode, caseDef: CaseDefinition): boolean {
  if (node.kind !== 'case') return false;
  if (INTERNAL_PART_PATTERN.test(node.label)) return false;
  if (caseDef.sidePanelGroups.some((p) => p.group === node.partGroup)) return true;
  const role = node.object.userData.panelRole;
  if (role === 'internal' || role === 'fixed') return false;
  if (role === 'front' || role === 'rear' || role === 'top' || role === 'bottom') {
    return node.travelMeters.lengthSq() > 1e-6;
  }
  // Groups 0 (floor feet) and 1 (frame core) stay put unless explicitly listed as side panels above.
  return node.partGroup >= 2 && node.travelMeters.lengthSq() > 1e-6;
}

/** Eases every entry toward its target, snapping within tolerance and dropping fully closed entries. */
export function stepPanelDetachStates(
  states: Map<string, PanelDetachEntry>,
  dtSec: number,
): { changed: boolean; animating: boolean } {
  const lerpRate = Math.min(1, dtSec * LERP_PER_SEC);
  let changed = false;
  let animating = false;
  for (const [uuid, entry] of states) {
    const before = entry.current;
    if (Math.abs(entry.current - entry.target) > SNAP_EPSILON) {
      entry.current += (entry.target - entry.current) * lerpRate;
    }
    if (Math.abs(entry.current - entry.target) <= SNAP_EPSILON) {
      entry.current = entry.target;
    } else {
      animating = true;
    }
    if (entry.current !== before) changed = true;
    if (entry.target === 0 && entry.current === 0) states.delete(uuid);
  }
  return { changed, animating };
}

/**
 * Post-pass layered on top of `poseCaseNodes(...)` (when it was called without `panelDetachStates`): moves individually
 * detached panels and hides fully removed ones. `sideOpen` is the whole-case side opening `poseCaseNodes` already
 * applied; side panels only receive the extra travel beyond it (effective open = max(sideOpen, progress)).
 */
export function applyDetachedPanelOffsets(
  nodes: readonly TrackedNode[],
  caseDef: CaseDefinition,
  states: ReadonlyMap<string, PanelDetachEntry>,
  explode: number,
  isolatedUuid: string | null,
  sideOpen = 0,
): void {
  if (states.size === 0) return;
  const sidePanels = caseDef.sidePanelGroups;
  for (const node of nodes) {
    const progress = states.get(node.object.uuid)?.current ?? 0;
    if (progress <= ACTIVE_EPSILON) continue;
    const panel = sidePanels.find((p) => p.group === node.partGroup);
    const effectiveOpen = panel ? Math.max(sideOpen, progress) : progress;
    if (explode < 0.05) {
      // poseCaseNodes only applies sideOpen below this threshold too, so subtract what it already moved.
      const alreadyOpen = sideOpen > ACTIVE_EPSILON ? sideOpen : 0;
      if (panel && (caseDef.liftOffShell ?? caseDef.id === 'fractal-design-mood')) {
        // openMoodPanel is non-linear in progress: add the difference between both poses.
        const target = new THREE.Vector3();
        openMoodPanel(target, panel.group, effectiveOpen);
        if (alreadyOpen > 0) {
          const applied = new THREE.Vector3();
          openMoodPanel(applied, panel.group, alreadyOpen);
          target.sub(applied);
        }
        node.object.position.add(target);
      } else if (panel) {
        node.object.position.x += panel.dirX * caseDef.sidePanelTravelM * (effectiveOpen - alreadyOpen);
      } else if (node.travelMeters.lengthSq() > 1e-6) {
        node.object.position.addScaledVector(node.travelMeters, progress * TRAVEL_SCALE);
      }
    }
    node.object.visible =
      !node.userHidden && effectiveOpen < HIDE_THRESHOLD && (!isolatedUuid || isolatedUuid === node.object.uuid);
  }
}

export function getDetachedPanelInfos(
  nodes: readonly TrackedNode[],
  states: ReadonlyMap<string, PanelDetachEntry>,
): DetachedPanelInfo[] {
  const infos: DetachedPanelInfo[] = [];
  for (const node of nodes) {
    if (states.get(node.object.uuid)?.target === 1) {
      infos.push({ uuid: node.object.uuid, label: node.label, partGroup: node.partGroup });
    }
  }
  return infos.sort((a, b) => a.partGroup - b.partGroup || a.label.localeCompare(b.label));
}

export function hasActivePanelDetach(states: ReadonlyMap<string, PanelDetachEntry>): boolean {
  if (states.size === 0) return false;
  for (const entry of states.values()) {
    if (entry.target === 1 || entry.current > ACTIVE_EPSILON) return true;
  }
  return false;
}
