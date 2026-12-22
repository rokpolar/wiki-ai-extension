import type { CaseDefinition } from './caseRegistry';

// The original fourteen releases share group numbers but used two different spaces.
// Never apply this table to unrecognised IDs or to a revision with explicit roles.
const spaces = new Map([
  ...['lp-p8', 'formd-t1', 'ncase-m2-round', 'dan-a4-h2o', 'fractal-design-ridge',
    'fractal-design-north', 'fractal-design-mood'].map(id => [id, 'blender'] as const),
  ...['fractal-design-terra', 'jonsplus-z20', 'deepcool-ch170', 'fractal-design-meshify-2',
    'fractal-design-define-7', 'fractal-design-north-xl', 'hyte-x50'].map(id => [id, 'gltf'] as const),
]);
const roles = ['', 'front', 'top', 'bottom', 'left', 'right', 'rear'];
const lpTravel = [[], [0, -109, 0], [0, 0, 115], [0, 0, -88], [-151, 0, 0], [151, 0, 0], [0, 122, 0]];

export function upgradeLegacyGroup(def: CaseDefinition, data: Record<string, unknown>, name: string) {
  const space = spaces.get(def.id);
  const part = Number(data.part);
  if (!space || data.panelRole != null || data.travelSpace != null || !Number.isSafeInteger(part) || part < 1) return data;
  const mood = def.id === 'fractal-design-mood';
  const panelRole = mood && part === 4 ? 'shell' : mood && part === 5 ? 'rear' : roles[part] ?? 'internal';
  const original = def.id === 'lp-p8' && part < 7 ? lpTravel[part] : data.travel;
  const travel = original ?? def.fallbackGroupTravelMm?.[part] ?? [0, 0, 0];
  return { ...data, label: data.label || name, panelRole, travel, travelSpace: original ? space : 'gltf' };
}
