/**
 * Barrel for the Studio HTTP API. Domain modules:
 * - client.ts       — fetch wrapper, errors, auth error codes
 * - catalogApi.ts   — catalog, compatibility, part resolution, asset lookup
 * - buildsApi.ts    — saved builds / gallery
 * - submissionsApi.ts — auth, wiki search/verify, spec rules, model submissions, drafts, API tokens, conversion
 */
export { REQUEST_TIMEOUT_CODE, STUDIO_AUTH_ERROR_CODES, StudioApiError } from './client';
export type { StudioAuthReason } from './client';
export * from './catalogApi';
export * from './buildsApi';
export * from './submissionsApi';
