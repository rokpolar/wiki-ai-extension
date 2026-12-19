import { describe, expect, it } from 'vitest';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import { HARDWARE_CATALOG } from '../../src/engine/domain/hardwareCatalog';
import { formatMissingParts, sanitizeRestoredSelection } from '../../src/utils/studioConfig';

const defaults = getCaseDefinition('lp-p8').defaultSelection;

describe('saved build restore', () => {
  it('nulls parts missing from the catalog and reports exactly those parts', () => {
    const { selection, missing } = sanitizeRestoredSelection(
      { ...defaults, ram: 'vengeance-ddr5-white', fan_rear: 'nf-a9x14-black', gpu: 'rtx-5080-fe' },
      defaults,
      HARDWARE_CATALOG,
    );
    expect(selection.ram).toBeNull();
    expect(selection.gpu).toBeNull();
    expect(selection.fan_rear).toBeNull();
    expect(selection.mobo).toBe(defaults.mobo);
    expect(missing).toEqual([
      { category: 'ram', id: 'vengeance-ddr5-white' },
      { category: 'gpu', id: 'rtx-5080-fe' },
      { category: 'fan_rear', id: 'nf-a9x14-black' },
    ].sort((a, b) => Object.keys(defaults).indexOf(a.category) - Object.keys(defaults).indexOf(b.category)));
    const text = formatMissingParts(missing)!;
    expect(text).toContain('3개');
    expect(text).toContain('vengeance-ddr5-white');
  });

  it('rejects a part id used in the wrong category and keeps valid/explicit-empty slots', () => {
    const { selection, missing } = sanitizeRestoredSelection(
      { gpu: 'sf1000', cooler: null }, defaults, HARDWARE_CATALOG);
    expect(selection.gpu).toBeNull();
    expect(selection.cooler).toBeNull();
    expect(missing).toEqual([{ category: 'gpu', id: 'sf1000' }]);
  });

  it('is silent for a clean build or a missing payload', () => {
    expect(sanitizeRestoredSelection(defaults, defaults, HARDWARE_CATALOG).missing).toEqual([]);
    expect(sanitizeRestoredSelection(undefined, defaults, HARDWARE_CATALOG).selection).toEqual(defaults);
    expect(formatMissingParts([])).toBeNull();
  });
});
