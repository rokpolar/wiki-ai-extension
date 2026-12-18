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

export type SubmissionStatus = 'pending' | 'approved' | 'rejected';
export type SubmissionType = 'new' | 'update';
export type SubmissionSource = 'web_upload' | 'gpt_plugin';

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
  if (signal?.aborted) controller.abort();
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
