import type {
  AirflowConfig,
  BuildSelection,
  CameraPose,
  CaseId,
  PartCategory,
  PartFinishId,
  SpineSlotMode,
  StudioConfig,
} from '../engine/domain/types';
import { fetchJson } from './client';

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
