import type { CableDensity, StudioConfig } from './types';

export const CABLE_DENSITIES: readonly CableDensity[] = ['off', 'essential', 'full'];

export function isCableDensity(value: unknown): value is CableDensity {
  return typeof value === 'string' && (CABLE_DENSITIES as readonly string[]).includes(value);
}

type CableFields = Partial<Pick<StudioConfig, 'showPowerCables' | 'cableDensity'>>;

/** Effective density. `showPowerCables: false` always hides cables; older configs without a density mean 'essential'. */
export function resolveCableDensity({ showPowerCables, cableDensity }: CableFields): CableDensity {
  if (showPowerCables === false) return 'off';
  if (cableDensity === undefined) return 'essential';
  return cableDensity === 'off' && showPowerCables === true ? 'essential' : cableDensity;
}

/**
 * Keeps the legacy `showPowerCables` boolean and `cableDensity` in step when either is patched.
 * When a patch carries both and they disagree, the field that actually changed wins.
 */
export function syncCablePatch(prev: CableFields, patch: Partial<StudioConfig>): Partial<StudioConfig> {
  const { showPowerCables: show, cableDensity: density } = patch;
  if (show === undefined && density === undefined) return patch;
  const current = resolveCableDensity(prev);
  let next: CableDensity;
  if (density === undefined) next = !show ? 'off' : current === 'off' ? 'essential' : current;
  else if (show === undefined || show === (density !== 'off')) next = density;
  else if (density !== current) next = density;
  else next = show ? 'essential' : 'off';
  return { ...patch, cableDensity: next, showPowerCables: next !== 'off' };
}
