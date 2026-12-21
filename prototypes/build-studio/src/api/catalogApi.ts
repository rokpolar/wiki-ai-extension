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
  supportedPsuInterfaces?: string[];
  maxGpuThicknessMm?: number | null;
  supportedPsuFormFactors: string[];
  supportedCategories: PartCategory[];
  defaultFinish: StudioConfig['caseFinish'];
  finishes?: CaseFinishSpec[];
  fixedParts?: CaseFixedPartSpec[];
  defaultLed?: LedProfileSpec | null;
  appearanceSource?: 'seed' | 'wiki-rules' | 'wiki-llm';
  defaultSelection: BuildSelection;
  spineModes?: RemoteCaseSpineLimits[];
  defaultSpineSlot?: SpineSlotMode;
  radSupportMm?: number[];
  maxRadiatorStackMm?: number | null;
  glbUrl?: string;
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

export interface ResolvedPartHit {
  title: string;
  id?: string | null;
  kind?: 'case' | 'part' | null;
  category?: string | null;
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

export async function resolvePartsByTitles(titles: string[]): Promise<ResolvedPartHit[]> {
  const unique = [...new Set(titles.map((title) => title.trim()).filter(Boolean))];
  if (unique.length === 0) return [];
  const qs = new URLSearchParams({ titles: unique.join(',') });
  const data = await fetchJson<ResolvedPartHit[] | { items?: ResolvedPartHit[] }>(
    `/api/studio/resolve-parts?${qs.toString()}`,
  );
  if (Array.isArray(data)) return data;
  return data.items ?? [];
}

export async function lookupAssetByPage(
  title: string,
  signal?: AbortSignal
): Promise<AssetLookupResponse> {
  const qs = new URLSearchParams({ title }).toString();
  return await fetchJson<AssetLookupResponse>(`/api/studio/asset-by-page?${qs}`, { signal });
}
