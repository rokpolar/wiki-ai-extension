import { Eye, EyeOff, PanelRightClose } from 'lucide-react';
import { PowerRgbControls } from '../PowerRgbControls';
import { SheetHandle } from './SheetHandle';
import { useStudioActions, useStudioState } from '../../state/studioStore';
import { STUDIO_PRESETS } from '../../engine/domain/presets';
import { CABLE_STYLES } from '../../engine/assembly/powerCables';
import type { getCaseDefinition } from '../../engine/domain/caseRegistry';
import type { CableStyleId, FocalLengthMm, QualityTier, StudioConfig, StudioPresetId } from '../../engine/domain/types';

const FOCAL_LENGTHS: FocalLengthMm[] = [35, 50, 85, 135];
const tierLabels = { high: '고품질', standard: '표준', mobile: '모바일 최적화' };

export interface StudioControlsSidebarProps {
  activeCaseDef: ReturnType<typeof getCaseDefinition>;
  patchConfig: (patch: Partial<StudioConfig>) => void;
  onChooseTier: (tier: QualityTier) => void;
}

export function StudioControlsSidebar({
  activeCaseDef,
  patchConfig,
  onChooseTier,
}: StudioControlsSidebarProps) {
  const { config, mobileDrawer, rightSidebarCollapsed: collapsed } = useStudioState();
  const { closeMobileDrawer: onCloseMobile, collapseSidebar } = useStudioActions();
  const mobileOpen = mobileDrawer === 'studio';
  const onCollapse = () => collapseSidebar('right');
  return (
    <aside
      id="studio-sheet"
      className={`studio-sidebar right ${mobileOpen ? 'mobile-open' : ''} ${collapsed ? 'collapsed' : ''}`}
    >
      <SheetHandle label="스튜디오" close={onCloseMobile} />
      <div className="panel-section">
        <h3 className="sidebar-heading">
          스튜디오 환경 & 광원
          <button
            type="button"
            className="sidebar-collapse-btn"
            title="스튜디오 환경 & 광원 사이드바 접기"
            aria-label="스튜디오 환경 & 광원 사이드바 접기"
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
              {STUDIO_PRESETS[id].label}
            </option>
          ))}
        </select>

        <details className="power-rgb-panel">
          <summary>노출 · 색온도</summary>
          <div className="power-rgb-body">
            <label className="slider-row">
              <span>노출 ({config.exposure.toFixed(2)})</span>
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
              <span>색온도 ({config.colorTempK}K)</span>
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
          렌즈 & 품질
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
          케이스 제어
        </h3>
        <button
          className={`action-btn ${config.sidePanelOpen ? 'active' : ''}`}
          onClick={() => patchConfig({ sidePanelOpen: !config.sidePanelOpen })}
        >
          {config.sidePanelOpen ? <Eye size={14} /> : <EyeOff size={14} />}
          {(() => {
            const panelLabel =
              activeCaseDef.sidePanelLabel ??
              (activeCaseDef.sidePanelGroups.length === 2 ? '양측 메쉬' : '창 측판');
            return config.sidePanelOpen ? `${panelLabel} 닫기` : `${panelLabel} 열기`;
          })()}
        </button>

        <label className="slider-row">
          <span>불투명도 ({Math.round(config.caseOpacity * 100)}%)</span>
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
          <span>분해도 ({Math.round(config.explodeAmount * 100)}%)</span>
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
            <label className="toggle-row">
              <span>전원 케이블</span>
              <input
                type="checkbox"
                checked={config.showPowerCables}
                onChange={(e) => patchConfig({ showPowerCables: e.target.checked })}
              />
            </label>

            {config.showPowerCables && (
              <div className="segmented">
                {(Object.keys(CABLE_STYLES) as CableStyleId[]).map((id) => (
                  <button
                    key={id}
                    className={config.cableStyle === id ? 'active' : ''}
                    onClick={() => patchConfig({ cableStyle: id })}
                  >
                    {CABLE_STYLES[id].label}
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
