import { Eye, EyeOff, PanelRightClose } from 'lucide-react';
import { PowerRgbControls } from '../PowerRgbControls';
import { SheetHandle } from './SheetHandle';
import { CableLengthControls } from './CableLengthControls';
import { useStudioActions, useStudioState } from '../../state/studioStore';
import { STUDIO_PRESETS } from '../../engine/domain/presets';
import { CABLE_STYLES } from '../../engine/assembly/cableStyles';
import { CABLE_DENSITIES, resolveCableDensity, syncCablePatch } from '../../engine/domain/cableDensity';
import {
  translateCableStyle,
  translateSidePanelLabel,
  translateStudioPreset,
  useI18n,
} from '../../i18n';
import type { getCaseDefinition } from '../../engine/domain/caseRegistry';
import type { CableStyleId, FocalLengthMm, PowerCableResult, QualityTier, StudioConfig, StudioPresetId } from '../../engine/domain/types';

const FOCAL_LENGTHS: FocalLengthMm[] = [35, 50, 85, 135];

export interface StudioControlsSidebarProps {
  activeCaseDef: ReturnType<typeof getCaseDefinition>;
  patchConfig: (patch: Partial<StudioConfig>) => void;
  onChooseTier: (tier: QualityTier) => void;
  powerReport?: PowerCableResult[] | null;
  comparing?: boolean;
}

export function StudioControlsSidebar({
  activeCaseDef,
  patchConfig,
  onChooseTier,
  powerReport = null,
  comparing = false,
}: StudioControlsSidebarProps) {
  const { config, selection, mobileDrawer, rightSidebarCollapsed: collapsed } = useStudioState();
  const { closeMobileDrawer: onCloseMobile, collapseSidebar } = useStudioActions();
  const { locale, t } = useI18n();
  const mobileOpen = mobileDrawer === 'studio';
  const onCollapse = () => collapseSidebar('right');
  const tierLabels: Record<QualityTier, string> = {
    high: t('studio.tier.high'),
    standard: t('studio.tier.standard'),
    mobile: t('studio.tier.mobile'),
  };
  const cableDensity = resolveCableDensity(config);
  return (
    <aside
      id="studio-sheet"
      className={`studio-sidebar right ${mobileOpen ? 'mobile-open' : ''} ${collapsed ? 'collapsed' : ''}`}
    >
      <SheetHandle label={t('mobile.studio')} close={onCloseMobile} />
      <div className="panel-section">
        <h3 className="sidebar-heading">
          {t('sidebar.rightTitle')}
          <button
            type="button"
            className="icon-close-btn ghost sidebar-collapse-btn"
            title={t('sidebar.collapseRight')}
            aria-label={t('sidebar.collapseRight')}
            onClick={onCollapse}
          >
            <PanelRightClose size={14} />
          </button>
        </h3>
        <select
          value={config.preset}
          onChange={(e) => patchConfig({ preset: e.target.value as StudioPresetId })}
        >
          {(Object.keys(STUDIO_PRESETS) as StudioPresetId[]).map((id) => (
            <option key={id} value={id}>
              {translateStudioPreset(id, locale)}
            </option>
          ))}
        </select>

        <details className="disclosure">
          <summary>{t('studio.exposureColorTemp')}</summary>
          <div className="disclosure-body">
            <label className="slider-row">
              <span>{t('studio.exposure', { value: config.exposure.toFixed(2) })}</span>
              <input
                type="range"
                min={0.6}
                max={1.8}
                step={0.05}
                value={config.exposure}
                onChange={(e) => patchConfig({ exposure: Number(e.target.value) })}
              />
            </label>

            <label className="slider-row">
              <span>{t('studio.colorTemp', { value: config.colorTempK })}</span>
              <input
                type="range"
                min={3200}
                max={7500}
                step={100}
                value={config.colorTempK}
                onChange={(e) => patchConfig({ colorTempK: Number(e.target.value) })}
              />
            </label>
          </div>
        </details>
      </div>

      <div className="panel-section">
        <h3>
          {t('studio.lensQuality')}
        </h3>
        <div className="segmented">
          {(['high', 'standard', 'mobile'] as QualityTier[]).map((tier) => (
            <button
              key={tier}
              className={config.qualityTier === tier ? 'active' : ''}
              aria-pressed={config.qualityTier === tier}
              onClick={() => onChooseTier(tier)}
            >
              {tierLabels[tier]}
            </button>
          ))}
        </div>

        <div className="segmented">
          {FOCAL_LENGTHS.map((mm) => (
            <button
              key={mm}
              className={config.focalLengthMm === mm ? 'active' : ''}
              onClick={() => patchConfig({ focalLengthMm: mm })}
            >
              {mm}mm
            </button>
          ))}
        </div>

      </div>

      <div className="panel-section">
        <PowerRgbControls
          powerOn={config.systemPowerOn}
          rgbEnabled={config.rgbEnabled}
          rgb={config.rgbConfig}
          onPower={(systemPowerOn) => patchConfig({ systemPowerOn })}
          onRgbEnabled={(rgbEnabled) => patchConfig({ rgbEnabled })}
          interiorLighting={config.rtLightingEnabled}
          onInteriorLighting={(rtLightingEnabled) => patchConfig({ rtLightingEnabled })}
          onRgb={(rgbConfig) => patchConfig({ rgbConfig })}
        />
      </div>

      <div className="panel-section">
        <h3>
          {t('studio.caseControls')}
        </h3>
        <button
          className={`top-btn ${config.sidePanelOpen ? 'active' : ''}`}
          onClick={() => patchConfig({ sidePanelOpen: !config.sidePanelOpen })}
        >
          {config.sidePanelOpen ? <Eye size={14} /> : <EyeOff size={14} />}
          {(() => {
            const rawPanelLabel =
              activeCaseDef.sidePanelLabel ??
              (activeCaseDef.sidePanelGroups.length === 2 ? '양측 메쉬' : '창 측판');
            const panel = translateSidePanelLabel(rawPanelLabel, locale);
            return config.sidePanelOpen
              ? t('studio.panelClose', { panel })
              : t('studio.panelOpen', { panel });
          })()}
        </button>

        <label className="slider-row">
          <span>{t('studio.opacity', { value: Math.round(config.caseOpacity * 100) })}</span>
          <input
            type="range"
            min={0.18}
            max={1}
            step={0.02}
            value={config.caseOpacity}
            onChange={(e) => patchConfig({ caseOpacity: Number(e.target.value) })}
          />
        </label>

        <label className="slider-row">
          <span>{t('studio.explode', { value: Math.round(config.explodeAmount * 100) })}</span>
          <input
            type="range"
            min={0}
            max={1}
            step={0.01}
            value={config.explodeAmount}
            onChange={(e) => patchConfig({ explodeAmount: Number(e.target.value) })}
          />
        </label>

        {activeCaseDef.supportsPowerCables !== false && (
          <>
            <div className="toggle-row">
              <span>{t('studio.powerCables')}</span>
            </div>
            <div className="segmented" role="group" aria-label={t('studio.powerCables')}>
              {CABLE_DENSITIES.map((id) => (
                <button
                  key={id}
                  className={cableDensity === id ? 'active' : ''}
                  aria-pressed={cableDensity === id}
                  title={t(`studio.cableDensity.${id}Hint`)}
                  onClick={() => patchConfig(syncCablePatch(config, { cableDensity: id }))}
                >
                  {t(`studio.cableDensity.${id}`)}
                </button>
              ))}
            </div>

            {cableDensity !== 'off' && (
              <label className="toggle-row" title={t('studio.cableStudyHint')}>
                <span>{t('studio.cableStudy')}</span>
                <input
                  type="checkbox"
                  checked={!!config.cableStudy}
                  onChange={event => patchConfig({ cableStudy: event.target.checked })}
                />
              </label>
            )}
            {cableDensity !== 'off' && config.cableStudy && (
              <CableLengthControls
                psu={selection.psu}
                overrides={config.cableLengthsMm}
                report={powerReport}
                comparing={comparing}
                full={cableDensity === 'full'}
                onApply={cableLengthsMm => patchConfig({ cableLengthsMm })}
              />
            )}
            {cableDensity !== 'off' && (
              <div className="segmented cols-3 cable-style-grid">
                {(Object.keys(CABLE_STYLES) as CableStyleId[]).map((id) => (
                  <button
                    key={id}
                    className={config.cableStyle === id ? 'active' : ''}
                    onClick={() => patchConfig({ cableStyle: id })}
                  >
                    {translateCableStyle(id, locale)}
                  </button>
                ))}
              </div>
            )}
          </>
        )}

      </div>
    </aside>
  );
}
