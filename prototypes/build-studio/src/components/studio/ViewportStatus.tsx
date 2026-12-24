import { useStudioState } from '../../state/studioStore';
import { useI18n } from '../../i18n';

/** Loading / WebGL context-loss / error overlays over the 3D viewport. */
export function ViewportStatus() {
  const { loading, contextLost, error } = useStudioState();
  const { t } = useI18n();
  return (
    <>
      {loading && <div className="viewport-overlay" aria-busy="true">{t('viewport.loading')}</div>}
      {contextLost && (
        <div className="viewport-overlay error" role="alert">
          {t('viewport.contextLost')}
        </div>
      )}
      {error && <div className="viewport-overlay error" role="alert">{t('viewport.error', { message: error })}</div>}
    </>
  );
}
