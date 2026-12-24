import type { GlbSocketMetadata } from '../engine/domain/glb/types';
import type { GlbValidationCheck, GlbValidationMetrics, SandboxAssetCategory } from '../engine/domain/glbValidator';
import { assetUrl } from '../engine/core/assetUrl';

export const REQUEST_TIMEOUT_MS = 6000;

export type Vector = [number, number, number];

export interface ServerValidation {
  category: SandboxAssetCategory;
  verdict: 'pass' | 'warn' | 'fail';
  eligibleForSubmission: boolean;
  checks: GlbValidationCheck[];
  metrics: Omit<GlbValidationMetrics, 'maxTexturePx'> & {
    standardMaterialCount: number;
    materialIssues: string[];
    nonUnitScaleNodes: number;
    /** Cases only; absent on submissions stored before these were extracted. */
    chassisLayout?: 'direct' | 'sandwich' | null;
    socketMetadata?: Record<string, GlbSocketMetadata>;
  };
}

export interface ErrorDetail {
  code?: string;
  message?: string;
  createUrl?: string;
  loginUrl?: string;
  signupUrl?: string;
  existingGlbUrl?: string | null;
  validation?: Partial<ServerValidation>;
  /** Model ids an ambiguous approval may be published to (409 `model_target_conflict`). */
  candidates?: string[];
}

/** `StudioApiError.code` when the client gave up waiting; the server may still finish the request. */
export const REQUEST_TIMEOUT_CODE = 'request_timeout';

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
  readonly candidates: readonly string[];

  constructor(message: string, detail?: ErrorDetail, status?: number) {
    super(message);
    this.code = detail?.code;
    this.status = status;
    this.createUrl = detail?.createUrl;
    this.loginUrl = detail?.loginUrl;
    this.signupUrl = detail?.signupUrl;
    this.existingGlbUrl = detail?.existingGlbUrl;
    this.validation = detail?.validation;
    this.candidates = detail?.candidates ?? [];
  }

  get isAuthError(): boolean {
    return (STUDIO_AUTH_ERROR_CODES as readonly string[]).includes(this.code ?? '');
  }
}

export async function fetchJson<T>(url: string, init?: RequestInit, timeout = REQUEST_TIMEOUT_MS): Promise<T> {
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
  let timedOut = false;
  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeout);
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
  } catch (err) {
    if (timedOut && !externalSignal?.aborted && !(err instanceof StudioApiError)) {
      throw new StudioApiError(`No response within ${timeout / 1000}s`, { code: REQUEST_TIMEOUT_CODE });
    }
    throw err;
  } finally {
    window.clearTimeout(timer);
    if (externalSignal) {
      externalSignal.removeEventListener('abort', onExternalAbort);
    }
  }
}

export function query(params: Record<string, string | number | undefined>) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) search.set(key, String(value));
  }
  return search.size ? '?' + search : '';
}
