import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { lookupAssetByPage, type AssetLookupResponse } from '../api/studioApi';
import { EmbedEngine, type EmbedTheme } from '../engine/EmbedEngine';
import type { CaseFinishSpec } from '../engine/domain/types';
import {
  formatBytes,
  formatDimensions,
  getPreviewUrl,
  getReferrerOrigin,
  isAllowedParentOrigin,
  isDataSaverOrLargeMobile,
} from './embed/embedUtils';
import {
  EmbedCameraControls,
  EmbedErrorState,
  EmbedFinishSwitcher,
  EmbedInfoHud,
  EmbedLoadGate,
  EmbedLoadingOverlay,
  EmbedStudioLink,
} from './embed/EmbedOverlays';
import { I18nProvider, useI18n } from '../i18n';

export { isAllowedParentOrigin } from './embed/embedUtils';

export default function EmbedViewer() {
  return (
    <I18nProvider syncUrl={false} syncDocumentTitle={false}>
      <EmbedViewerInner />
    </I18nProvider>
  );
}

function EmbedViewerInner() {
  const { locale, t } = useI18n();
  const params = useMemo(() => new URLSearchParams(window.location.search), []);
  const embedKind = params.get('embed'); // 'part' | 'case'
  // `?embed=part&part=<SKU ID>` (backend embedUrl) must resolve that exact colour SKU, so an explicit
  // part id wins over a title; other embeds keep title → case → part precedence.
  const partParam = params.get('part')?.trim() || '';
  const queryKey =
    (embedKind === 'part' && partParam) ||
    params.get('title')?.trim() ||
    params.get('case')?.trim() ||
    partParam ||
    '';
  const finishParam = params.get('finish')?.trim() || null;
  const initialAutoRotate = params.get('autorotate') !== '0';
  const [theme, setTheme] = useState<EmbedTheme>(() => params.get('theme') === 'light' ? 'light' : 'dark');
  const forceLoadParam = params.get('autoload') === '1';

  const rootRef = useRef<HTMLDivElement | null>(null);
  const canvasHostRef = useRef<HTMLDivElement | null>(null);
  const engineRef = useRef<EmbedEngine | null>(null);

  const [asset, setAsset] = useState<AssetLookupResponse | null>(null);
  const [lookupError, setLookupError] = useState<string | null>(null);
  const [inViewport, setInViewport] = useState<boolean>(true);
  const [parentVisible, setParentVisible] = useState<boolean>(true);
  const [docVisible, setDocVisible] = useState<boolean>(!document.hidden);
  const [userApprovedLoad, setUserApprovedLoad] = useState<boolean>(forceLoadParam);
  const [loadProgress, setLoadProgress] = useState<number>(0);
  const [modelReady, setModelReady] = useState<boolean>(false);
  const [modelError, setModelError] = useState<string | null>(null);
  const [autoRotate, setAutoRotate] = useState<boolean>(initialAutoRotate);
  const [selectedFinishId, setSelectedFinishId] = useState<string | null>(finishParam);

  // 1. Fetch asset metadata by wikiTitle / caseId / partId
  useEffect(() => {
    if (!queryKey) {
      setLookupError(t('embed.missingKey'));
      return;
    }
    const ctrl = new AbortController();
    setLookupError(null);
    lookupAssetByPage(queryKey, ctrl.signal)
      .then((res) => {
        if (!res.found || !res.glbUrl) {
          setLookupError(t('embed.notFound', { key: queryKey }));
          return;
        }
        setAsset(res);
        if (res.kind === 'case' && res.finishes && res.finishes.length > 0) {
          const valid = res.finishes.find((f) => f.id === finishParam);
          setSelectedFinishId(valid ? valid.id : res.finishes[0].id);
        }
      })
      .catch((err) => {
        if (ctrl.signal.aborted) return;
        setLookupError(err instanceof Error ? err.message : t('embed.lookupFailed'));
      });
    return () => ctrl.abort();
  }, [queryKey, finishParam, t]);

  // 2. Track IntersectionObserver + document.visibilitychange + parent iframe postMessage
  useEffect(() => {
    const el = rootRef.current;
    if (!el || typeof IntersectionObserver === 'undefined') return;
    const obs = new IntersectionObserver(
      (entries) => {
        const entry = entries[0];
        if (entry) setInViewport(entry.isIntersecting);
      },
      { threshold: 0.05 }
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, []);

  useLayoutEffect(() => {
    const referrerOrigin = getReferrerOrigin();
    const onVis = () => setDocVisible(!document.hidden);
    document.addEventListener('visibilitychange', onVis);

    const onMessage = (evt: MessageEvent) => {
      if (window.parent === window || evt.source !== window.parent ||
          !isAllowedParentOrigin(evt.origin, referrerOrigin)) return;
      const data = evt.data as { type?: string; visible?: boolean; theme?: EmbedTheme } | null;
      if (data && data.type === 'sff-embed-visibility' && typeof data.visible === 'boolean') {
        setParentVisible(data.visible);
      } else if (data?.type === 'sff-embed-theme' && (data.theme === 'light' || data.theme === 'dark')) {
        setTheme(data.theme);
      }
    };
    window.addEventListener('message', onMessage);
    // The lazy-loaded viewer may subscribe after the iframe load event.
    if (window.parent !== window) {
      window.parent.postMessage({ type: 'sff-embed-visibility-ready' }, referrerOrigin ?? '*');
    }
    return () => {
      document.removeEventListener('visibilitychange', onVis);
      window.removeEventListener('message', onMessage);
    };
  }, []);

  const guard = useMemo(
    () => isDataSaverOrLargeMobile(asset?.fileSizeBytes),
    [asset?.fileSizeBytes]
  );
  const [hasStartedLoad, setHasStartedLoad] = useState(false);
  const shouldLoadModel = hasStartedLoad || Boolean(
    asset?.found &&
      asset.glbUrl &&
      (inViewport || userApprovedLoad) &&
      (!guard.gated || userApprovedLoad)
  );

  const active = inViewport && parentVisible && docVisible;
  const previewUrl = getPreviewUrl(asset?.previewUrl);

  // Once loaded, keep the engine mounted and pause it when visibility changes.
  useEffect(() => {
    if (!shouldLoadModel || !asset?.glbUrl || !canvasHostRef.current) return;
    setHasStartedLoad(true);
    let cancelled = false;
    setModelError(null);
    setModelReady(false);
    setLoadProgress(0.05);

    let engine: EmbedEngine;
    try {
      engine = new EmbedEngine(
        canvasHostRef.current,
        { theme, autoRotate, paused: !active },
        {
          onProgress: (r) => {
            if (!cancelled) setLoadProgress(r);
          },
          onAutoRotateChange: (enabled) => {
            if (!cancelled) setAutoRotate(enabled);
          },
        }
      );
    } catch (err) {
      setModelError(
        err instanceof Error ? t('embed.webglInitFailed', { message: err.message }) : t('embed.webglUnavailable')
      );
      return;
    }

    engineRef.current = engine;
    const resolvedKind: 'case' | 'part' =
      asset.kind === 'case' || embedKind === 'case' ? 'case' : 'part';

    engine
      .loadAsset({
        kind: resolvedKind,
        id: asset.id || queryKey,
        glbUrl: asset.glbUrl,
        radiatorGlbUrl: asset.radiatorGlbUrl,
        finishes: asset.finishes,
        fixedParts: asset.fixedParts,
        initialFinishId: selectedFinishId,
      })
      .then(() => {
        if (!cancelled) setModelReady(true);
      })
      .catch((err) => {
        if (!cancelled) {
          setModelError(
            err instanceof Error ? err.message : t('embed.loadError')
          );
        }
      });

    return () => {
      cancelled = true;
      engine.dispose();
      engineRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shouldLoadModel, asset?.glbUrl, asset?.radiatorGlbUrl]);

  useEffect(() => {
    engineRef.current?.setTheme(theme);
  }, [theme]);

  // 4. Pause GPU render loop (0% GPU) whenever offscreen or hidden
  useEffect(() => {
    engineRef.current?.setPaused(!active);
  }, [active]);

  const handleFinishSelect = (finish: CaseFinishSpec) => {
    setSelectedFinishId(finish.id);
    engineRef.current?.applyCaseFinish(finish);
  };

  const handleToggleRotate = () => {
    const next = !autoRotate;
    setAutoRotate(next);
    engineRef.current?.setAutoRotate(next);
  };

  const handleResetCamera = () => {
    engineRef.current?.resetCamera();
  };

  const isLight = theme === 'light';
  const dimsText = formatDimensions(asset?.dimensionsMm);
  const sizeText = formatBytes(asset?.fileSizeBytes);
  const baseStudioHref = asset?.studioUrl
    ? asset.studioUrl
    : asset?.kind === 'case' && asset.id
      ? `/build-studio/?case=${encodeURIComponent(asset.id)}`
      : '/build-studio/';
  const studioHref = locale === 'en'
    ? `${baseStudioHref}${baseStudioHref.includes('?') ? '&' : '?'}lang=en`
    : baseStudioHref;

  return (
    <div
      ref={rootRef}
      style={{
        position: 'relative',
        width: '100vw',
        height: '100vh',
        overflow: 'hidden',
        background: isLight ? '#eef1f6' : '#0f131a',
        color: isLight ? '#141923' : '#e8edf5',
        fontFamily:
          "-apple-system, BlinkMacSystemFont, 'Pretendard', 'Segoe UI', Roboto, sans-serif",
        userSelect: 'none',
      }}
    >
      {/* 3D Canvas Host */}
      <div
        ref={canvasHostRef}
        style={{ position: 'absolute', inset: 0, width: '100%', height: '100%' }}
      />

      {asset?.found && (
        <EmbedInfoHud asset={asset} isLight={isLight} sizeText={sizeText} dimsText={dimsText} />
      )}

      {modelReady && (
        <EmbedCameraControls isLight={isLight} autoRotate={autoRotate}
          onToggleRotate={handleToggleRotate} onResetCamera={handleResetCamera} />
      )}

      {modelReady && asset?.kind === 'case' && asset.finishes && asset.finishes.length > 1 && (
        <EmbedFinishSwitcher finishes={asset.finishes} selectedFinishId={selectedFinishId}
          isLight={isLight} onSelect={handleFinishSelect} />
      )}

      {asset?.found && <EmbedStudioLink href={studioHref} isLight={isLight} />}

      {asset?.found && guard.gated && !userApprovedLoad && (
        <EmbedLoadGate reason={guard.reason} previewUrl={previewUrl} isLight={isLight}
          sizeText={sizeText} onApprove={() => setUserApprovedLoad(true)} />
      )}

      {shouldLoadModel && !modelReady && !modelError && (
        <EmbedLoadingOverlay previewUrl={previewUrl} isLight={isLight} loadProgress={loadProgress} />
      )}

      {(lookupError || modelError) && <EmbedErrorState message={lookupError || modelError || ''} />}
    </div>
  );
}
