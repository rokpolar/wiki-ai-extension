import { CASE_IDS } from '../engine/domain/types';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Copy,
  Eye,
  Flame,
  Heart,
  LayoutGrid,
  Play,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from 'lucide-react';
import {
  type GallerySort,
  type SavedBuildSummary,
  likeBuild,
  listBuilds,
} from '../api/studioApi';
import { CASE_REGISTRY } from '../engine/domain/caseRegistry';
import type { CaseId, HardwareCatalogItem } from '../engine/domain/types';

interface BuildGalleryModalProps {
  open: boolean;
  apiConnected: boolean;
  catalogParts: HardwareCatalogItem[];
  onClose: () => void;
  onSelectBuild: (buildId: string) => Promise<void>;
  onCopyBuildLink: (buildId: string) => Promise<void>;
  onOpenSaveModal: () => void;
}

const LIKED_STORAGE_KEY = 'sffwiki_studio_liked_ids';
const PAGE_SIZE = 12;

function readLikedIds(): Set<string> {
  try {
    const raw = window.localStorage.getItem(LIKED_STORAGE_KEY);
    if (!raw) return new Set();
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) {
      return new Set(parsed.filter((x): x is string => typeof x === 'string'));
    }
  } catch {
    // ignore storage errors
  }
  return new Set();
}

function writeLikedIds(ids: Set<string>): void {
  try {
    window.localStorage.setItem(LIKED_STORAGE_KEY, JSON.stringify([...ids].slice(-200)));
  } catch {
    // ignore storage errors
  }
}

function formatRelativeTime(iso: string): string {
  const ts = Date.parse(iso);
  if (!Number.isFinite(ts)) return iso.slice(0, 10);
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diffSec < 60) return '방금 전';
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}분 전`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}시간 전`;
  if (diffSec < 86400 * 30) return `${Math.floor(diffSec / 86400)}일 전`;
  return new Date(ts).toLocaleDateString('ko-KR');
}

export function BuildGalleryModal({
  open,
  apiConnected,
  catalogParts,
  onClose,
  onSelectBuild,
  onCopyBuildLink,
  onOpenSaveModal,
}: BuildGalleryModalProps) {
  const [caseFilter, setCaseFilter] = useState<CaseId | 'all'>('all');
  const [sort, setSort] = useState<GallerySort>('latest');
  const [searchInput, setSearchInput] = useState('');
  const [debouncedQuery, setDebouncedQuery] = useState('');
  const [items, setItems] = useState<SavedBuildSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [openingId, setOpeningId] = useState<string | null>(null);
  const [likedIds, setLikedIds] = useState<Set<string>>(() => readLikedIds());
  const reqSeqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const filterKey = `${caseFilter}|${sort}|${debouncedQuery}`;
  const activeFilterKeyRef = useRef(filterKey);

  const partNameMap = useMemo(() => {
    const map = new Map<string, string>();
    for (const p of catalogParts) {
      map.set(p.id, p.name.replace(/^★\s*|\s*★$/g, ''));
    }
    return map;
  }, [catalogParts]);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebouncedQuery(searchInput.trim()), 220);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const fetchPage = useCallback(
    async (offset: number, append: boolean) => {
      if (!apiConnected) return;
      const reqFilterKey = `${caseFilter}|${sort}|${debouncedQuery}`;
      const seq = ++reqSeqRef.current;
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      if (!append) {
        activeFilterKeyRef.current = reqFilterKey;
      }

      if (append) setLoadingMore(true);
      else setLoading(true);
      setError(null);
      try {
        const res = await listBuilds(
          {
            caseId: caseFilter,
            q: debouncedQuery || undefined,
            sort,
            limit: PAGE_SIZE,
            offset,
          },
          ctrl.signal
        );
        if (seq !== reqSeqRef.current || ctrl.signal.aborted) return;
        if (append && activeFilterKeyRef.current !== reqFilterKey) return;
        setTotal(res.total);
        setItems((prev) => (append ? [...prev, ...res.items] : res.items));
      } catch (err) {
        if (seq !== reqSeqRef.current || ctrl.signal.aborted) return;
        setError(err instanceof Error ? err.message : String(err));
      } finally {
        if (seq === reqSeqRef.current) {
          setLoading(false);
          setLoadingMore(false);
        }
      }
    },
    [apiConnected, caseFilter, debouncedQuery, sort]
  );

  useEffect(() => {
    if (!open) {
      reqSeqRef.current += 1;
      abortRef.current?.abort();
      abortRef.current = null;
      return;
    }
    setLikedIds(readLikedIds());
    void fetchPage(0, false);
    return () => {
      abortRef.current?.abort();
    };
  }, [open, fetchPage]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !openingId) onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, openingId, onClose]);

  if (!open) return null;

  const handleLike = async (buildId: string) => {
    if (likedIds.has(buildId)) return;
    try {
      const res = await likeBuild(buildId);
      setItems((prev) =>
        prev.map((item) => (item.id === buildId ? { ...item, likes: res.likes } : item))
      );
      setLikedIds((prev) => {
        const next = new Set(prev);
        next.add(buildId);
        writeLikedIds(next);
        return next;
      });
    } catch {
      // ignore transient like errors
    }
  };

  const handleOpenBuild = async (buildId: string) => {
    if (openingId) return;
    setOpeningId(buildId);
    try {
      await onSelectBuild(buildId);
      onClose();
    } catch {
      // onSelectBuild already surfaces toast feedback; keep modal open cleanly
    } finally {
      setOpeningId(null);
    }
  };

  const partLabel = (id: string | null | undefined): string | null => {
    if (!id) return null;
    return partNameMap.get(id) ?? id;
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="사용자 빌드 갤러리"
      onClick={() => {
        if (!openingId) onClose();
      }}
    >
      <div className="modal-card gallery-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div className="modal-title-row">
            <LayoutGrid size={16} />
            <h2>사용자 빌드 갤러리</h2>
            <span className="gallery-count">{total.toLocaleString()}개</span>
          </div>
          <div className="gallery-header-actions">
            <button
              type="button"
              className="top-btn"
              disabled={loading || !apiConnected}
              onClick={() => void fetchPage(0, false)}
              title="새로고침"
            >
              <RefreshCw size={13} /> 새로고침
            </button>
            <button
              type="button"
              className="icon-close-btn"
              disabled={Boolean(openingId)}
              onClick={onClose}
              aria-label="닫기"
            >
              <X size={16} />
            </button>
          </div>
        </div>

        <div className="gallery-toolbar">
          <div className="gallery-filter-pills">
            {(['all', ...CASE_IDS] as const).map((cid) => (
              <button
                key={cid}
                type="button"
                className={caseFilter === cid ? 'active' : ''}
                onClick={() => setCaseFilter(cid)}
              >
                {cid === 'all' ? '전체 케이스' : CASE_REGISTRY[cid].name}
              </button>
            ))}
          </div>

          <label className="search-box gallery-search">
            <Search size={13} />
            <input
              type="search"
              value={searchInput}
              placeholder="제목·작성자·부품 검색 (예: 5090, T1)"
              onChange={(e) => setSearchInput(e.target.value)}
            />
            {searchInput && (
              <button
                type="button"
                className="search-clear"
                onClick={() => setSearchInput('')}
                aria-label="검색어 지우기"
              >
                <X size={12} />
              </button>
            )}
          </label>

          <div className="gallery-sort-pills">
            <button
              type="button"
              className={sort === 'latest' ? 'active' : ''}
              onClick={() => setSort('latest')}
            >
              최신순
            </button>
            <button
              type="button"
              className={sort === 'popular' ? 'active' : ''}
              onClick={() => setSort('popular')}
            >
              <Flame size={12} /> 인기순
            </button>
          </div>
        </div>

        <div className="gallery-body">
          {!apiConnected ? (
            <div className="gallery-empty">
              <p>오프라인 모드에서는 빌드 갤러리를 불러올 수 없습니다.</p>
            </div>
          ) : loading ? (
            <div className="gallery-empty">빌드 목록을 불러오는 중...</div>
          ) : error ? (
            <div className="gallery-empty error">갤러리 로드 오류: {error}</div>
          ) : items.length === 0 ? (
            <div className="gallery-empty">
              <Sparkles size={22} />
              <p>아직 등록된 빌드가 없습니다. 현재 구성을 첫 번째 빌드로 공유해 보세요!</p>
              <button
                type="button"
                className="top-btn primary"
                onClick={() => {
                  onClose();
                  onOpenSaveModal();
                }}
              >
                현재 빌드 저장하기
              </button>
            </div>
          ) : (
            <>
              <div className="gallery-grid">
                {items.map((item) => {
                  const caseDef = CASE_REGISTRY[item.caseId];
                  const isLiked = likedIds.has(item.id);
                  const gpuName = partLabel(item.selection.gpu);
                  const coolerName = partLabel(item.selection.cooler);
                  const psuName = partLabel(item.selection.psu);

                  return (
                    <article key={item.id} className="gallery-card">
                      <button
                        type="button"
                        className="gallery-thumb-btn"
                        disabled={Boolean(openingId)}
                        onClick={() => void handleOpenBuild(item.id)}
                      >
                        {item.thumbnail ? (
                          <img src={item.thumbnail} alt={item.title} loading="lazy" />
                        ) : (
                          <div className="gallery-thumb-fallback">
                            <span>{caseDef?.name ?? item.caseId}</span>
                            <small>#{item.id}</small>
                          </div>
                        )}
                        <span className="gallery-case-badge">
                          {caseDef?.name ?? item.caseId}
                          {item.caseId === 'formd-t1' && item.spineSlotMode
                            ? ` · ${item.spineSlotMode}슬롯`
                            : ''}
                        </span>
                      </button>

                      <div className="gallery-card-body">
                        <div className="gallery-card-title" title={item.title}>
                          {item.title}
                        </div>
                        <div className="gallery-card-meta">
                          <span>{item.author || '익명 빌더'}</span>
                          <span>·</span>
                          <span>{formatRelativeTime(item.createdAt)}</span>
                        </div>
                        {item.note && (
                          <p className="gallery-card-note" title={item.note}>
                            {item.note}
                          </p>
                        )}
                        <div className="gallery-parts-chips">
                          {gpuName && <span title={gpuName}>GPU {gpuName}</span>}
                          {coolerName && <span title={coolerName}>쿨러 {coolerName}</span>}
                          {psuName && <span title={psuName}>PSU {psuName}</span>}
                        </div>
                      </div>

                      <div className="gallery-card-footer">
                        <div className="gallery-stats">
                          <button
                            type="button"
                            className={`gallery-like-btn ${isLiked ? 'liked' : ''}`}
                            disabled={isLiked}
                            title={isLiked ? '이미 좋아요를 눌렀습니다' : '좋아요'}
                            onClick={() => void handleLike(item.id)}
                          >
                            <Heart size={12} fill={isLiked ? 'currentColor' : 'none'} />
                            <span>{item.likes}</span>
                          </button>
                          <span className="gallery-views" title="조회수">
                            <Eye size={12} /> {item.views}
                          </span>
                        </div>

                        <div className="gallery-card-actions">
                          <button
                            type="button"
                            className="gallery-mini-btn"
                            title="공유 링크 복사"
                            onClick={() => void onCopyBuildLink(item.id)}
                          >
                            <Copy size={12} />
                          </button>
                          <button
                            type="button"
                            className="gallery-load-btn"
                            disabled={Boolean(openingId)}
                            onClick={() => void handleOpenBuild(item.id)}
                          >
                            <Play size={11} />
                            {openingId === item.id ? '로딩...' : '불러오기'}
                          </button>
                        </div>
                      </div>
                    </article>
                  );
                })}
              </div>

              {items.length < total && (
                <div className="gallery-load-more">
                  <button
                    type="button"
                    className="top-btn"
                    disabled={loadingMore}
                    onClick={() => void fetchPage(items.length, true)}
                  >
                    {loadingMore
                      ? '불러오는 중...'
                      : `더 보기 (${items.length} / ${total})`}
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
