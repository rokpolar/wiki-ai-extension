import type { StudioEngine } from '../engine/StudioEngine';
import { getCaseFinishes } from '../engine/domain/caseRegistry';
import type { CaseId, CustomCaseFinish } from '../engine/domain/types';
import { supportsTwoTonePaint, withoutTwoToneSurface } from '../engine/rendering/caseMaterials';
import { serializeCustomFinishParam } from '../utils/studioConfig';

/**
 * Drops the second surface of a two-tone paint when the case has a single paintable zone. Call it once the case is
 * loaded: some shells only show their second zone in the model.
 */
export function fitCustomFinishToCase(
  engine: StudioEngine | null, caseId: CaseId, custom: CustomCaseFinish | undefined,
): CustomCaseFinish | undefined {
  if (!custom?.twoToneEnabled || supportsTwoTonePaint(getCaseFinishes(caseId))) return custom;
  return (engine?.hasTwoToneZones?.(0) ?? true) ? custom : withoutTwoToneSurface(custom);
}

/** Mirrors the paint into `?paint=`. A saved build carries its own paint, so its link is left alone. */
export function syncPaintParam(url: URL, custom: CustomCaseFinish | undefined): void {
  if (url.searchParams.has('build')) return;
  const serialized = serializeCustomFinishParam(custom);
  if (serialized) url.searchParams.set('paint', serialized);
  else url.searchParams.delete('paint');
}
