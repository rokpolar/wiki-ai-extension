import { timedSignal } from './timedSignal';
import type { CaseFinishSpec, CaseFixedPartSpec } from '../engine/domain/types';
import type { AssetCompatRules, SandboxAssetCategory } from '../engine/domain/glbValidator';
import { assetUrl } from '../engine/core/assetUrl';
import {
  fetchJson,
  query,
  StudioApiError,
  type ErrorDetail,
  type ServerValidation,
  type StudioAuthReason,
  type Vector,
} from './client';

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

export type SubmissionStatus = 'draft' | 'pending' | 'approved' | 'rejected';
export type SubmissionType = 'new' | 'update';
export type SubmissionSource = 'web_upload' | 'gpt_plugin' | 'api_token';

export interface ModelSubmission {
  id: string;
  status: SubmissionStatus;
  createdAt: string;
  reviewedAt?: string | null;
  reviewNote: string;
  publishedGlbUrl?: string | null;
  /** Studio link (`/build-studio/?preview=<id>`) for checking a draft in 3D. */
  previewUrl?: string | null;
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

export interface SubmissionDiscardResponse {
  deleted: boolean;
  id: string;
}

export interface GlbValidateResponse {
  eligible: boolean;
  verdict: ServerValidation['verdict'];
  category: SandboxAssetCategory;
  wikiTitle?: string | null;
  wikiExists?: boolean | null;
  specDimensionsMm?: number[] | null;
  validation: ServerValidation;
}

export interface ModelDetailResponse {
  id: string;
  kind: 'case' | 'part';
  category?: SandboxAssetCategory | null;
  name: string;
  brand?: string | null;
  wikiTitle?: string | null;
  wikiUrl?: string | null;
  glbUrl?: string | null;
  radiatorGlbUrl?: string | null;
  previewUrl?: string | null;
  dimensionsMm?: number[];
  mountInterface?: string | null;
  source: 'seed' | 'community';
  owner?: string | null;
  latestSubmissionId?: string | null;
  /** Render job of the model being served; null for official and directly uploaded models. */
  renderJobId?: string | null;
  datumSpecVersion?: string;
  requiredNodes?: string[];
  activeRevision?: number | null;
  revisionCount?: number;
  /** The radiator of an AIO has its own history. */
  radiatorActiveRevision?: number | null;
  radiatorRevisionCount?: number;
  radiatorMountInterface?: string | null;
  finishes?: CaseFinishSpec[];
  fixedParts?: CaseFixedPartSpec[];
}

/** `radiator` is the `aio_rad` model of an AIO cooler; every other model is `primary`. */
export type AssetSlot = 'primary' | 'radiator';

/** One entry of a model's append-only publication history. */
export interface ModelRevision {
  partId: string;
  assetSlot?: AssetSlot;
  revision: number;
  submissionId: string;
  wikiTitle: string;
  category: SandboxAssetCategory;
  /** The submitter, or whoever rolled back to an older revision. */
  author: string;
  wikiUserId?: number | null;
  publishedGlbUrl: string;
  publishedPreviewUrl?: string | null;
  sha256: string;
  createdAt: string;
  active: boolean;
  rolledBackFrom?: number | null;
  note?: string;
}

export interface ModelRevisionListResponse {
  partId: string;
  activeRevision?: number | null;
  /** Newest first. */
  revisions: ModelRevision[];
}

export interface ModelRollbackRequest {
  targetRevision: number;
  note?: string;
  /** Defaults to `primary`. */
  assetSlot?: AssetSlot;
}

export interface ModelRollbackResponse {
  partId: string;
  revision: ModelRevision;
}

export type ModelDeleteSlot = 'all' | AssetSlot;

export interface ModelDeleteResponse {
  partId: string;
  removedSlots: AssetSlot[];
  /** False when an official model that the community model had replaced is served again. */
  unlistedFromCatalog: boolean;
  previousRevisions: Partial<Record<AssetSlot, number | null>>;
  note?: string;
}

export const API_TOKEN_SCOPES = ['models:read', 'models:validate', 'models:convert', 'models:submit'] as const;
export type ApiTokenScope = (typeof API_TOKEN_SCOPES)[number];

export interface ApiTokenSummary {
  id: string;
  name: string;
  prefix: string;
  scopes: ApiTokenScope[];
  createdAt: string;
  expiresAt?: string | null;
  lastUsedAt?: string | null;
  revokedAt?: string | null;
}

export interface ApiTokenCreateRequest {
  name: string;
  scopes: ApiTokenScope[];
  expiresInDays?: number | null;
}

export interface ApiTokenCreateResponse {
  /** Plaintext token. The server only stores its hash, so it is returned exactly once. */
  token: string;
  record: ApiTokenSummary;
}

export interface ApiTokenListResponse { tokens: ApiTokenSummary[] }

export interface ApiTokenRevokeResponse {
  revoked: boolean;
  id: string;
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
  /** Store as a private draft to check with `?preview=<id>` before publishing. */
  draft?: boolean;
}

/** SFFWiki login state for the current browser (GET /api/studio/me). */
export interface StudioAuthStatus {
  authenticated: boolean;
  username: string | null;
  userId: number | null;
  groups: string[];
  /** Logged in and not blocked (pending accounts may submit to the review queue), or a logged-out
   * browser when anonymous review-queue submissions are allowed. */
  canUpload: boolean;
  /** Approved member: validated uploads are published immediately. */
  canPublishImmediately?: boolean;
  /** Server-side non-GLB → GLB conversion (/convert); login-only when auth is required. */
  canConvert?: boolean;
  /** Approved wiki sysop/bureaucrat: may review the submission queue from this browser session. */
  isAdmin?: boolean;
  /** Logged-out browsers may submit .glb files to the pending review queue. */
  anonymousUploadAllowed?: boolean;
  /** Per-IP caps for logged-out submissions. */
  anonHourlyLimit?: number;
  anonDailyLimit?: number;
  pending: boolean;
  blocked: boolean;
  reason: StudioAuthReason | null;
  authRequired?: boolean;
  authUnavailable?: boolean;
  loginUrl: string;
  signupUrl: string;
}

const SESSION = { credentials: 'include' } as const;
const UPLOAD_TIMEOUT_MS = 30_000;
const CONVERSION_TIMEOUT_MS = 90_000;
/** Approval optimizes, stores and publishes the model; the proxy gives up at 120 s, so outlast it. */
export const REVIEW_TIMEOUT_MS = 130_000;

function modelForm(file: File, category: SandboxAssetCategory) {
  const body = new FormData();
  body.append('file', file);
  body.append('category', category);
  return body;
}

export function fetchStudioMe(signal?: AbortSignal) {
  return fetchJson<StudioAuthStatus>('/api/studio/me', { ...SESSION, signal, cache: 'no-store' });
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

export function submitCommunityModel({ draft, ...params }: SubmitCommunityModelParams) {
  const body = new FormData();
  for (const [key, value] of Object.entries(params)) {
    if (value != null) body.append(key, Array.isArray(value) ? JSON.stringify(value) : value);
  }
  if (draft) body.append('draft', 'true');
  return fetchJson<ModelSubmission>('/api/studio/submissions', {
    method: 'POST', ...SESSION, body,
  }, UPLOAD_TIMEOUT_MS);
}

export function listModelSubmissions(params: {
  status?: SubmissionStatus; category?: SandboxAssetCategory; q?: string; limit?: number; offset?: number;
} = {}, signal?: AbortSignal, adminToken?: string) {
  const headers = adminToken ? { 'X-Studio-Admin-Token': adminToken } : undefined;
  return fetchJson<SubmissionListResponse>('/api/studio/submissions' + query(params), { ...SESSION, signal, headers });
}

/** An empty `adminToken` reviews as the logged-in wiki administrator.
 * `targetPartId` picks the model when the server answers 409 `model_target_conflict`. */
export function reviewModelSubmission(
  id: string, action: 'approve' | 'reject', adminToken: string, reviewNote = '', targetPartId?: string,
) {
  return fetchJson<ModelSubmission>(`/api/studio/submissions/${encodeURIComponent(id)}/${action}`, {
    method: 'POST',
    ...SESSION,
    headers: adminToken ? { 'X-Studio-Admin-Token': adminToken } : undefined,
    body: JSON.stringify({ reviewNote, targetPartId }),
  }, REVIEW_TIMEOUT_MS);
}

export function listMySubmissions(
  params: { status?: SubmissionStatus; limit?: number; offset?: number } = {}, signal?: AbortSignal,
) {
  return fetchJson<SubmissionListResponse>('/api/studio/submissions/mine' + query(params), { ...SESSION, signal });
}

export function getSubmission(submissionId: string, signal?: AbortSignal) {
  return fetchJson<ModelSubmission>(`/api/studio/submissions/${encodeURIComponent(submissionId)}`, { ...SESSION, signal });
}

/** GLB download URL. Drafts are owner-only, so fetch it with `credentials: 'include'`. */
export function submissionFileUrl(submissionId: string): string {
  return assetUrl(`/api/studio/submissions/${encodeURIComponent(submissionId)}/file`);
}

/** Publishes a draft right away, or queues it for review when the account is still pending. */
export function publishDraftSubmission(submissionId: string, note?: string) {
  return fetchJson<ModelSubmission>(`/api/studio/submissions/${encodeURIComponent(submissionId)}/publish`, {
    method: 'POST', ...SESSION, body: JSON.stringify({ note: note ?? null }),
  }, UPLOAD_TIMEOUT_MS);
}

export function discardDraftSubmission(submissionId: string) {
  return fetchJson<SubmissionDiscardResponse>(`/api/studio/submissions/${encodeURIComponent(submissionId)}`, {
    method: 'DELETE', ...SESSION,
  });
}

export function getModelDetail(partId: string, signal?: AbortSignal) {
  return fetchJson<ModelDetailResponse>(`/api/studio/models/${encodeURIComponent(partId)}`, { ...SESSION, signal });
}

export function listModelRevisions(partId: string, signal?: AbortSignal, slot: AssetSlot = 'primary') {
  const query = slot === 'primary' ? '' : `?slot=${slot}`;
  return fetchJson<ModelRevisionListResponse>(
    `/api/studio/models/${encodeURIComponent(partId)}/revisions${query}`, { ...SESSION, signal });
}

/** Republishes an older revision as a new one; only the model's owner or an admin may do this. */
export function rollbackModelRevision(partId: string, body: ModelRollbackRequest) {
  return fetchJson<ModelRollbackResponse>(`/api/studio/models/${encodeURIComponent(partId)}/rollback`, {
    method: 'POST', ...SESSION, body: JSON.stringify(body),
  });
}

/** Takes a published model out of the public catalog. Files, revisions and the wiki page are kept. */
export function deletePublishedModel(partId: string, options: { slot?: ModelDeleteSlot; note?: string } = {}) {
  const query = new URLSearchParams({ slot: options.slot ?? 'all' });
  if (options.note) query.set('note', options.note);
  return fetchJson<ModelDeleteResponse>(`/api/studio/models/${encodeURIComponent(partId)}?${query}`, {
    method: 'DELETE', ...SESSION,
  });
}

/** Server-side dry run of the submission checks; nothing is stored. */
export function validateGlbFile(file: File, category: SandboxAssetCategory, wikiTitle?: string) {
  const body = modelForm(file, category);
  if (wikiTitle) body.append('wikiTitle', wikiTitle);
  return fetchJson<GlbValidateResponse>('/api/studio/validate', {
    method: 'POST', ...SESSION, body,
  }, UPLOAD_TIMEOUT_MS);
}

export function listApiTokens(signal?: AbortSignal) {
  return fetchJson<ApiTokenListResponse>('/api/studio/tokens', {
    signal, ...SESSION, cache: 'no-store',
  });
}

export function createApiToken(request: ApiTokenCreateRequest) {
  return fetchJson<ApiTokenCreateResponse>('/api/studio/tokens', {
    method: 'POST', ...SESSION, body: JSON.stringify(request),
  });
}

export function revokeApiToken(tokenId: string) {
  return fetchJson<ApiTokenRevokeResponse>(`/api/studio/tokens/${encodeURIComponent(tokenId)}`, {
    method: 'DELETE', ...SESSION,
  });
}

export interface ModelFinishesUpdateRequest {
  finishes?: Array<Partial<CaseFinishSpec> & { label: string; albedoHex: string }>;
  fixedParts?: CaseFixedPartSpec[];
  clear?: boolean;
}

export interface ModelFinishesResponse {
  partId: string;
  finishes: CaseFinishSpec[];
  fixedParts: CaseFixedPartSpec[];
  defaultFinish: string;
  source: 'seed' | 'wiki-rules' | 'wiki-llm' | 'model';
}

/** PUT /api/studio/models/{part_id}/finishes → set or clear custom/two-tone case finishes. */
export function updateCaseFinishes(
  partId: string, body: ModelFinishesUpdateRequest, signal?: AbortSignal,
): Promise<ModelFinishesResponse> {
  return fetchJson<ModelFinishesResponse>(`/api/studio/models/${encodeURIComponent(partId)}/finishes`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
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

async function conversionError(response: Response): Promise<StudioApiError> {
  const fallback = `${response.status} ${response.statusText}`;
  let detail: unknown;
  try {
    detail = (await response.json()).detail;
  } catch {
    // Non-JSON failures use the HTTP status.
  }
  const structured = detail && typeof detail === 'object' ? detail as ErrorDetail : undefined;
  const message = typeof detail === 'string' ? detail : structured?.message || fallback;
  return new StudioApiError(message, structured, response.status);
}

/** POST /api/studio/convert → converted .glb as a File named after the source. */
export async function convertModelFile(
  file: File, category: SandboxAssetCategory, mountInterface?: string, signal?: AbortSignal,
): Promise<ConvertedModel> {
  const body = modelForm(file, category);
  if (mountInterface) body.append('mountInterface', mountInterface);
  const request = timedSignal(signal, CONVERSION_TIMEOUT_MS);
  try {
    const res = await fetch(assetUrl('/api/studio/convert'), {
      method: 'POST', body, credentials: 'same-origin', signal: request.signal,
      headers: { 'X-Studio-Client': 'web' },
    });
    if (!res.ok) throw await conversionError(res);
    const blob = await res.blob();
    const stem = file.name.replace(/\.[^.]+$/, '').replace(/[^A-Za-z0-9._-]+/g, '_').slice(0, 80) || 'model';
    return {
      file: new File([blob], `${stem}.glb`, { type: 'model/gltf-binary' }),
      convertedFrom: res.headers.get('X-Converted-From') || modelFileExtension(file.name),
      autoMatePrimary: res.headers.get('X-Auto-Mate-Primary') === 'true',
    };
  } finally {
    request.dispose();
  }
}
