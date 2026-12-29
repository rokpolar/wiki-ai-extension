import type {
  BuildSelection,
  CaseFinishSpec,
  CaseFixedPartSpec,
  CaseId,
  CaseSpineModeSpec,
  CompatibilityNotice,
  HardwareCatalogItem,
  LedProfileSpec,
  PartCategory,
  SpineSlotMode,
  StudioConfig,
} from '../engine/domain/types';
import { fetchJson } from './client';

export interface RemoteCaseSpineLimits extends CaseSpineModeSpec {}

export interface RemoteCaseSpec {
  id: CaseId;
  name: string;
  brand: string;
  subtitle: string;
  layout: 'direct' | 'sandwich';
  volumeL: number;
  dimensionsMm: number[];
  maxGpuLengthMm: number;
  maxGpuSlots: number;
  maxCoolerHeightMm: number;
  supportedMotherboards?: string[];
  fanSupport?: Record<string, Array<number | number[]>>;
  supportedPsuInterfaces?: string[];
  maxGpuThicknessMm?: number | null;
  supportedPsuFormFactors: string[];
  supportedCategories: PartCategory[];
  defaultFinish: StudioConfig['caseFinish'];
  finishes?: CaseFinishSpec[];
  fixedParts?: CaseFixedPartSpec[];
  defaultLed?: LedProfileSpec | null;
  appearanceSource?: 'seed' | 'wiki-rules' | 'wiki-llm' | 'model';
  defaultSelection: BuildSelection;
  spineModes?: RemoteCaseSpineLimits[];
  defaultSpineSlot?: SpineSlotMode;
  radSupportMm?: number[];
  maxRadiatorStackMm?: number | null;
  glbUrl?: string;
  previewUrl?: string | null;
  wikiTitle?: string;
  wikiAliases?: string[];
  wikiUrl?: string;
}

export interface RemoteCatalogResponse {
  source: 'seed' | 'sffwiki+seed';
  cases: RemoteCaseSpec[];
  parts: HardwareCatalogItem[];
}

export interface RemoteCompatibilityRequest {
  caseId: CaseId;
  spineSlotMode?: SpineSlotMode;
  selection: BuildSelection;
}

export interface RemoteCompatibilityResponse {
  caseId: CaseId;
  spineSlotMode?: SpineSlotMode | null;
  effectiveMaxCoolerMm: number;
  effectiveMaxGpuSlots: number;
  notices: CompatibilityNotice[];
  disclaimer: string;
}

export interface AssetLookupResponse {
  found: boolean;
  kind?: 'case' | 'part' | null;
  id?: string | null;
  name?: string | null;
  brand?: string | null;
  category?: string | null;
  wikiTitle?: string | null;
  wikiUrl?: string | null;
  glbUrl?: string | null;
  radiatorGlbUrl?: string | null;
  fileSizeBytes?: number | null;
  previewUrl?: string | null;
  dimensionsMm?: number[] | null;
  finishes?: CaseFinishSpec[];
  fixedParts?: CaseFixedPartSpec[];
  embedUrl?: string | null;
  studioUrl?: string | null;
}

export interface ResolvedProduct {
  id: string;
  kind: 'case' | 'part';
  category: 'case' | PartCategory;
  wikiTitle: string;
}

export interface ResolvePartsResponse {
  /** Keyed by the requested title, exactly as it was sent. */
  resolved: Record<string, ResolvedProduct>;
  unresolved: string[];
}

export async function fetchCatalog(): Promise<RemoteCatalogResponse> {
  return await fetchJson<RemoteCatalogResponse>('/api/studio/catalog');
}

export async function evaluateCompatibilityRemote(
  req: RemoteCompatibilityRequest
): Promise<RemoteCompatibilityResponse> {
  return await fetchJson<RemoteCompatibilityResponse>('/api/studio/compatibility', {
    method: 'POST',
    body: JSON.stringify(req),
  });
}

/** Titles may contain commas, so each one is sent as its own `title` parameter. */
export async function resolvePartsByTitles(titles: string[]): Promise<ResolvePartsResponse> {
  const unique = [...new Set(titles.map((title) => title.trim()).filter(Boolean))];
  if (unique.length === 0) return { resolved: {}, unresolved: [] };
  const qs = new URLSearchParams();
  for (const title of unique) qs.append('title', title);
  return await fetchJson<ResolvePartsResponse>(`/api/studio/resolve-parts?${qs.toString()}`);
}

export async function lookupAssetByPage(
  title: string,
  signal?: AbortSignal
): Promise<AssetLookupResponse> {
  const qs = new URLSearchParams({ title }).toString();
  return await fetchJson<AssetLookupResponse>(`/api/studio/asset-by-page?${qs}`, { signal });
}
