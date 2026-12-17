import { CASE_IDS } from '../engine/types';
import { getCaseDefinition } from '../engine/caseRegistry';
import { CATEGORY_LABELS } from '../engine/hardwareCatalog';
import type { BuildSelection, CaseId, HardwareCatalogItem, PartCategory } from '../engine/types';
import { parseInitialStateFromUrl } from './studioConfig';

const PART_CATEGORIES: readonly PartCategory[] = ['mobo', 'ram', 'gpu', 'psu', 'cooler', 'fan_top', 'fan_rear'];

export interface StudioDeepLinkQuery {
  caseId: CaseId | null;
  partIds: string[];
  wikiTitles: string[];
  filterTemplate: string | null;
}

export interface DeepLinkCaseRef {
  id: string;
  name: string;
  wikiTitle?: string | null;
  wikiAliases?: string[] | null;
}

export interface ResolvedPartHit {
  title: string;
  id?: string | null;
  kind?: 'case' | 'part' | null;
  category?: string | null;
}

/** Two deep-link parts competing for one category: `droppedId` was overwritten by `keptId`. */
export interface CategoryConflict {
  category: PartCategory;
  keptId: string;
  keptName: string;
  droppedId: string;
  droppedName: string;
}

export interface ResolvedStudioLink {
  caseId: CaseId;
  selection: BuildSelection;
  filterTemplate: string | null;
  unresolvedTitles: string[];
  /** `?part=` / `?parts=` ids that are not in the catalog (silently ignored otherwise). */
  unresolvedPartIds: string[];
  categoryConflicts: CategoryConflict[];
}

/** Records a requested part; a different part already requested for the same category is a conflict. */
function requestPart(
  requested: Partial<Record<PartCategory, HardwareCatalogItem>>,
  conflicts: CategoryConflict[],
  part: HardwareCatalogItem,
): void {
  const previous = requested[part.category];
  if (previous && previous.id !== part.id) {
    conflicts.push({
      category: part.category,
      keptId: part.id,
      keptName: part.name,
      droppedId: previous.id,
      droppedName: previous.name,
    });
  }
  requested[part.category] = part;
}

export function formatCategoryConflicts(conflicts: readonly CategoryConflict[]): string | null {
  if (!conflicts.length) return null;
  const rows = conflicts.map((c) =>
    `${CATEGORY_LABELS[c.category]}: ${cleanName(c.droppedName)} 대신 ${cleanName(c.keptName)} 적용`);
  return `같은 카테고리 부품이 여러 개 지정되어 마지막 항목만 적용했습니다 · ${rows.join(' / ')}`;
}

function cleanName(name: string): string {
  return name.replace(/\s*★\s*/g, ' ').trim();
}

export function parseStudioDeepLink(search: string): StudioDeepLinkQuery {
  const params = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search);
  return {
    caseId: asCaseId(params.get('case')),
    partIds: unique([...splitList(params.get('part')), ...splitList(params.get('parts'))]),
    wikiTitles: unique([...splitList(params.get('wiki')), ...splitList(params.get('wikis'))]),
    filterTemplate: params.get('filter')?.trim() || null,
  };
}

export function wikiArticleHref(wikiUrl?: string | null, wikiTitle?: string | null): string | null {
  if (wikiUrl && /^https?:\/\//i.test(wikiUrl.trim())) return wikiUrl.trim();
  const title = wikiTitle?.trim();
  if (!title) return null;
  return `https://sffwiki.org/index.php/${encodeURIComponent(title.replace(/ /g, '_'))}`;
}

export function filterCompareHref(template?: string | null): string {
  const group = template?.trim();
  if (!group) return '/filter-extension/';
  return `/filter-extension/?group=${encodeURIComponent(group)}`;
}

export function filterReturnHref(template?: string | null): string | null {
  const group = template?.trim();
  if (!group) return null;
  return filterCompareHref(group);
}

function splitList(raw: string | null): string[] {
  if (!raw) return [];
  return raw.split(',').map((part) => part.trim()).filter(Boolean);
}

function unique(values: string[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const value of values) {
    const key = value.toLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(value);
  }
  return out;
}

function asCaseId(id: string | null | undefined): CaseId | null {
  const trimmed = id?.trim();
  return CASE_IDS.includes(trimmed as CaseId) ? (trimmed as CaseId) : null;
}

function asCategory(value: string | null | undefined): PartCategory | null {
  return PART_CATEGORIES.includes(value as PartCategory) ? (value as PartCategory) : null;
}

export function normalizeCatalogKey(value: string): string {
  return value
    .normalize('NFKC')
    .toLowerCase()
    .replace(/[_+/]+/g, ' ')
    .replace(/[^a-z0-9가-힣.+]+/gi, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function keysOf(values: Array<string | null | undefined>): string[] {
  const out: string[] = [];
  for (const value of values) {
    if (!value) continue;
    const key = normalizeCatalogKey(value);
    if (key) out.push(key);
  }
  return out;
}

export function resolvePartsLocally(
  titles: readonly string[],
  catalog: readonly HardwareCatalogItem[],
  cases: readonly DeepLinkCaseRef[],
): { caseId: CaseId | null; selection: Partial<BuildSelection>; unresolved: string[]; matched: HardwareCatalogItem[] } {
  const selection: Partial<BuildSelection> = {};
  const matched: HardwareCatalogItem[] = [];
  let caseId: CaseId | null = null;
  const unresolved: string[] = [];
  for (const title of titles) {
    const key = normalizeCatalogKey(title);
    const caseHit = cases.find((entry) => keysOf([entry.id, entry.name, entry.wikiTitle, ...(entry.wikiAliases ?? [])]).includes(key));
    const caseFromHit = asCaseId(caseHit?.id);
    if (caseFromHit) {
      caseId = caseFromHit;
      continue;
    }
    const part = catalog.find((item) => keysOf([
      item.id, item.name, item.wikiTitle, ...(item.wikiAliases ?? []),
    ]).includes(key));
    if (!part) {
      unresolved.push(title);
      continue;
    }
    selection[part.category] = part.id;
    matched.push(part);
  }
  return { caseId, selection, unresolved, matched };
}

function applyHit(
  hit: ResolvedPartHit,
  catalog: readonly HardwareCatalogItem[],
  cases: readonly DeepLinkCaseRef[],
): { caseId: CaseId | null; part: HardwareCatalogItem | null } {
  const id = hit.id?.trim() || '';
  const fromCatalog = id ? catalog.find((item) => item.id === id) ?? null : null;
  if (fromCatalog) return { caseId: null, part: fromCatalog };
  const caseId = asCaseId(id) ?? (hit.kind === 'case' ? asCaseId(hit.id) : null);
  if (caseId) return { caseId, part: null };
  const namedCase = cases.find((entry) => entry.id === id || normalizeCatalogKey(entry.name) === normalizeCatalogKey(hit.title));
  const namedCaseId = asCaseId(namedCase?.id);
  if (hit.kind === 'case' && namedCaseId) return { caseId: namedCaseId, part: null };
  const category = asCategory(hit.category);
  if (category && id) {
    const typed = catalog.find((item) => item.id === id && item.category === category);
    if (typed) return { caseId: null, part: typed };
  }
  return { caseId: null, part: null };
}

export async function resolveStudioQuery(
  search: string,
  catalog: readonly HardwareCatalogItem[],
  cases: readonly DeepLinkCaseRef[],
  resolveTitles: (titles: string[]) => Promise<ResolvedPartHit[] | null> = async () => null,
): Promise<ResolvedStudioLink> {
  const base = parseInitialStateFromUrl(search, () => false, [...catalog]);
  const query = parseStudioDeepLink(search);
  let caseId: CaseId = query.caseId ?? base.config.caseId;
  let selection: BuildSelection = {
    ...getCaseDefinition(caseId).defaultSelection,
    ...base.selection,
  };
  if (query.caseId && query.caseId !== base.config.caseId) {
    selection = { ...getCaseDefinition(query.caseId).defaultSelection, ...base.selection };
    caseId = query.caseId;
  }

  const local = query.wikiTitles.length
    ? resolvePartsLocally(query.wikiTitles, catalog, cases)
    : { caseId: null, selection: {} as Partial<BuildSelection>, unresolved: [] as string[], matched: [] as HardwareCatalogItem[] };
  let unresolved = [...local.unresolved];
  let titleCase = local.caseId;
  let titleParts: HardwareCatalogItem[] = [...local.matched];

  if (query.wikiTitles.length) {
    let hits: ResolvedPartHit[] | null = null;
    try {
      hits = await resolveTitles(query.wikiTitles);
    } catch {
      hits = null;
    }
    if (hits) {
      titleCase = null;
      titleParts = [];
      unresolved = [];
      const useLocalFallback = (title: string) => {
        const fallback = resolvePartsLocally([title], catalog, cases);
        if (fallback.caseId) titleCase = fallback.caseId;
        titleParts.push(...fallback.matched);
        unresolved.push(...fallback.unresolved);
      };
      query.wikiTitles.forEach((title, index) => {
        const hit = hits!.find((item) => normalizeCatalogKey(item.title) === normalizeCatalogKey(title)) ?? hits![index];
        if (!hit || hit.id == null && hit.kind == null) {
          useLocalFallback(title);
          return;
        }
        const applied = applyHit({ ...hit, title: hit.title || title }, catalog, cases);
        if (!applied.caseId && !applied.part) {
          useLocalFallback(title);
          return;
        }
        if (applied.caseId) titleCase = applied.caseId;
        if (applied.part) titleParts.push(applied.part);
      });
    }
  }

  if (!query.caseId && titleCase && titleCase !== caseId) {
    caseId = titleCase;
    selection = { ...getCaseDefinition(caseId).defaultSelection };
  }

  // Later requests win (wiki titles < `?part(s)=` < `?cooler=`); every overwrite is reported back to the user.
  const requested: Partial<Record<PartCategory, HardwareCatalogItem>> = {};
  const categoryConflicts: CategoryConflict[] = [];
  for (const part of titleParts) requestPart(requested, categoryConflicts, part);

  const unresolvedPartIds: string[] = [];
  for (const id of query.partIds) {
    const part = catalog.find((item) => item.id === id);
    if (part) requestPart(requested, categoryConflicts, part);
    else unresolvedPartIds.push(id);
  }
  const coolerId = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search).get('cooler')?.trim();
  const cooler = coolerId ? catalog.find((item) => item.id === coolerId && item.category === 'cooler') : undefined;
  if (cooler) requestPart(requested, categoryConflicts, cooler);

  for (const part of Object.values(requested)) selection = { ...selection, [part.category]: part.id };

  return {
    caseId,
    selection,
    filterTemplate: query.filterTemplate,
    unresolvedTitles: unresolved,
    unresolvedPartIds,
    categoryConflicts,
  };
}
