// Geometry is glTF Y-up. Legacy travel extras are Blender Z-up in millimetres.
// Resolve once at import so the authoring tool and the viewer agree.
const directions = {
  front: [0, -1, 0], rear: [0, 1, 0], top: [0, 0, 1], bottom: [0, 0, -1],
  shell: [0, 0, 1], left: [-1, 0, 0], right: [1, 0, 0],
};

function legacyRole(label, x) {
  const key = label.toLowerCase().replace(/^[ps]\d+[ _-]+/, '').replace(/[ _-]/g, '');
  if (/^(front(panel|cover)?|전면판?|앞판)$/.test(key)) return 'front';
  if (/^(rear(panel)?|back(panel)?|후면판?|뒷판)$/.test(key)) return 'rear';
  if (/^(lid|top(panel|cover)?|상판|상단패널)$/.test(key)) return 'top';
  if (/^(base|bottom(panel)?|하판)$/.test(key)) return 'bottom';
  if (x && /^(left|right|좌측|우측)?(side(panel|mesh)?|windowglass|측판|측면패널|패널)(left|right|l|r)?$/.test(key)) {
    return x < 0 ? 'left' : 'right';
  }
}

// Returns a new extras object. Never rotate already-normalized vectors a second time.
export function normalizeCaseMotion(extras, name = '') {
  const t = extras?.travel;
  if (!Array.isArray(t) || t.length !== 3 || !t.every(Number.isFinite)) return null;
  const label = typeof extras.label === 'string' ? extras.label : name;
  const panelRole = extras.panelRole ?? legacyRole(label, t[0]) ?? legacyRole(name, t[0]);
  let travel = extras.travelSpace === 'gltf' ? [t[0], -t[2], t[1]] : [...t];
  // Some older exporters stored unmarked Y-up travel. Only repair simple panel
  // translations. Preserve authored diagonals, fixed groups and special mechanisms.
  if (extras.travelSpace == null && typeof panelRole === 'string' && Object.hasOwn(directions, panelRole) &&
      t.filter(v => v !== 0).length === 1) {
    const distance = Math.hypot(...t);
    travel = directions[panelRole].map(v => v * distance);
  }
  return { ...extras, ...(panelRole ? { panelRole } : {}), travel, travelSpace: 'blender' };
}

// Report missing metadata at authoring time; legacy files remain loadable.
export function validCaseMotion(extras) {
  const motion = normalizeCaseMotion(extras);
  if (!motion || !Number.isSafeInteger(extras.part) || extras.part <= 0 || motion.travel.some(v => Math.abs(v) > 5000) ||
      typeof extras.label !== 'string' || !extras.label.trim() ||
      !['gltf', 'blender'].includes(extras.travelSpace)) return false;
  const role = extras.panelRole;
  if (role === 'fixed') return motion.travel.every(v => v === 0);
  if (role === 'internal') return true;
  if (typeof role !== 'string' || !Object.hasOwn(directions, role) || !extras.part) return false;
  return directions[role].every((sign, axis) => sign ? sign * motion.travel[axis] > 1 : motion.travel[axis] === 0);
}
