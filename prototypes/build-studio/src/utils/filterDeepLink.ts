import { CASE_IDS } from '../engine/domain/types';
import { getCaseDefinition } from '../engine/domain/caseRegistry';
import { resolveCaseDefaultSelection } from '../engine/domain/defaultBuildSelection';
import { createTranslator, translateCategory, type Locale } from '../i18n';
import type { ResolvedProduct, ResolvePartsResponse } from '../api/catalogApi';
import type { BuildSelection, CaseId, HardwareCatalogItem, PartCategory } from '../engine/domain/types';
import { parseInitialStateFromUrl } from './studioConfig';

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
  defaultSelection?: Partial<BuildSelection> | null;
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
  /** Categories explicitly requested by URL (`?wiki=`, `?part(s)=`, `?cooler=`). */
  explicitCategories: PartCategory[];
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

export function formatCategoryConflicts(conflicts: readonly CategoryConflict[], locale: Locale = 'ko'): string | null {
  if (!conflicts.length) return null;
  const t = createTranslator(locale);
  const rows = conflicts.map((c) =>
    t('notice.categoryConflictItem', {
      category: translateCategory(c.category, locale),
      dropped: cleanName(c.droppedName),
      kept: cleanName(c.keptName),
    }));
  return t('notice.categoryConflicts', { rows: rows.join(' / ') });
}

function cleanName(name: string): string {
  return name.replace(/\s*★\s*/g, ' ').trim();
}

/** `wiki` holds one title per parameter and may contain commas; only the older `wikis` is a comma list. */
export function parseStudioDeepLink(search: string): StudioDeepLinkQuery {
  const params = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search);
  return {
    caseId: asCaseId(params.get('case')),
    partIds: unique([...splitList(params.get('part')), ...splitList(params.get('parts'))]),
    wikiTitles: unique([
      ...params.getAll('wiki').map((title) => title.trim()).filter(Boolean),
      ...params.getAll('wikis').flatMap(splitList),
    ]),
    filterTemplate: params.get('filter')?.trim() || null,
  };
}

export function filterCompareHref(template?: string | null): string {
  const group = template?.trim();
  if (!group) return '/filter-extension/';
  return `/filter-extension/?g=${encodeURIComponent(group)}`;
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

/** The loaded product an API answer points at, or null when this session does not have it. */
function findResolved(
  product: ResolvedProduct,
  catalog: readonly HardwareCatalogItem[],
): { caseId: CaseId } | { part: HardwareCatalogItem } | null {
  if (product.kind === 'case') {
    const caseId = asCaseId(product.id);
    return caseId ? { caseId } : null;
  }
  const part = catalog.find((item) => item.id === product.id);
  return part ? { part } : null;
}

export async function resolveStudioQuery(
  search: string,
  catalog: readonly HardwareCatalogItem[],
  cases: readonly DeepLinkCaseRef[],
  resolveTitles: (titles: string[]) => Promise<ResolvePartsResponse | null> = async () => null,
): Promise<ResolvedStudioLink> {
  const base = parseInitialStateFromUrl(search, () => false, [...catalog]);
  const query = parseStudioDeepLink(search);
  const defaultsOf = (id: CaseId) => resolveCaseDefaultSelection(
    getCaseDefinition(id), catalog, cases.find((entry) => entry.id === id)?.defaultSelection);
  let caseId: CaseId = query.caseId ?? base.config.caseId;
  // `?part=` / `?cooler=` picks already in `base` are applied again below, on top of these defaults.
  let selection = defaultsOf(caseId);

  let titleCase: CaseId | null = null;
  const titleParts: HardwareCatalogItem[] = [];
  const unresolved: string[] = [];
  if (query.wikiTitles.length) {
    const answer = await resolveTitles(query.wikiTitles).catch(() => null);
    // Answers are matched by title only: a missing one must never take a neighbour's product.
    for (const title of query.wikiTitles) {
      const product = answer?.resolved && Object.hasOwn(answer.resolved, title) ? answer.resolved[title] : null;
      const found = product && findResolved(product, catalog);
      if (found) {
        if ('caseId' in found) titleCase = found.caseId;
        else titleParts.push(found.part);
        continue;
      }
      const local = resolvePartsLocally([title], catalog, cases);
      titleCase = local.caseId ?? titleCase;
      titleParts.push(...local.matched);
      unresolved.push(...local.unresolved);
    }
  }

  if (!query.caseId && titleCase && titleCase !== caseId) {
    caseId = titleCase;
    selection = defaultsOf(caseId);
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
    explicitCategories: Object.keys(requested) as PartCategory[],
  };
}
