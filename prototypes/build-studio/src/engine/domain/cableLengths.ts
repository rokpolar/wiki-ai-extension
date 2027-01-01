import { POWER_CONNECTORS, type PowerCableLengths } from './types';

/** Studio edits and saved builds use whole millimetres. */
export const MAX_CABLE_MM = 10_000;

export function isCableLength(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value > 0 && value <= MAX_CABLE_MM;
}

export function readCableLengths(raw: unknown): PowerCableLengths {
  const lengths: PowerCableLengths = {};
  if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
    for (const connector of POWER_CONNECTORS) {
      const value = (raw as Record<string, unknown>)[connector];
      if (Object.hasOwn(raw, connector) && isCableLength(value)) lengths[connector] = value;
    }
  }
  return lengths;
}

export function sameCableLengths(a?: PowerCableLengths, b?: PowerCableLengths): boolean {
  return POWER_CONNECTORS.every(key => a?.[key] === b?.[key]);
}
