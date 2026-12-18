import { useEffect, useRef, useState } from 'react';
import type { Object3D } from 'three';
import { mountDatumPreview, type PsuGuideForm } from '../../engine/domain/datumGuides';
import type { SandboxAssetCategory } from '../../engine/domain/glbValidator';

export function DatumGuideViewport({ category, modelRoot }: {
  category: SandboxAssetCategory;
  modelRoot: Object3D | null;
}) {
  const hostRef = useRef<HTMLDivElement>(null);
  const [guidesOn, setGuidesOn] = useState(true);
  const [psuForm, setPsuForm] = useState<PsuGuideForm>('both');
  useEffect(() => {
    const el = hostRef.current;
    if (!el) return undefined;
    return mountDatumPreview(el, { category, enabled: guidesOn, psuForm, modelRoot });
  }, [category, guidesOn, psuForm, modelRoot]);
  return (
    <div className="sandbox-datum-view" ref={hostRef} role="img" aria-label="v2 데이텀 가이드 뷰포트">
      <div className="sandbox-datum-toolbar">
        <button type="button" className="top-btn" aria-pressed={guidesOn} onClick={() => setGuidesOn((on) => !on)}>
          v2 데이텀 가이드
        </button>
        {category === 'psu' && (['sfx', 'atx', 'both'] as const).map((id) => (
          <button
            type="button"
            key={id}
            className="top-btn"
            aria-pressed={psuForm === id}
            onClick={() => setPsuForm(id)}
          >
            {id === 'both' ? '둘 다' : id.toUpperCase()}
          </button>
        ))}
      </div>
      <div className="sandbox-datum-legend">
        <span>+X</span>
        <span>+Y 상단</span>
        <span>+Z 전면</span>
        <span>-X 창/좌측</span>
      </div>
    </div>
  );
}
