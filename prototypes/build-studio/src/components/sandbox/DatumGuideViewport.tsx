import { useEffect, useRef, useState } from 'react';
import type { Object3D } from 'three';
import { mountDatumPreview, type PsuGuideForm } from '../../engine/domain/datumGuides';
import type { SandboxAssetCategory } from '../../engine/domain/glbValidator';
import { useI18n } from '../../i18n';

export function DatumGuideViewport({ category, modelRoot }: {
  category: SandboxAssetCategory;
  modelRoot: Object3D | null;
}) {
  const { t } = useI18n();
  const hostRef = useRef<HTMLDivElement>(null);
  const [guidesOn, setGuidesOn] = useState(true);
  const [psuForm, setPsuForm] = useState<PsuGuideForm>('both');
  useEffect(() => {
    const el = hostRef.current;
    if (!el) return undefined;
    return mountDatumPreview(el, { category, enabled: guidesOn, psuForm, modelRoot });
  }, [category, guidesOn, psuForm, modelRoot]);
  return (
    <div className="sandbox-datum-view" ref={hostRef} role="img" aria-label={t('sandbox.datum.aria')}>
      <div className="sandbox-datum-toolbar">
        <button type="button" className="top-btn" aria-pressed={guidesOn} onClick={() => setGuidesOn((on) => !on)}>
          {t('sandbox.datum.toggle')}
        </button>
        {category === 'psu' && (['sfx', 'atx', 'both'] as const).map((id) => (
          <button
            type="button"
            key={id}
            className="top-btn"
            aria-pressed={psuForm === id}
            onClick={() => setPsuForm(id)}
          >
            {id === 'both' ? t('sandbox.datum.both') : id.toUpperCase()}
          </button>
        ))}
      </div>
      <div className="sandbox-datum-legend">
        <span>+X</span>
        <span>{t('sandbox.datum.top')}</span>
        <span>{t('sandbox.datum.front')}</span>
        <span>{t('sandbox.datum.windowLeft')}</span>
      </div>
    </div>
  );
}
