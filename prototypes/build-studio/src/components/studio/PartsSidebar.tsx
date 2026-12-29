import { useState } from 'react';
import { Box, LayoutGrid, PanelLeftClose } from 'lucide-react';
import { CasePickerModal, type CaseOption } from '../CasePickerModal';
import { SearchableSelect } from '../SearchableSelect';
import { CustomPaintControls } from '../CustomPaintControls';
import { MountControls } from '../MountControls';
import { SheetHandle } from './SheetHandle';
import { createCustomFinishFromBase, supportsTwoTonePaint } from '../../engine/rendering/caseMaterials';
import { getCaseFinishes, resolveCaseFinish } from '../../engine/domain/caseRegistry';
import { fanZoneOfSocket } from '../../engine/assembly/fanSlotLayout';
import { isPartCompatibleWithSocket } from '../../engine/assembly/socketOverlay';
import { translateCategory, translateEngineWarning, useI18n } from '../../i18n';
import type {
  BuildSelection,
  CaseId,
  FanZoneId,
  HardwareCatalogItem,
  PartCategory,
  SocketMarkerInfo,
  SpineModeLimits,
  StudioConfig,
} from '../../engine/domain/types';

export type { CaseOption };

const EXTRA_FAN_ZONES = ['front', 'bottom', 'side'] as const;
const EXTRA_FAN_ZONE_LABELS: Record<'front' | 'bottom' | 'side', { ko: string; en: string }> = {
  front: { ko: '전면 팬', en: 'Front Fans' },
  bottom: { ko: '하단 팬', en: 'Bottom Fans' },
  side: { ko: '측면 팬', en: 'Side Fans' },
};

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
  activeSockets?: readonly SocketMarkerInfo[];
  restoreNotices: string[];
  mountWarnings: string[];
  showParticles: boolean;
  onParticlesChange: (value: boolean) => void;
  onDismissNotice: (message: string) => void;
  onCatalogOpen?: () => void;
  onCaseSwitch: (caseId: CaseId) => void;
  onPartChange: (category: PartCategory, id: string) => void;
  onFanZoneChange?: (zone: FanZoneId, partId: string) => void;
  patchConfig: (patch: Partial<StudioConfig>) => void;
  /** The loaded shell exposes separate primary / secondary paint zones (official two-tone finishes imply it). */
  hasTwoToneZones?: boolean;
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
  activeSockets,
  restoreNotices,
  mountWarnings,
  showParticles,
  onParticlesChange,
  onDismissNotice,
  onCatalogOpen,
  onCaseSwitch,
  onPartChange,
  onFanZoneChange,
  patchConfig,
  hasTwoToneZones = false,
}: PartsSidebarProps) {
  const { locale, t } = useI18n();
  const [casePickerOpen, setCasePickerOpen] = useState(false);
  const [thumbBroken, setThumbBroken] = useState<string | null>(null);
  const sockets = activeSockets ?? [];
  const gpuSockets = sockets.filter((s) => s.category === 'gpu');
  const fanSocketsByZone = new Map<FanZoneId, SocketMarkerInfo[]>();
  for (const s of sockets) {
    const zone = fanZoneOfSocket(s.socketId);
    if (!zone) continue;
    const list = fanSocketsByZone.get(zone) ?? [];
    list.push(s);
    fanSocketsByZone.set(zone, list);
  }
  const effectiveCategories: PartCategory[] = [...visibleCategories];
  if (fanSocketsByZone.has('top') && !effectiveCategories.includes('fan_top')) {
    effectiveCategories.push('fan_top');
  }
  if (fanSocketsByZone.has('rear') && !effectiveCategories.includes('fan_rear')) {
    effectiveCategories.push('fan_rear');
  }
  const allModeledFans = modeledParts.filter(
    (item) => item.category === 'fan_top' || item.category === 'fan_rear',
  );
  const fansForZone = (zone: FanZoneId): HardwareCatalogItem[] => {
    const zoneSockets = fanSocketsByZone.get(zone);
    if (!zoneSockets || zoneSockets.length === 0) return allModeledFans;
    return allModeledFans.filter((item) => zoneSockets.some((s) => isPartCompatibleWithSocket(item, s)));
  };

  const selectedCase = caseOptions.find((opt) => opt.value === config.caseId);
  const selectedVol =
    typeof selectedCase?.volumeL === 'number' && selectedCase.volumeL > 0
      ? `${selectedCase.volumeL >= 100 ? selectedCase.volumeL.toFixed(0) : selectedCase.volumeL.toFixed(1)}L`
      : null;

  return (
    <aside
      id="parts-sheet"
      className={`studio-sidebar left ${mobileOpen ? 'mobile-open' : ''} ${collapsed ? 'collapsed' : ''}`}
    >
      <SheetHandle label={t('mobile.parts')} close={onCloseMobile} />
      <div className="panel-section">
        <h3 className="sidebar-heading">
          {t('sidebar.leftTitle')}
          <button
            type="button"
            className="icon-close-btn ghost sidebar-collapse-btn"
            title={t('sidebar.collapseLeft')}
            aria-label={t('sidebar.collapseLeft')}
            onClick={onCollapse}
          >
            <PanelLeftClose size={14} />
          </button>
        </h3>

        <button
          type="button"
          className="case-picker-trigger"
          aria-label={t('parts.caseLabel')}
          aria-haspopup="dialog"
          aria-expanded={casePickerOpen}
          disabled={loading}
          onClick={() => {
            onCatalogOpen?.();
            setCasePickerOpen(true);
          }}
        >
          <span className="case-picker-trigger-thumb">
            {selectedCase?.previewUrl && thumbBroken !== selectedCase.previewUrl ? (
              <img
                src={selectedCase.previewUrl}
                alt=""
                onError={() => setThumbBroken(selectedCase.previewUrl ?? null)}
              />
            ) : (
              <Box size={15} />
            )}
          </span>
          <span className="case-picker-trigger-copy">
            <span className="case-picker-trigger-name">
              {selectedCase?.label ?? config.caseId}
            </span>
            <span className="case-picker-trigger-meta">
              {selectedVol ? `${selectedVol} · ` : ''}{t('parts.casePickerChangeHint')}
            </span>
          </span>
          <LayoutGrid size={14} className="case-picker-trigger-icon" aria-hidden="true" />
        </button>

        <CasePickerModal
          open={casePickerOpen}
          selectedCaseId={config.caseId}
          options={caseOptions}
          onClose={() => setCasePickerOpen(false)}
          onSelect={(caseId) => onCaseSwitch(caseId)}
        />

        {spineModes.length > 0 && (
          <div className="spine-box">
            <div className="spine-header">
              <span>{t('parts.spineSlot')}</span>
            </div>
            <div className="segmented">
              {spineModes.map((m) => (
                <button
                  key={m.mode}
                  className={activeSpineSlot === m.mode ? 'active' : ''}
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
          supportsTwoTone={hasTwoToneZones || supportsTwoTonePaint(getCaseFinishes(config.caseId))}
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

        {effectiveCategories.map((category) => {
          const allCatItems = category === 'fan_top'
            ? fansForZone('top')
            : category === 'fan_rear'
              ? fansForZone('rear')
              : modeledParts.filter((item) => item.category === category);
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

        {onFanZoneChange && EXTRA_FAN_ZONES.map((zone) => {
          const zoneSockets = fanSocketsByZone.get(zone);
          if (!zoneSockets || zoneSockets.length === 0) return null;
          const compatibleFans = fansForZone(zone);
          const baseLabel = locale === 'en' ? EXTRA_FAN_ZONE_LABELS[zone].en : EXTRA_FAN_ZONE_LABELS[zone].ko;
          const label = zoneSockets.length > 1
            ? `${baseLabel} (${zoneSockets.length})`
            : baseLabel;
          const mountedIds = zoneSockets
            .map((s) => config.mountOptions.fanSlots?.[s.socketId]?.partId ?? s.mountedPartId)
            .filter((id): id is string => typeof id === 'string' && id.length > 0);
          const currentValue = mountedIds[0] ?? '';

          return (
            <div key={`fan_zone_${zone}`} className="field-group">
              <div className="field-label-row">
                <span>{label}</span>
              </div>
              <SearchableSelect
                ariaLabel={label}
                value={currentValue}
                options={compatibleFans.map((item) => ({
                  value: item.id,
                  label: item.name.replace(/^★\s*|\s*★$/g, ''),
                  brand: item.brand,
                  searchText: [item.subtitle, item.wikiTitle, ...(item.wikiAliases ?? [])].join(' '),
                }))}
                searchPlaceholder={t('parts.partSearchPlaceholder')}
                allowEmpty
                disabled={loading}
                onOpen={onCatalogOpen}
                onChange={(id) => onFanZoneChange(zone, id)}
                emptyStateText={t('parts.noCategoryModels', { category: baseLabel })}
              />
            </div>
          );
        })}
      </div>
      {restoreNotices.map(message => (
        <div role="status" key={message} className="mount-warning">
          {message}{' '}
          <button type="button" className="top-btn sm" aria-label={t('parts.dismissNotice')}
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
        gpuSockets={gpuSockets.length > 0 ? gpuSockets : undefined}
        sfx={catalogParts.some(p => p.id === selection.psu && p.mountInterface === 'psu.sfx.v1')}
        value={config.mountOptions} onChange={mountOptions => patchConfig({ mountOptions })} />
    </aside>
  );
}
