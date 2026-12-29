import { useMemo, useRef, useState, type Dispatch, type MutableRefObject, type SetStateAction } from 'react';
import { DEFAULT_STUDIO_CONFIG } from '../engine/domain/presets';
import {
  getCaseDefinition,
  getCaseDefaultSpineMode,
  getCaseSpineLimits,
  syncApprovedCases,
  setRuntimeCaseAppearance,
  setRuntimeCaseSpineModes,
} from '../engine/domain/caseRegistry';
import { HARDWARE_CATALOG } from '../engine/domain/hardwareCatalog';
import { sanitizePartFinishes } from '../engine/domain/partFinishes';
import {
  ALL_PART_CATEGORIES, reconcileUntouchedDefaultSelection, resolveCaseDefaultSelection,
} from '../engine/domain/defaultBuildSelection';
import { formatMissingParts, sanitizeRestoredSelection, sanitizeRestoredStudioConfig } from '../utils/studioConfig';
import { useI18n } from '../i18n';
import type { StudioEngine } from '../engine/StudioEngine';
import {
  type RemoteCaseSpec,
  type SavedBuildRecord,
  fetchCatalog,
  loadBuild,
  saveBuild,
} from '../api/studioApi';
import type { SaveBuildDraft } from '../components/SaveBuildModal';
import type {
  AirflowConfig,
  BuildSelection,
  CaseId,
  HardwareCatalogItem,
  PartCategory,
  QualityTier,
  StudioConfig,
} from '../engine/domain/types';

type CatalogResult = Awaited<ReturnType<typeof fetchCatalog>>;

export function buildShareUrl(id: string): string {
  return `${window.location.origin}${window.location.pathname}?build=${encodeURIComponent(id)}`;
}

function updateBuildLocation(id: string) {
  const current = new URLSearchParams(window.location.search);
  const query = new URLSearchParams({ build: id });
  const override = current.get('tier');
  if (override) query.set('tier', override);
  const lang = current.get('lang');
  if (lang) query.set('lang', lang);
  window.history.replaceState(null, '', '?' + query);
}

export interface BuildPersistenceOptions {
  engineRef: MutableRefObject<StudioEngine | null>;
  loadSeqRef: MutableRefObject<number>;
  activeTier: MutableRefObject<QualityTier>;
  initialBuildId: string | null;
  caseIdRef: MutableRefObject<CaseId>;
  selectionRef: MutableRefObject<BuildSelection>;
  /** Slots of the active build that still hold the case's default part. */
  untouchedDefaultSlotsRef: MutableRefObject<Set<PartCategory>>;
  latestCatalogRef: MutableRefObject<CatalogResult | null>;
  config: StudioConfig;
  setConfig: Dispatch<SetStateAction<StudioConfig>>;
  selection: BuildSelection;
  setSelection: Dispatch<SetStateAction<BuildSelection>>;
  setLoading: Dispatch<SetStateAction<boolean>>;
  setError: Dispatch<SetStateAction<string | null>>;
  setShowParticles: Dispatch<SetStateAction<boolean>>;
  activeCaseName: string;
  activeSpineSlot: StudioConfig['spineSlotMode'] | undefined;
  airflow: AirflowConfig;
  showToast: (msg: string) => void;
  addRestoreNotices: (...messages: Array<string | null>) => void;
  closeSocketPopover: () => void;
}

export interface BuildPersistence {
  catalogParts: HardwareCatalogItem[];
  remoteCases: RemoteCaseSpec[] | null;
  apiConnected: boolean;
  savingBuild: boolean;
  saveModalOpen: boolean;
  setSaveModalOpen: Dispatch<SetStateAction<boolean>>;
  savePreviewThumb: string | null;
  savedBuildId: string | null;
  setSavedBuildId: Dispatch<SetStateAction<string | null>>;
  shareUrl: string | null;
  setShareUrl: Dispatch<SetStateAction<string | null>>;
  suggestedBuildTitle: string;
  applySavedBuildRecord: (
    engine: StudioEngine,
    rec: SavedBuildRecord,
    opts?: { isCancelled?: () => boolean }
  ) => Promise<void>;
  handleOpenSaveModal: () => void;
  handleSubmitSaveBuild: (draft: SaveBuildDraft) => Promise<void>;
  handleLoadFromGallery: (buildId: string) => Promise<void>;
  handleCopyBuildLink: (buildId: string) => Promise<void>;
  handleCopyShareUrl: () => Promise<void>;
  refreshCatalog: (cancelled?: () => boolean) => Promise<CatalogResult | null>;
}

export function useBuildPersistence({
  engineRef,
  loadSeqRef,
  activeTier,
  initialBuildId,
  caseIdRef,
  selectionRef,
  untouchedDefaultSlotsRef,
  latestCatalogRef,
  config,
  setConfig,
  selection,
  setSelection,
  setLoading,
  setError,
  setShowParticles,
  activeCaseName,
  activeSpineSlot,
  airflow,
  showToast,
  addRestoreNotices,
  closeSocketPopover,
}: BuildPersistenceOptions): BuildPersistence {
  const { locale, t } = useI18n();
  const [catalogParts, setCatalogParts] = useState<HardwareCatalogItem[]>(HARDWARE_CATALOG);
  const [remoteCases, setRemoteCases] = useState<RemoteCaseSpec[] | null>(null);
  const [apiConnected, setApiConnected] = useState(false);
  const [savingBuild, setSavingBuild] = useState(false);
  const [saveModalOpen, setSaveModalOpen] = useState(false);
  const [savePreviewThumb, setSavePreviewThumb] = useState<string | null>(null);
  const [savedBuildId, setSavedBuildId] = useState<string | null>(initialBuildId);
  const [shareUrl, setShareUrl] = useState<string | null>(() =>
    initialBuildId ? window.location.href : null
  );

  const applySavedBuildRecord: BuildPersistence['applySavedBuildRecord'] = async (engine, rec, opts) => {
    const seq = ++loadSeqRef.current;
    const p = rec.payload;
    const nextCaseDef = getCaseDefinition(p.caseId);
    if (nextCaseDef.id !== p.caseId) throw new Error('Case unavailable: ' + p.caseId);
    const requestedSpine = p.spineSlotMode ?? getCaseDefaultSpineMode(p.caseId) ?? 3.0;
    const restoredConfig: StudioConfig = {
      ...DEFAULT_STUDIO_CONFIG,
      viewMode: 'assemble',
      customFinish: undefined,
      caseFinish: nextCaseDef.defaultFinish,
      ...sanitizeRestoredStudioConfig(p.studioConfig as unknown as Record<string, unknown>, p.caseId),
      caseId: p.caseId,
      spineSlotMode: getCaseSpineLimits(p.caseId, requestedSpine).mode,
      partFinishes: sanitizePartFinishes(p.partFinishes),
      qualityTier: activeTier.current,
    };
    const live = latestCatalogRef.current;
    const parts = live?.parts ?? catalogParts;
    const { selection: restoredSelection, missing: missingParts } = sanitizeRestoredSelection(
      p.selection,
      resolveCaseDefaultSelection(nextCaseDef, parts, live?.cases.find((c) => c.id === p.caseId)?.defaultSelection),
      parts,
    );
    setLoading(true);
    setError(null);
    closeSocketPopover();
    // A saved build owns every slot it states, also an empty one. Slots it leaves out are defaults, which the live
    // catalog may still correct if it has not arrived yet.
    untouchedDefaultSlotsRef.current = new Set(
      live ? [] : ALL_PART_CATEGORIES.filter((slot) => p.selection?.[slot] === undefined));
    caseIdRef.current = p.caseId;
    selectionRef.current = restoredSelection;
    try {
      engine.updateConfig({
        ...restoredConfig,
        caseId: undefined,
      });
      engine.setBuildSelection(restoredSelection);
      await engine.loadCaseById(p.caseId);
      if (opts?.isCancelled?.() || seq !== loadSeqRef.current) return;

      const nextUrl = buildShareUrl(rec.id);
      updateBuildLocation(rec.id);
      setConfig(restoredConfig);
      setShowParticles(p.airflow?.showParticles === true);
      // The catalog may have reconciled the slots left out while the case was loading.
      setSelection(selectionRef.current);
      setSavedBuildId(rec.id);
      setShareUrl(nextUrl);

      if (p.cameraPose) {
        engine.setCameraPose(p.cameraPose);
      } else {
        engine.setCameraAngle('hero', false);
      }
      showToast(t('toast.buildLoaded', { title: p.title || `#${rec.id}` }));
      addRestoreNotices(formatMissingParts(missingParts, locale));
    } finally {
      if (!opts?.isCancelled?.() && seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  };

  const suggestedBuildTitle = useMemo(() => {
    const pickName = (id: string | null) =>
      id ? catalogParts.find((p) => p.id === id)?.name.replace(/^★\s*|\s*★$/g, '') ?? null : null;
    const bits = [activeCaseName, pickName(selection.gpu), pickName(selection.cooler)].filter(
      Boolean
    );
    return bits.slice(0, 3).join(' / ').slice(0, 120);
  }, [activeCaseName, catalogParts, selection.gpu, selection.cooler]);

  const handleOpenSaveModal = () => {
    const engine = engineRef.current;
    if (!engine || savingBuild || !apiConnected) return;
    setSavePreviewThumb(engine.captureThumbnailDataUrl(320, 180));
    setSaveModalOpen(true);
  };

  const handleSubmitSaveBuild = async (draft: SaveBuildDraft) => {
    const engine = engineRef.current;
    if (!engine || savingBuild) return;

    setSavingBuild(true);
    try {
      const rec = await saveBuild({
        schemaVersion: 1,
        title: draft.title || suggestedBuildTitle,
        author: draft.author,
        note: draft.note,
        thumbnail: savePreviewThumb,
        caseId: config.caseId,
        spineSlotMode: activeSpineSlot,
        selection,
        partFinishes: config.partFinishes,
        studioConfig: config,
        airflow,
        cameraPose: engine.getCameraPose(),
      });
      const url = buildShareUrl(rec.id);
      updateBuildLocation(rec.id);
      untouchedDefaultSlotsRef.current = new Set();
      setSavedBuildId(rec.id);
      setShareUrl(url);
      setApiConnected(true);
      setSaveModalOpen(false);

      let copied = false;
      try {
        if (navigator.clipboard?.writeText) {
          await navigator.clipboard.writeText(url);
          copied = true;
        }
      } catch {
        copied = false;
      }
      showToast(
        copied
          ? t('toast.buildSavedCopied', { id: rec.id })
          : t('toast.buildSaved', { id: rec.id })
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      showToast(t('toast.buildSaveFailed', { message: msg }));
    } finally {
      setSavingBuild(false);
    }
  };

  const handleLoadFromGallery = async (buildId: string) => {
    const engine = engineRef.current;
    if (!engine || savingBuild) return;
    try {
      const rec = await loadBuild(buildId, true);
      await applySavedBuildRecord(engine, rec);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      showToast(t('toast.buildLoadFailed', { message: msg }));
      throw err;
    }
  };

  const handleCopyBuildLink = async (buildId: string) => {
    const url = buildShareUrl(buildId);
    try {
      await navigator.clipboard.writeText(url);
      showToast(t('toast.shareCopied', { id: buildId }));
    } catch {
      showToast(t('toast.shareUrlFallback', { url }));
    }
  };

  const handleCopyShareUrl = async () => {
    if (!shareUrl) return;
    try {
      await navigator.clipboard.writeText(shareUrl);
      showToast(t('toast.shareCopied', { id: savedBuildId ?? '' }));
    } catch {
      showToast(t('toast.shareCopyPrompt', { id: savedBuildId ?? '' }));
    }
  };

  const catalogRequest = useRef(0);
  const refreshCatalog = async (cancelled: () => boolean = () => false) => {
    try {
      const request = ++catalogRequest.current;
      const cat = await fetchCatalog();
      if (cancelled() || request !== catalogRequest.current) return null;
      if (remoteCases && JSON.stringify(remoteCases) === JSON.stringify(cat.cases)
          && JSON.stringify(catalogParts) === JSON.stringify(cat.parts)) {
        setApiConnected(true);
        return cat;
      }
      syncApprovedCases(cat.cases, cat.parts);
      for (const rc of cat.cases) {
        setRuntimeCaseAppearance(rc.id, rc.finishes, rc.fixedParts);
        setRuntimeCaseSpineModes(rc.id, rc.spineModes, rc.defaultSpineSlot);
      }
      engineRef.current?.refreshCaseAppearance();
      setCatalogParts(cat.parts);
      setRemoteCases(cat.cases);
      setApiConnected(true);
      latestCatalogRef.current = cat;
      const nextSelection = reconcileUntouchedDefaultSelection(
        selectionRef.current,
        untouchedDefaultSlotsRef.current,
        getCaseDefinition(caseIdRef.current),
        cat.parts,
        cat.cases.find((c) => c.id === caseIdRef.current)?.defaultSelection,
      );
      const changed = nextSelection !== selectionRef.current;
      if (changed) {
        selectionRef.current = nextSelection;
        setSelection(nextSelection);
      }
      engineRef.current?.setCatalog(cat.parts, changed ? nextSelection : undefined);
      engineRef.current?.setCommunityCases(cat.cases);
      return cat;
    } catch {
      if (!cancelled()) setApiConnected(false);
      return null;
    }
  };

  return {
    catalogParts,
    remoteCases,
    apiConnected,
    savingBuild,
    saveModalOpen,
    setSaveModalOpen,
    savePreviewThumb,
    savedBuildId,
    setSavedBuildId,
    shareUrl,
    setShareUrl,
    suggestedBuildTitle,
    applySavedBuildRecord,
    handleOpenSaveModal,
    handleSubmitSaveBuild,
    handleLoadFromGallery,
    handleCopyBuildLink,
    handleCopyShareUrl,
    refreshCatalog,
  };
}
