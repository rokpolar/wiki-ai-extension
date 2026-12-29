import type { GlbValidationCheck } from './types';

/** Mirrors `normalize_case_finishes` / `normalize_case_fixed_parts` in the backend's domain/models.py. */
const HEX_COLOR = /^#[0-9a-f]{6}$/i;
const FINISH_ID = /^[a-z0-9][a-z0-9_-]{0,47}$/;
const MAX_FINISHES = 16;
const MAX_FIXED_PARTS = 8;

class InvalidExtras extends Error {}

const slugFinishId = (raw: string) =>
  raw.trim().toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^[-_]+|[-_]+$/g, '').slice(0, 48);

/** Characters the way Python counts them. */
const textLength = (value: string) => [...value.trim()].length;

function requireObject(value: unknown, field: string): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new InvalidExtras(`${field} must be an object`);
  return value as Record<string, unknown>;
}

function requireHex(value: unknown, field: string): string {
  if (typeof value !== 'string' || !HEX_COLOR.test(value.trim())) {
    throw new InvalidExtras(`${field} must be a 6-digit hex color like #e7eaef`);
  }
  return value.trim().toLowerCase();
}

function parseFinishes(raw: unknown): string[] {
  if (!Array.isArray(raw) || raw.length < 1 || raw.length > MAX_FINISHES) {
    throw new InvalidExtras(`finishes must be a list of 1 to ${MAX_FINISHES} items`);
  }
  const seen = new Set<string>();
  return raw.map((entry: unknown, i) => {
    const at = `finishes[${i}]`;
    const data = requireObject(entry, at);
    const { label } = data;
    if (typeof label !== 'string' || textLength(label) < 1 || textLength(label) > 64) {
      throw new InvalidExtras(`${at}.label must be 1..64 characters`);
    }
    const rawId = data.id ?? '';
    if (typeof rawId !== 'string') throw new InvalidExtras(`${at}.id must be a string`);
    const id = rawId.trim() ? rawId.trim().toLowerCase() : slugFinishId(label);
    if (!FINISH_ID.test(id)) throw new InvalidExtras(`${at}.id '${id}' must match [a-z0-9][a-z0-9_-]{0,47}`);
    if (id === 'default' && i > 0) throw new InvalidExtras(`${at}.id 'default' is reserved for the model's native look`);
    if (seen.has(id)) throw new InvalidExtras(`duplicate finish id '${id}'`);
    seen.add(id);
    requireHex(data.albedoHex, `${at}.albedoHex`);
    for (const key of ['swatchHex', 'secondaryHex', 'railHex']) {
      if (data[key] != null) requireHex(data[key], `${at}.${key}`);
    }
    for (const key of ['metalness', 'roughness', 'secondaryMetalness', 'secondaryRoughness']) {
      const value = data[key];
      if (value == null) continue;
      if (typeof value !== 'number' || !(value >= 0 && value <= 1)) {
        throw new InvalidExtras(`${at}.${key} must be between 0 and 1`);
      }
    }
    if (data.isTwoTone != null && typeof data.isTwoTone !== 'boolean') {
      throw new InvalidExtras(`${at}.isTwoTone must be a boolean`);
    }
    return label.trim();
  });
}

function checkFixedParts(raw: unknown): number {
  if (!Array.isArray(raw) || raw.length > MAX_FIXED_PARTS) {
    throw new InvalidExtras(`fixedParts must be a list of at most ${MAX_FIXED_PARTS} items`);
  }
  raw.forEach((entry: unknown, i) => {
    const at = `fixedParts[${i}]`;
    const { role, label, hex, materialMatch } = requireObject(entry, at);
    if (typeof role !== 'string' || textLength(role) < 1 || textLength(role) > 48) {
      throw new InvalidExtras(`${at}.role must be 1..48 characters`);
    }
    if (label != null && (typeof label !== 'string' || textLength(label) > 64)) {
      throw new InvalidExtras(`${at}.label must be at most 64 characters`);
    }
    requireHex(hex, `${at}.hex`);
    // The server reads every empty value as "no match list".
    const empty = !materialMatch
      || (typeof materialMatch === 'object' && !Array.isArray(materialMatch) && !Object.keys(materialMatch).length);
    if (empty) return;
    if (!Array.isArray(materialMatch) || materialMatch.length > 16
      || !materialMatch.every((token) => typeof token === 'string' && textLength(token) >= 1 && textLength(token) <= 64)) {
      throw new InvalidExtras(`${at}.materialMatch must be a list of up to 16 non-empty strings`);
    }
  });
  return raw.length;
}

/** Optional colorways and fixed parts on `mate_primary.extras`; null when the model declares neither. */
export function caseFinishesCheck(extras: Record<string, unknown> | undefined): GlbValidationCheck | null {
  const finishes = extras?.finishes ?? null;
  const fixedParts = extras?.fixedParts ?? null;
  if (finishes === null && fixedParts === null) return null;
  const check = { id: 'finishes', label: '색상 팔레트' };
  try {
    const labels = finishes === null ? [] : parseFinishes(finishes);
    const fixed = fixedParts === null ? 0 : checkFixedParts(fixedParts);
    const summary = [
      ...(labels.length ? [`${labels.length}종 (${labels.slice(0, 4).join(', ')}${labels.length > 4 ? '…' : ''})`] : []),
      ...(fixed ? [`고정 파츠 ${fixed}개`] : []),
    ];
    return { ...check, severity: 'pass', detail: summary.join(' / ') };
  } catch (err) {
    if (!(err instanceof InvalidExtras)) throw err;
    return { ...check, severity: 'fail', detail: err.message };
  }
}
