import { assetUrl } from '../engine/assetUrl';
import type {
  AirflowConfig,
  BuildSelection,
  CameraPose,
  CaseFinishSpec,
  CaseFixedPartSpec,
  CaseId,
  CompatibilityNotice,
  HardwareCatalogItem,
  LedProfileSpec,
  PartCategory,
  PartFinishId,
  SpineSlotMode,
  StudioConfig,
} from '../engine/types';

export interface RemoteCaseSpineLimits {
  spineSlot: SpineSlotMode;
  maxCoolerHeightMm: number;
  maxGpuThicknessMm: number;
  maxGpuSlots: number;
}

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

export interface SavedBuildPayload {
  schemaVersion: 1;
  title: string;
  author?: string;
  note?: string;
  thumbnail?: string | null;
  caseId: CaseId;
  spineSlotMode?: SpineSlotMode | null;
  selection: BuildSelection;
  partFinishes: Partial<Record<PartCategory, PartFinishId>>;
  studioConfig: StudioConfig;
  airflow: AirflowConfig;
  cameraPose?: CameraPose | null;
}

export interface SavedBuildRecord {
  id: string;
  createdAt: string;
  views: number;
  likes: number;
  payload: SavedBuildPayload;
}

export type GallerySort = 'latest' | 'popular';

export interface SavedBuildSummary {
  id: string;
  createdAt: string;
  title: string;
  author: string;
  note: string;
  caseId: CaseId;
  spineSlotMode?: SpineSlotMode | null;
  caseFinish?: string | null;
  preset?: string | null;
  selection: BuildSelection;
  thumbnail?: string | null;
  views: number;
  likes: number;
}

export interface BuildListResponse {
  items: SavedBuildSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface BuildLikeResponse {
  id: string;
  likes: number;
  alreadyLiked?: boolean;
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

const REQUEST_TIMEOUT_MS = 6000;

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const externalSignal = init?.signal;
  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort();
    } else {
      externalSignal.addEventListener('abort', onExternalAbort, { once: true });
    }
  }
  const timer = window.setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    const res = await fetch(assetUrl(url), {
      ...init,
      signal: controller.signal,
      headers: {
        'Content-Type': 'application/json',
        ...(init?.headers ?? {}),
      },
    });
    if (!res.ok) {
      let detail = `${res.status} ${res.statusText}`;
      try {
        const body = (await res.json()) as { detail?: unknown };
        if (typeof body.detail === 'string') detail = body.detail;
      } catch {
        // ignore JSON parse failure on error body
      }
      throw new Error(detail);
    }
    return (await res.json()) as T;
  } finally {
    window.clearTimeout(timer);
    if (externalSignal) {
      externalSignal.removeEventListener('abort', onExternalAbort);
    }
  }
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

export async function saveBuild(payload: SavedBuildPayload): Promise<SavedBuildRecord> {
  return await fetchJson<SavedBuildRecord>('/api/studio/builds', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function loadBuild(
  buildId: string,
  countView = false
): Promise<SavedBuildRecord> {
  const qs = countView ? '?countView=true' : '';
  return await fetchJson<SavedBuildRecord>(
    `/api/studio/builds/${encodeURIComponent(buildId)}${qs}`
  );
}

export async function listBuilds(
  params?: {
    caseId?: CaseId | 'all';
    q?: string;
    sort?: GallerySort;
    limit?: number;
    offset?: number;
  },
  signal?: AbortSignal
): Promise<BuildListResponse> {
  const sp = new URLSearchParams();
  if (params?.caseId && params.caseId !== 'all') sp.set('caseId', params.caseId);
  if (params?.q && params.q.trim()) sp.set('q', params.q.trim());
  if (params?.sort) sp.set('sort', params.sort);
  if (params?.limit != null) sp.set('limit', String(params.limit));
  if (params?.offset != null) sp.set('offset', String(params.offset));
  const qs = sp.toString();
  return await fetchJson<BuildListResponse>(`/api/studio/builds${qs ? `?${qs}` : ''}`, { signal });
}

export async function likeBuild(buildId: string): Promise<BuildLikeResponse> {
  return await fetchJson<BuildLikeResponse>(
    `/api/studio/builds/${encodeURIComponent(buildId)}/like`,
    { method: 'POST' }
  );
}

export async function lookupAssetByPage(
  title: string,
  signal?: AbortSignal
): Promise<AssetLookupResponse> {
  const qs = new URLSearchParams({ title }).toString();
  return await fetchJson<AssetLookupResponse>(`/api/studio/asset-by-page?${qs}`, { signal });
}
