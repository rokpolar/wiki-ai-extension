import { useState } from 'react';
import { Box, LayoutGrid, PanelLeftClose } from 'lucide-react';
import { CasePickerModal, type CaseOption } from '../CasePickerModal';
import {
  PartCategoryIcon,
  PartPickerModal,
  cleanPartName,
  formatPartSummaryMeta,
  resolvePartPreviewUrl,
} from '../PartPickerModal';
import { CustomPaintControls } from '../CustomPaintControls';
import { MountControls } from '../MountControls';
import { SheetHandle } from './SheetHandle';
import { createCustomFinishFromBase, supportsTwoTonePaint } from '../../engine/rendering/caseMaterials';
import { getCaseFinishes, resolveCaseFinish } from '../../engine/domain/caseRegistry';
import { getDefaultPartFinishId, getPartFinishes, isNativePartFinish, resolvePartFinish } from '../../engine/domain/partFinishes';
import { fanZoneOfSocket, patchFanSlot } from '../../engine/assembly/fanSlotLayout';
import { isPartCompatibleWithSocket } from '../../engine/assembly/socketOverlay';
import { translateCategory, translateEngineWarning, useI18n } from '../../i18n';
import type {
  BuildSelection,
  CaseId,
  FanZoneId,
  HardwareCatalogItem,
  MountOptions,
  PartCategory,
  PartFinishId,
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

interface PartSwatchRowProps {
  item: HardwareCatalogItem | null | undefined;
  /** Name of the row the swatches belong to, for the group's accessible label. */
  partLabel: string;
  currentId: PartFinishId | undefined;
  disabled: boolean;
  /** Receives undefined when the part should keep its native look. */
  onSelect: (finishId: PartFinishId | undefined) => void;
}

function PartSwatchRow({ item, partLabel, currentId, disabled, onSelect }: PartSwatchRowProps) {
  const { t } = useI18n();
  const offered = getPartFinishes(item);
  if (!item || offered.length < 2) return null;
  const resolved = resolvePartFinish(item, currentId);
  // A restored build may use a color that is no longer offered: list it, as it is what the model shows.
  const finishes = resolved && !offered.some((f) => f.id === resolved.id) ? [...offered, resolved] : offered;
  // `default` and the part's own default finish both mean "native", so only one of them is highlighted.
  const native = finishes.find((f) => f.id === 'default')
    ?? finishes.find((f) => f.id === getDefaultPartFinishId(item)) ?? finishes[0];
  // Unknown ids are drawn with the native materials too.
  const activeId = (resolved ?? native).id;

  return (
    <div className="part-swatch-row" role="group" aria-label={t('parts.partColorLabel', { part: partLabel })}>
      {finishes.map((finish) => {
        const finishLabel = finish.id === 'default' ? t('parts.finishDefault') : finish.label;
        const active = finish.id === activeId;
        return (
          <button
            key={finish.id}
            type="button"
            className={`part-swatch-btn ${active ? 'active' : ''}`}
            title={finishLabel}
            aria-pressed={active}
            disabled={disabled}
            onClick={() => onSelect(isNativePartFinish(item, finish.id) ? undefined : finish.id)}
          >
            <span
              className={`swatch-dot ${finish.id === 'default' ? 'neutral' : ''}`}
              style={finish.id === 'default' ? undefined : {
                background: finish.isTwoTone
                  ? `linear-gradient(135deg, ${finish.albedoHex} 50%, ${finish.secondaryHex} 50%)`
                  : finish.swatchHex,
              }}
            />
            <span className="part-swatch-label">{finishLabel}</span>
          </button>
        );
      })}
    </div>
  );
}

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
  const [partPickerTarget, setPartPickerTarget] = useState<
    { kind: 'category'; category: PartCategory } | { kind: 'zone'; zone: (typeof EXTRA_FAN_ZONES)[number] } | null
  >(null);
  const [thumbBroken, setThumbBroken] = useState<string | null>(null);
  const [brokenPartThumbs, setBrokenPartThumbs] = useState<Record<string, true>>({});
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

  // A modeled AIO radiator in the top zone replaces the top fans with its own, which take the cooler's finish.
  const radiatorReplacesTopFans = isAioSelected
    && Boolean(catalogParts.find((i) => i.id === selection.cooler)?.radiatorGlbUrl)
    && (sockets.length === 0
      || sockets.some((s) => s.isRadiatorSocket && s.occupied && s.socketId.startsWith('socket_rad_top')));
  const selectPartFinish = (category: PartCategory, finishId: PartFinishId | undefined) => {
    const partFinishes = { ...config.partFinishes };
    if (finishId) partFinishes[category] = finishId;
    else delete partFinishes[category];
    const patch: Partial<StudioConfig> = { partFinishes };
    if (category === 'fan_top' || category === 'fan_rear') {
      // Per-socket colors would hide the zone-wide pick.
      const zone = category === 'fan_top' ? 'top' : 'rear';
      let mountOptions: MountOptions = config.mountOptions;
      for (const [socketId, slot] of Object.entries(config.mountOptions.fanSlots ?? {})) {
        if (slot.finishId === undefined || fanZoneOfSocket(socketId) !== zone) continue;
        mountOptions = { ...mountOptions, ...patchFanSlot(mountOptions, socketId, { finishId: undefined }) };
      }
      if (mountOptions !== config.mountOptions) patch.mountOptions = mountOptions;
    }
    patchConfig(patch);
  };
  const selectZoneFinish = (zoneSockets: readonly SocketMarkerInfo[], finishId: PartFinishId | undefined) => {
    let mountOptions: MountOptions = config.mountOptions;
    for (const { socketId } of zoneSockets) {
      mountOptions = { ...mountOptions, ...patchFanSlot(mountOptions, socketId, { finishId }) };
    }
    patchConfig({ mountOptions });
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
          const selectedItem = allCatItems.find((i) => i.id === selection[category])
            ?? catalogParts.find((i) => i.id === selection[category]);
          const categoryLabel = translateCategory(category, locale);
          const label =
            category === 'fan_top' && isAioSelected
              ? t('parts.radiatorFan')
              : config.caseId === 'formd-t1' && category === 'fan_top'
                ? t('parts.bottomFan')
                : categoryLabel;
          const previewUrl = resolvePartPreviewUrl(selectedItem);
          const isPickerOpen = partPickerTarget?.kind === 'category' && partPickerTarget.category === category;

          return (
            <div key={category} className="field-group">
              <div className="field-label-row">
                <span>{label}</span>
              </div>
              <button
                type="button"
                className={`case-picker-trigger part-picker-trigger ${!selectedItem ? 'empty' : ''}`}
                aria-label={label}
                aria-haspopup="dialog"
                aria-expanded={isPickerOpen}
                disabled={loading}
                onClick={() => {
                  onCatalogOpen?.();
                  setPartPickerTarget({ kind: 'category', category });
                }}
              >
                <span className="case-picker-trigger-thumb part-picker-trigger-thumb">
                  {previewUrl && !brokenPartThumbs[previewUrl] ? (
                    <img
                      src={previewUrl}
                      alt=""
                      onError={() => setBrokenPartThumbs((prev) => ({ ...prev, [previewUrl]: true }))}
                    />
                  ) : (
                    <PartCategoryIcon category={category} size={14} />
                  )}
                </span>
                <span className="case-picker-trigger-copy">
                  <span className="case-picker-trigger-name">
                    {selectedItem ? cleanPartName(selectedItem.name) : t('parts.partPickerEmptySlot')}
                  </span>
                  <span className="case-picker-trigger-meta">
                    {selectedItem ? formatPartSummaryMeta(selectedItem, locale) : t('parts.partPickerSelectHint')}
                  </span>
                </span>
                <LayoutGrid size={13} className="case-picker-trigger-icon" aria-hidden="true" />
              </button>
              <PartSwatchRow
                item={category === 'fan_top' && radiatorReplacesTopFans ? null : selectedItem}
                partLabel={label}
                currentId={config.partFinishes[category]}
                disabled={loading}
                onSelect={(finishId) => selectPartFinish(category, finishId)}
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
          // The first occupied socket stands for the zone; an emptied slot (`partId: null`) does not count.
          const shown = zoneSockets
            .map((s) => {
              const slot = config.mountOptions.fanSlots?.[s.socketId];
              return { partId: slot?.partId === undefined ? s.mountedPartId : slot.partId, finishId: slot?.finishId };
            })
            .find((s) => Boolean(s.partId));
          const currentValue = shown?.partId ?? '';
          const selectedZoneItem = compatibleFans.find((i) => i.id === currentValue)
            ?? catalogParts.find((i) => i.id === currentValue);
          const previewUrl = resolvePartPreviewUrl(selectedZoneItem);
          const isPickerOpen = partPickerTarget?.kind === 'zone' && partPickerTarget.zone === zone;

          return (
            <div key={`fan_zone_${zone}`} className="field-group">
              <div className="field-label-row">
                <span>{label}</span>
              </div>
              <button
                type="button"
                className={`case-picker-trigger part-picker-trigger ${!selectedZoneItem ? 'empty' : ''}`}
                aria-label={label}
                aria-haspopup="dialog"
                aria-expanded={isPickerOpen}
                disabled={loading}
                onClick={() => {
                  onCatalogOpen?.();
                  setPartPickerTarget({ kind: 'zone', zone });
                }}
              >
                <span className="case-picker-trigger-thumb part-picker-trigger-thumb">
                  {previewUrl && !brokenPartThumbs[previewUrl] ? (
                    <img
                      src={previewUrl}
                      alt=""
                      onError={() => setBrokenPartThumbs((prev) => ({ ...prev, [previewUrl]: true }))}
                    />
                  ) : (
                    <PartCategoryIcon category="fan_top" size={14} />
                  )}
                </span>
                <span className="case-picker-trigger-copy">
                  <span className="case-picker-trigger-name">
                    {selectedZoneItem ? cleanPartName(selectedZoneItem.name) : t('parts.partPickerEmptySlot')}
                  </span>
                  <span className="case-picker-trigger-meta">
                    {selectedZoneItem ? formatPartSummaryMeta(selectedZoneItem, locale) : t('parts.partPickerSelectHint')}
                  </span>
                </span>
                <LayoutGrid size={13} className="case-picker-trigger-icon" aria-hidden="true" />
              </button>
              <PartSwatchRow
                item={selectedZoneItem}
                partLabel={label}
                currentId={shown?.finishId}
                disabled={loading}
                onSelect={(finishId) => selectZoneFinish(zoneSockets, finishId)}
              />
            </div>
          );
        })}

        {(() => {
          if (!partPickerTarget) return null;
          if (partPickerTarget.kind === 'category') {
            const cat = partPickerTarget.category;
            const catItems = cat === 'fan_top'
              ? fansForZone('top')
              : cat === 'fan_rear'
                ? fansForZone('rear')
                : modeledParts.filter((item) => item.category === cat);
            const categoryLabel = translateCategory(cat, locale);
            const title =
              cat === 'fan_top' && isAioSelected
                ? t('parts.radiatorFan')
                : config.caseId === 'formd-t1' && cat === 'fan_top'
                  ? t('parts.bottomFan')
                  : categoryLabel;
            return (
              <PartPickerModal
                open
                title={title}
                category={cat}
                selectedPartId={selection[cat] ?? ''}
                items={catItems}
                allowEmpty
                emptyStateText={t('parts.noCategoryModels', { category: categoryLabel })}
                onClose={() => setPartPickerTarget(null)}
                onSelect={(id) => onPartChange(cat, id)}
              />
            );
          }
          const zone = partPickerTarget.zone;
          const zoneSockets = fanSocketsByZone.get(zone) ?? [];
          const compatibleFans = fansForZone(zone);
          const baseLabel = locale === 'en' ? EXTRA_FAN_ZONE_LABELS[zone].en : EXTRA_FAN_ZONE_LABELS[zone].ko;
          const title = zoneSockets.length > 1 ? `${baseLabel} (${zoneSockets.length})` : baseLabel;
          const shown = zoneSockets
            .map((s) => {
              const slot = config.mountOptions.fanSlots?.[s.socketId];
              return slot?.partId === undefined ? s.mountedPartId : slot.partId;
            })
            .find((id): id is string => Boolean(id));
          return (
            <PartPickerModal
              open
              title={title}
              category="fan_top"
              selectedPartId={shown ?? ''}
              items={compatibleFans}
              allowEmpty
              emptyStateText={t('parts.noCategoryModels', { category: baseLabel })}
              onClose={() => setPartPickerTarget(null)}
              onSelect={(id) => onFanZoneChange?.(zone, id)}
            />
          );
        })()}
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
