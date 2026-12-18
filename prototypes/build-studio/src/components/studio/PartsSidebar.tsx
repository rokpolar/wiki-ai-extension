import { PanelLeftClose } from 'lucide-react';
import type { ComponentProps } from 'react';
import { SearchableSelect } from '../SearchableSelect';
import { CustomPaintControls } from '../CustomPaintControls';
import { MountControls } from '../MountControls';
import { SheetHandle } from './SheetHandle';
import { createCustomFinishFromBase } from '../../engine/rendering/caseMaterials';
import { getCaseFinishes, resolveCaseFinish } from '../../engine/domain/caseRegistry';
import { CATEGORY_LABELS } from '../../engine/domain/hardwareCatalog';
import type {
  BuildSelection,
  CaseId,
  HardwareCatalogItem,
  PartCategory,
  SpineModeLimits,
  StudioConfig,
} from '../../engine/domain/types';

export type CaseOption = ComponentProps<typeof SearchableSelect>['options'][number];

export interface PartsSidebarProps {
  mobileOpen: boolean;
  collapsed: boolean;
  onCloseMobile: () => void;
  onCollapse: () => void;
  config: StudioConfig;
  selection: BuildSelection;
  loading: boolean;
  caseOptions: CaseOption[];
  spineModes: readonly SpineModeLimits[];
  activeSpineSlot: StudioConfig['spineSlotMode'] | undefined;
  visibleCategories: readonly PartCategory[];
  modeledParts: HardwareCatalogItem[];
  catalogParts: HardwareCatalogItem[];
  isAioSelected: boolean;
  restoreNotices: string[];
  mountWarnings: string[];
  showParticles: boolean;
  onParticlesChange: (value: boolean) => void;
  onDismissNotice: (message: string) => void;
  onCaseSwitch: (caseId: CaseId) => void;
  onPartChange: (category: PartCategory, id: string) => void;
  patchConfig: (patch: Partial<StudioConfig>) => void;
}

export function PartsSidebar({
  mobileOpen,
  collapsed,
  onCloseMobile,
  onCollapse,
  config,
  selection,
  loading,
  caseOptions,
  spineModes,
  activeSpineSlot,
  visibleCategories,
  modeledParts,
  catalogParts,
  isAioSelected,
  restoreNotices,
  mountWarnings,
  showParticles,
  onParticlesChange,
  onDismissNotice,
  onCaseSwitch,
  onPartChange,
  patchConfig,
}: PartsSidebarProps) {
  return (
    <aside
      id="parts-sheet"
      className={`studio-sidebar left ${mobileOpen ? 'mobile-open' : ''} ${collapsed ? 'collapsed' : ''}`}
    >
      <SheetHandle label="조립 · 설정" close={onCloseMobile} />
      <div className="panel-section">
        <h3 className="case-picker-heading sidebar-heading">
          케이스 & 마감
          <button
            type="button"
            className="sidebar-collapse-btn"
            title="케이스 & 마감 사이드바 접기"
            aria-label="케이스 & 마감 사이드바 접기"
            onClick={onCollapse}
          >
            <PanelLeftClose size={14} />
          </button>
        </h3>
        <SearchableSelect
          ariaLabel="케이스"
          value={config.caseId}
          options={caseOptions}
          searchPlaceholder="케이스 검색"
          emptyStateText="등록된 3D 모델 없음"
          disabled={loading}
          onChange={(id) => onCaseSwitch(id as CaseId)}
        />

        {spineModes.length > 0 && (
          <div className="spine-box">
            <div className="spine-header">
              <span>스파인 슬롯</span>
            </div>
            <div className="spine-pills">
              {spineModes.map((m) => (
                <button
                  key={m.mode}
                  className={`spine-pill ${activeSpineSlot === m.mode ? 'active' : ''}`}
                  onClick={() => patchConfig({ spineSlotMode: m.mode })}
                >
                  {m.mode}
                </button>
              ))}
            </div>
          </div>
        )}

        <div className="swatch-row">
          {getCaseFinishes(config.caseId).map((finish) => (
            <button
              key={finish.id}
              className={`swatch-btn ${!config.customFinish?.enabled && config.caseFinish === finish.id ? 'active' : ''}`}
              title={finish.label}
              onClick={() => patchConfig({
                caseFinish: finish.id,
                ...(config.customFinish?.enabled ? { customFinish: { ...config.customFinish, enabled: false } } : {}),
              })}
            >
              <span
                className="swatch-dot"
                style={{
                  background: finish.isTwoTone
                    ? `linear-gradient(135deg, ${finish.albedoHex} 50%, ${finish.secondaryHex} 50%)`
                    : finish.swatchHex,
                }}
              />
              <span>
                {finish.isTwoTone ? '투톤' : finish.label.split(' ').pop()}
              </span>
            </button>
          ))}
        </div>

        <CustomPaintControls
          custom={config.customFinish ?? createCustomFinishFromBase(resolveCaseFinish(config.caseId, config.caseFinish))}
          onChange={(next) => patchConfig({ customFinish: next })}
          onImportFromOfficial={() => patchConfig({
            customFinish: createCustomFinishFromBase(
              resolveCaseFinish(config.caseId, config.caseFinish), config.customFinish?.enabled ?? false),
          })}
        />
      </div>

      <div className="panel-section">
        <h3>
          부품
        </h3>

        {visibleCategories.map((category) => {
          const allCatItems = modeledParts.filter((item) => item.category === category);
          const label =
            category === 'fan_top' && isAioSelected
              ? '라디에이터 팬'
              : config.caseId === 'formd-t1' && category === 'fan_top'
                ? '하단 팬'
                : CATEGORY_LABELS[category];

          return (
            <div key={category} className="field-group">
              <div className="field-label-row">
                <span>{label}</span>
              </div>
              <SearchableSelect
                ariaLabel={label}
                value={selection[category] ?? ''}
                options={allCatItems.map((item) => ({
                  value: item.id,
                  label: item.name.replace(/^★\s*|\s*★$/g, ''),
                  brand: item.brand,
                  searchText: [item.subtitle, item.wikiTitle, ...(item.wikiAliases ?? [])].join(' '),
                }))}
                searchPlaceholder="부품 검색"
                allowEmpty
                disabled={loading || (allCatItems.length === 0 && !selection[category])}
                onChange={(id) => onPartChange(category, id)}
                emptyStateText={`등록된 ${CATEGORY_LABELS[category]} 3D 모델 없음`}
              />
            </div>
          );
        })}
      </div>
      {restoreNotices.map(message => (
        <div role="status" key={message} className="mount-warning">
          {message}{' '}
          <button type="button" aria-label="안내 닫기"
            onClick={() => onDismissNotice(message)}>닫기</button>
        </div>
      ))}
      {mountWarnings.map(message => <div role="status" key={message} className="mount-warning">{message}</div>)}
      <MountControls showParticles={showParticles} onParticlesChange={onParticlesChange}
        caseId={config.caseId} selection={selection} aio={isAioSelected}
        sfx={catalogParts.some(p => p.id === selection.psu && p.mountInterface === 'psu.sfx.v1')}
        value={config.mountOptions} onChange={mountOptions => patchConfig({ mountOptions })} />
    </aside>
  );
}
