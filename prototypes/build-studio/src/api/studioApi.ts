import type { AssetCompatRules, GlbValidationCheck, GlbValidationMetrics, SandboxAssetCategory } from '../engine/glbValidator';
import { assetUrl } from '../engine/assetUrl';
import type {
  AirflowConfig,
  BuildSelection,
  CameraPose,
  CaseFinishSpec,
  CaseFixedPartSpec,
  CaseId,
  CaseSpineModeSpec,
  CompatibilityNotice,
  HardwareCatalogItem,
  LedProfileSpec,
  PartCategory,
  PartFinishId,
  SpineSlotMode,
  StudioConfig,
} from '../engine/types';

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

async function fetchJson<T>(url: string, init?: RequestInit, timeout = REQUEST_TIMEOUT_MS): Promise<T> {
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
  const timer = window.setTimeout(() => controller.abort(), timeout);
  try {
    const res = await fetch(assetUrl(url), {
      credentials: 'same-origin',
      ...init,
      signal: controller.signal,
      headers: {
        ...(init?.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
        'X-Studio-Client': 'web',
        ...(init?.headers ?? {}),
      },
    });
    if (!res.ok) {
      let detail = `${res.status} ${res.statusText}`;
      let structured: ErrorDetail | undefined;
      try {
        const body = (await res.json()) as { detail?: unknown };
        if (typeof body.detail === 'string') detail = body.detail;
        else if (body.detail && typeof body.detail === 'object' && !Array.isArray(body.detail)) {
          structured = body.detail as ErrorDetail;
        }
      } catch {
        // ignore JSON parse failure on error body
      }
      throw new StudioApiError(structured?.message || detail, structured, res.status);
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

export interface ResolvedPartHit {
  title: string;
  id?: string | null;
  kind?: 'case' | 'part' | null;
  category?: string | null;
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

type Vector = [number, number, number];

interface WikiMatch {
  wikiTitle: string;
  source: string;
  matchedId?: string | null;
  hasExistingModel: boolean;
  specs: Record<string, unknown>;
}

export interface WikiPageVerification extends WikiMatch {
  exists: boolean;
  wikiUrl?: string | null;
  createUrl?: string | null;
  reason?: string | null;
  matchedKind?: 'case' | 'part' | null;
  existingGlbUrl?: string | null;
  existingPreviewUrl?: string | null;
  existingRenderJobId?: string | null;
}

export interface WikiSearchItem extends WikiMatch {
  wikiUrl: string;
  category?: SandboxAssetCategory | null;
  kind: 'case' | 'part' | 'page';
  brand: string;
  existingGlbUrl?: string | null;
  existingPreviewUrl?: string | null;
}

export interface WikiSearchResponse { items: WikiSearchItem[] }

export interface WikiModelAuditResponse {
  totalModels: number;
  validModels: number;
  missingWikiCount: number;
  allLinked: boolean;
  items: Array<{
    id: string;
    kind: 'case' | 'part';
    wikiTitle: string | null;
    wikiUrl: string | null;
    valid: boolean;
  }>;
}

export type SubmissionStatus = 'pending' | 'approved' | 'rejected';
export type SubmissionType = 'new' | 'update';
export type SubmissionSource = 'web_upload' | 'gpt_plugin';

interface ServerValidation {
  category: SandboxAssetCategory;
  verdict: 'pass' | 'warn' | 'fail';
  eligibleForSubmission: boolean;
  checks: GlbValidationCheck[];
  metrics: Omit<GlbValidationMetrics, 'maxTexturePx'> & {
    standardMaterialCount: number;
    materialIssues: string[];
    nonUnitScaleNodes: number;
  };
}

export interface ModelSubmission {
  id: string;
  status: SubmissionStatus;
  createdAt: string;
  reviewedAt?: string | null;
  reviewNote: string;
  publishedGlbUrl?: string | null;
  sha256: string;
  fileName: string;
  fileSizeBytes: number;
  category: SandboxAssetCategory;
  wikiTitle: string;
  wikiUrl: string;
  partId?: string | null;
  author: string;
  verifiedAuthor?: boolean;
  wikiUserId?: number | null;
  submissionType?: SubmissionType;
  sourceChannel?: SubmissionSource;
  renderJobId?: string | null;
  replacedGlbUrl?: string | null;
  wikiPageMissing?: boolean;
  note: string;
  license: string;
  previewThumbnail?: string | null;
  suggestedRotDeg?: Vector | null;
  suggestedOffsetMm?: Vector | null;
  validation: ServerValidation;
}

export interface SubmissionListResponse {
  items: ModelSubmission[];
  total: number;
  limit: number;
  offset: number;
}

export interface SubmitCommunityModelParams {
  file: File;
  category: SandboxAssetCategory;
  wikiTitle: string;
  author?: string;
  note?: string;
  license?: string;
  partId?: string;
  previewThumbnail?: string;
  suggestedRotDeg?: Vector;
  suggestedOffsetMm?: Vector;
  submissionType?: SubmissionType;
  sourceChannel?: SubmissionSource;
}

interface ErrorDetail {
  code?: string;
  message?: string;
  createUrl?: string;
  loginUrl?: string;
  signupUrl?: string;
  existingGlbUrl?: string | null;
  validation?: Partial<ServerValidation>;
}

export const STUDIO_AUTH_ERROR_CODES = [
  'login_required',
  'approval_pending',
  'account_blocked',
  'auth_unavailable',
  'csrf_failed',
] as const;
export type StudioAuthReason = (typeof STUDIO_AUTH_ERROR_CODES)[number];

export class StudioApiError extends Error {
  readonly code?: string;
  readonly status?: number;
  readonly createUrl?: string;
  readonly loginUrl?: string;
  readonly signupUrl?: string;
  readonly existingGlbUrl?: string | null;
  readonly validation?: Partial<ServerValidation>;

  constructor(message: string, detail?: ErrorDetail, status?: number) {
    super(message);
    this.code = detail?.code;
    this.status = status;
    this.createUrl = detail?.createUrl;
    this.loginUrl = detail?.loginUrl;
    this.signupUrl = detail?.signupUrl;
    this.existingGlbUrl = detail?.existingGlbUrl;
    this.validation = detail?.validation;
  }

  get isAuthError(): boolean {
    return (STUDIO_AUTH_ERROR_CODES as readonly string[]).includes(this.code ?? '');
  }
}

/** SFFWiki login state for the current browser (GET /api/studio/me). */
export interface StudioAuthStatus {
  authenticated: boolean;
  username: string | null;
  userId: number | null;
  groups: string[];
  /** Logged in and not blocked (pending accounts may submit to the review queue). */
  canUpload: boolean;
  /** Approved member: validated uploads are published immediately. */
  canPublishImmediately?: boolean;
  pending: boolean;
  blocked: boolean;
  reason: StudioAuthReason | null;
  authRequired?: boolean;
  authUnavailable?: boolean;
  loginUrl: string;
  signupUrl: string;
}

export function fetchStudioMe(signal?: AbortSignal) {
  return fetchJson<StudioAuthStatus>('/api/studio/me', { signal, cache: 'no-store' });
}

function query(params: Record<string, string | number | undefined>) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) search.set(key, String(value));
  }
  return search.size ? '?' + search : '';
}

export function searchWikiPages(q: string, category?: SandboxAssetCategory, limit = 15, signal?: AbortSignal) {
  return fetchJson<WikiSearchResponse>('/api/studio/wiki/search' + query({ q, category, limit }), { signal });
}

export function verifyWikiPage(title: string, category?: SandboxAssetCategory, signal?: AbortSignal) {
  return fetchJson<WikiPageVerification>('/api/studio/wiki/verify' + query({ title, category }), { signal });
}

export function fetchSpecRules(signal?: AbortSignal) {
  return fetchJson<AssetCompatRules>('/api/studio/spec-rules', { signal });
}

export function submitCommunityModel(params: SubmitCommunityModelParams) {
  const body = new FormData();
  for (const [key, value] of Object.entries(params)) {
    if (value != null) body.append(key, Array.isArray(value) ? JSON.stringify(value) : value);
  }
  return fetchJson<ModelSubmission>('/api/studio/submissions', { method: 'POST', body }, 30000);
}

export function listModelSubmissions(params: {
  status?: SubmissionStatus; category?: SandboxAssetCategory; q?: string; limit?: number; offset?: number;
} = {}, signal?: AbortSignal, adminToken?: string) {
  const headers = adminToken ? { 'X-Studio-Admin-Token': adminToken } : undefined;
  return fetchJson<SubmissionListResponse>('/api/studio/submissions' + query(params), { signal, headers });
}

export function reviewModelSubmission(id: string, action: 'approve' | 'reject', adminToken: string, reviewNote = '') {
  return fetchJson<ModelSubmission>(`/api/studio/submissions/${encodeURIComponent(id)}/${action}`, {
    method: 'POST',
    headers: { 'X-Studio-Admin-Token': adminToken },
    body: JSON.stringify({ reviewNote }),
  });
}

/** Modeling formats converted to GLB by the Studio Blender worker; .glb is checked directly. */
export const CONVERTIBLE_MODEL_EXTENSIONS = ['.blend', '.fbx', '.obj', '.stl', '.ply', '.gltf'] as const;
export const ACCEPTED_MODEL_EXTENSIONS = ['.glb', ...CONVERTIBLE_MODEL_EXTENSIONS] as const;

export function modelFileExtension(name: string): string {
  const dot = name.lastIndexOf('.');
  return dot < 0 ? '' : name.slice(dot).toLowerCase();
}

export interface ConvertedModel {
  file: File;
  convertedFrom: string;
  autoMatePrimary: boolean;
}

/** POST /api/studio/convert → converted .glb as a File named after the source. */
export async function convertModelFile(
  file: File, category: SandboxAssetCategory, mountInterface?: string, signal?: AbortSignal,
): Promise<ConvertedModel> {
  const body = new FormData();
  body.append('file', file);
  body.append('category', category);
  if (mountInterface) body.append('mountInterface', mountInterface);
  const controller = new AbortController();
  const onAbort = () => controller.abort();
  signal?.addEventListener('abort', onAbort, { once: true });
  const timer = window.setTimeout(() => controller.abort(), 90000);
  try {
    const res = await fetch(assetUrl('/api/studio/convert'), {
      method: 'POST', body, credentials: 'same-origin', signal: controller.signal,
      headers: { 'X-Studio-Client': 'web' },
    });
    if (!res.ok) {
      let detail: ErrorDetail | undefined;
      let message = `${res.status} ${res.statusText}`;
      try {
        const payload = (await res.json()) as { detail?: unknown };
        if (typeof payload.detail === 'string') message = payload.detail;
        else if (payload.detail && typeof payload.detail === 'object') detail = payload.detail as ErrorDetail;
      } catch {
        // ignore
      }
      throw new StudioApiError(detail?.message || message, detail, res.status);
    }
    const blob = await res.blob();
    const stem = file.name.replace(/\.[^.]+$/, '').replace(/[^A-Za-z0-9._-]+/g, '_').slice(0, 80) || 'model';
    return {
      file: new File([blob], `${stem}.glb`, { type: 'model/gltf-binary' }),
      convertedFrom: res.headers.get('X-Converted-From') || modelFileExtension(file.name),
      autoMatePrimary: res.headers.get('X-Auto-Mate-Primary') === 'true',
    };
  } finally {
    window.clearTimeout(timer);
    signal?.removeEventListener('abort', onAbort);
  }
}
