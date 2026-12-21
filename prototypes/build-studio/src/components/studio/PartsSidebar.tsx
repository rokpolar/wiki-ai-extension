import { PanelLeftClose } from 'lucide-react';
import type { ComponentProps } from 'react';
import { SearchableSelect } from '../SearchableSelect';
import { CustomPaintControls } from '../CustomPaintControls';
import { MountControls } from '../MountControls';
import { SheetHandle } from './SheetHandle';
import { createCustomFinishFromBase } from '../../engine/rendering/caseMaterials';
import { getCaseFinishes, resolveCaseFinish } from '../../engine/domain/caseRegistry';
import { translateCategory, translateEngineWarning, useI18n } from '../../i18n';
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
  onCatalogOpen?: () => void;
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
  onCatalogOpen,
  onCaseSwitch,
  onPartChange,
  patchConfig,
}: PartsSidebarProps) {
  const { locale, t } = useI18n();
  return (
    <aside
      id="parts-sheet"
      className={`studio-sidebar left ${mobileOpen ? 'mobile-open' : ''} ${collapsed ? 'collapsed' : ''}`}
    >
      <SheetHandle label={t('mobile.parts')} close={onCloseMobile} />
      <div className="panel-section">
        <h3 className="case-picker-heading sidebar-heading">
          {t('sidebar.leftTitle')}
          <button
            type="button"
            className="sidebar-collapse-btn"
            title={t('sidebar.collapseLeft')}
            aria-label={t('sidebar.collapseLeft')}
            onClick={onCollapse}
          >
            <PanelLeftClose size={14} />
          </button>
        </h3>
        <SearchableSelect
          ariaLabel={t('parts.caseLabel')}
          value={config.caseId}
          options={caseOptions}
          onOpen={onCatalogOpen}
          searchPlaceholder={t('parts.caseSearchPlaceholder')}
          emptyStateText={t('parts.noModels')}
          disabled={loading}
          onChange={(id) => onCaseSwitch(id as CaseId)}
        />

        {spineModes.length > 0 && (
          <div className="spine-box">
            <div className="spine-header">
              <span>{t('parts.spineSlot')}</span>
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
                {finish.isTwoTone ? t('parts.twoTone') : finish.label.split(' ').pop()}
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
          {t('parts.sectionParts')}
        </h3>

        {visibleCategories.map((category) => {
          const allCatItems = modeledParts.filter((item) => item.category === category);
          const categoryLabel = translateCategory(category, locale);
          const label =
            category === 'fan_top' && isAioSelected
              ? t('parts.radiatorFan')
              : config.caseId === 'formd-t1' && category === 'fan_top'
                ? t('parts.bottomFan')
                : categoryLabel;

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
                searchPlaceholder={t('parts.partSearchPlaceholder')}
                allowEmpty
                disabled={loading}
                onOpen={onCatalogOpen}
                onChange={(id) => onPartChange(category, id)}
                emptyStateText={t('parts.noCategoryModels', { category: categoryLabel })}
              />
            </div>
          );
        })}
      </div>
      {restoreNotices.map(message => (
        <div role="status" key={message} className="mount-warning">
          {message}{' '}
          <button type="button" aria-label={t('parts.dismissNotice')}
            onClick={() => onDismissNotice(message)}>{t('common.close')}</button>
        </div>
      ))}
      {mountWarnings.map(message => (
        <div role="status" key={message} className="mount-warning">
          {translateEngineWarning(message, locale)}
        </div>
      ))}
      <MountControls showParticles={showParticles} onParticlesChange={onParticlesChange}
        caseId={config.caseId} selection={selection} aio={isAioSelected}
        sfx={catalogParts.some(p => p.id === selection.psu && p.mountInterface === 'psu.sfx.v1')}
        value={config.mountOptions} onChange={mountOptions => patchConfig({ mountOptions })} />
    </aside>
  );
}
