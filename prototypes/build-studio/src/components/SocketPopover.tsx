import { useEffect, useMemo, useRef, useState } from 'react';
import { Check, X } from 'lucide-react';
import { isAioCooler } from '../engine/assembly/aioBuilder';
import { getCaseDefinition, getSeedCase } from '../engine/domain/caseRegistry';
import { isPartCompatibleWithSocket } from '../engine/assembly/socketOverlay';
import { isLegacyGpuPair, patchGpuSocketSelection, resolveActiveGpuSocketId } from '../engine/assembly/variableMounting';
import { fanZoneOfSocket, patchFanSlot, resolveFanSlotDirection } from '../engine/assembly/fanSlotLayout';
import { getPartFinishes } from '../engine/domain/partFinishes';
import { translateSocketLabel, useI18n } from '../i18n';
import type {
  BuildSelection,
  CaseId,
  HardwareCatalogItem,
  MountOptions,
  PartCategory,
  SocketMarkerInfo,
} from '../engine/domain/types';

export const SOCKET_POPOVER_WIDTH = 308;
export const SOCKET_POPOVER_MAX_HEIGHT = 440;
const MOBILE_BREAKPOINT = 768;
const MARGIN = 8;

interface Props {
  socket: SocketMarkerInfo;
  /** Optional list of all active sockets on the case (used to check whether a radiator occupies the top zone). */
  sockets?: readonly SocketMarkerInfo[];
  /** Optional list of all GPU sockets on the active case (enables multi-slot GPU switching). */
  gpuSockets?: readonly SocketMarkerInfo[];
  caseId: CaseId;
  /** Modeled catalog parts that can be offered in the picker. */
  parts: readonly HardwareCatalogItem[];
  selection: BuildSelection;
  mountOptions: MountOptions;
  viewportWidth: number;
  viewportHeight: number;
  onSelectPart: (category: PartCategory, partId: string | null, mountOptionPatch?: Partial<MountOptions>) => void;
  onChangeMountOptions: (patch: Partial<MountOptions>) => void;
  onClose: () => void;
}

const SFX = 'psu.sfx.v1';
const isSfxPsu = (item: HardwareCatalogItem | undefined) =>
  item?.category === 'psu' && (item.mountInterface ?? 'psu.sfx.v1') === SFX;

/** Mount option implied by plugging a part into this (alternate) socket. */
function optionPatchForSocket(
  socketId: string,
  item: HardwareCatalogItem,
  gpuSockets?: readonly SocketMarkerInfo[],
): Partial<MountOptions> | undefined {
  if (item.category === 'psu' && isSfxPsu(item)) {
    if (socketId === 'socket_psu_sfx_side') return { psuPosition: 'side' };
    if (socketId === 'socket_psu_sfx') return { psuPosition: 'front' };
    if (socketId === 'socket_psu_atx') return { psuPosition: 'atx-adapter' };
  }
  if (item.category === 'gpu') {
    return patchGpuSocketSelection(socketId, gpuSockets?.map((s) => s.socketId));
  }
  return undefined;
}

export function SocketPopover({
  socket, sockets, gpuSockets, caseId, parts, selection, mountOptions, viewportWidth, viewportHeight,
  onSelectPart, onChangeMountOptions, onClose,
}: Props) {
  const { locale, t } = useI18n();
  const [query, setQuery] = useState('');
  const searchRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  useEffect(() => {
    setQuery('');
    searchRef.current?.focus();
  }, [socket.socketId]);

  const compatible = useMemo(() => parts.filter((item) => isPartCompatibleWithSocket(item, socket)), [parts, socket]);
  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return compatible;
    return compatible.filter((item) =>
      [item.name, item.brand, item.subtitle, item.wikiTitle, ...(item.wikiAliases ?? [])]
        .some((text) => text?.toLowerCase().includes(q)));
  }, [compatible, query]);

  const mountedItem = parts.find((p) => p.id === selection[socket.category]);
  const m2 = caseId === 'ncase-m2-round';
  const sandwich = (() => { try { return getSeedCase(caseId).layout === 'sandwich'; } catch { return false; } })();
  const supportsVerticalGpu = Boolean(getCaseDefinition(caseId).supportsVerticalGpu);
  const sfxMounted = socket.category === 'psu' && isSfxPsu(mountedItem);

  // Quick relocation of the already-mounted part onto this alternate socket.
  let relocate: { label: string; patch: Partial<MountOptions> } | null = null;
  if (sfxMounted) {
    if (socket.socketId === 'socket_psu_sfx_side' && mountOptions.psuPosition !== 'side')
      relocate = { label: t('socket.relocate.psuSide'), patch: { psuPosition: 'side' } };
    else if (socket.socketId === 'socket_psu_sfx' && mountOptions.psuPosition !== 'front')
      relocate = { label: t('socket.relocate.psuFront'), patch: { psuPosition: 'front' } };
    else if (socket.socketId === 'socket_psu_atx' && mountOptions.psuPosition !== 'atx-adapter')
      relocate = { label: t('socket.relocate.psuAtxAdapter'), patch: { psuPosition: 'atx-adapter' } };
  }
  const gpuIds = gpuSockets?.map((s) => s.socketId);
  const legacyGpuPair = !gpuIds || isLegacyGpuPair(gpuIds);
  const hasMultiGpuSockets = Boolean(gpuSockets && gpuSockets.length >= 2);
  if (socket.category === 'gpu' && selection.gpu && !socket.occupied) {
    if (legacyGpuPair && socket.socketId === 'socket_gpu_vertical' && mountOptions.gpuMountMode === 'horizontal')
      relocate = { label: t('socket.relocate.gpuVertical'), patch: patchGpuSocketSelection(socket.socketId, gpuIds) };
    else if (legacyGpuPair && socket.socketId === 'socket_gpu_pcie' && mountOptions.gpuMountMode === 'vertical')
      relocate = { label: t('socket.relocate.gpuHorizontal'), patch: patchGpuSocketSelection(socket.socketId, gpuIds) };
    else if (hasMultiGpuSockets) {
      const targetLabel = translateSocketLabel(socket.label, locale);
      relocate = {
        label: locale === 'en' ? `Move GPU to ${targetLabel}` : `현재 GPU를 ${targetLabel}(으)로 이동`,
        patch: patchGpuSocketSelection(socket.socketId, gpuIds),
      };
    }
  }

  const aioCoolerMounted = isAioCooler(parts.find((p) => p.id === selection.cooler));
  const fanZone = fanZoneOfSocket(socket.socketId);
  // Every fan zone (top/bottom/front/rear/side) is controlled per slot via `fanSlots`.
  const isAnyFanSocket = fanZone !== null;
  const topRadiatorOccupied = sockets && sockets.length > 0
    ? sockets.some((s) => s.isRadiatorSocket && s.occupied && s.socketId.startsWith('socket_rad_top'))
    : !socket.occupied || socket.isRadiatorSocket;
  const fanTopBlockedByAio = fanZone === 'top' && aioCoolerMounted && topRadiatorOccupied;
  const aio = socket.isRadiatorSocket || isAioCooler(mountedItem);
  const multiSlotCategory = socket.category === 'ram';
  const detachLabel = isAnyFanSocket
    ? t('socket.detachSlot')
    : multiSlotCategory ? t('socket.detachAll') : t('socket.detachSingle');
  const onDetach = () => {
    if (isAnyFanSocket) onChangeMountOptions(patchFanSlot(mountOptions, socket.socketId, {
      partId: null, finishId: undefined,
    }));
    else onSelectPart(socket.category, null);
  };
  const onPick = (item: HardwareCatalogItem) => {
    if (isAnyFanSocket) {
      const prevFinish = mountOptions.fanSlots?.[socket.socketId]?.finishId;
      const finishId = getPartFinishes(item).some((f) => f.id === prevFinish) ? prevFinish : undefined;
      onChangeMountOptions(patchFanSlot(mountOptions, socket.socketId, { partId: item.id, finishId }));
    } else onSelectPart(socket.category, item.id, optionPatchForSocket(socket.socketId, item, gpuSockets));
  };
  const option = <K extends keyof MountOptions>(label: string, key: K, choices: [MountOptions[K], string][]) => (
    <label className="socket-option-row">
      <span>{label}</span>
      <select aria-label={label} value={String(mountOptions[key])} onChange={(event) => {
        const choice = choices.find(([id]) => String(id) === event.target.value);
        if (choice) onChangeMountOptions({ [key]: choice[0] } as Partial<MountOptions>);
      }}>
        {choices.map(([id, text]) => <option key={String(id)} value={String(id)}>{text}</option>)}
      </select>
    </label>
  );

  const inlineOptions: React.ReactNode[] = [];
  if (socket.category === 'psu' && selection.psu) {
    inlineOptions.push(<label key="flip" className="socket-option-row">
      <span>{t('mount.psuFlip')}</span>
      <input type="checkbox" checked={mountOptions.psuFlip} onChange={(e) => onChangeMountOptions({ psuFlip: e.target.checked })} />
    </label>);
    if (m2 && sfxMounted) inlineOptions.push(<div key="pos">{option(t('mount.psuPosition'), 'psuPosition',
      [['front', t('mount.psuPos.front')], ['side', t('mount.psuPos.side')], ['atx-adapter', t('mount.psuPos.atxAdapter')]])}</div>);
  }
  if (socket.category === 'gpu' && selection.gpu && (hasMultiGpuSockets || (!sandwich && supportsVerticalGpu))) {
    if (hasMultiGpuSockets && !legacyGpuPair) {
      inlineOptions.push(
        <label key="gpu" className="socket-option-row">
          <span>{t('mount.gpuMount')}</span>
          <select
            aria-label={t('mount.gpuMount')}
            value={resolveActiveGpuSocketId(gpuSockets!, mountOptions)}
            onChange={(event) => onChangeMountOptions(patchGpuSocketSelection(event.target.value, gpuIds))}
          >
            {gpuSockets!.map((sock) => (
              <option key={sock.socketId} value={sock.socketId}>
                {translateSocketLabel(sock.label, locale)}
              </option>
            ))}
          </select>
        </label>,
      );
    } else {
      inlineOptions.push(<div key="gpu">{option(t('mount.gpuMount'), 'gpuMountMode',
        [['horizontal', t('mount.gpuMount.horizontal')], ['vertical', t('mount.gpuMount.vertical')]])}</div>);
    }
  }
  if (isAnyFanSocket && !fanTopBlockedByAio && socket.occupied) {
    const dirLabel = translateSocketLabel(socket.label, locale);
    inlineOptions.push(<label key="slot-dir" className="socket-option-row">
      <span>{dirLabel}</span>
      <select aria-label={dirLabel} value={resolveFanSlotDirection(socket.socketId, mountOptions)} onChange={(event) => {
        const direction = event.target.value === 'exhaust' ? 'exhaust' : 'intake';
        onChangeMountOptions(patchFanSlot(mountOptions, socket.socketId, { direction }));
      }}>
        <option value="exhaust">{t('mount.fanDir.exhaust')}</option>
        <option value="intake">{t('mount.fanDir.intake')}</option>
      </select>
    </label>);
    if (socket.hasRail) {
      // Neighbour-clamped safe range first so the slider never drives a fan into a mounted peer.
      const [minMm, maxMm] = socket.railSafeRange ?? socket.railRange ?? [-30, 30];
      const rawOffset = socket.railOffsetMm
        ?? mountOptions.fanSlots?.[socket.socketId]?.railOffsetMm
        ?? (fanZone === 'top' || fanZone === 'rear' ? mountOptions.fanRailOffsetMm : 0);
      const clampedVal = Math.min(maxMm, Math.max(minMm, rawOffset));
      const locked = minMm >= maxMm;
      inlineOptions.push(<label key="slot-rail" className="socket-option-row slider">
        <span>{t('socket.fanOffsetLabel', { mm: clampedVal })}</span>
        <input type="range" aria-label={t('mount.fanRailOffsetAria')} min={minMm} max={maxMm} value={clampedVal}
          disabled={locked} title={locked ? t('manip.railLockedTitle') : undefined}
          onChange={(e) => onChangeMountOptions(patchFanSlot(mountOptions, socket.socketId, { railOffsetMm: e.target.valueAsNumber }))} />
      </label>);
    }
  }
  if (socket.category === 'cooler' && selection.cooler) {
    inlineOptions.push(<div key="cooler">{aio
      ? option(t('mount.aioHose'), 'aioHoseOrientationDeg', [
        [0, t('mount.aioHose.0')],
        [90, t('mount.aioHose.90')],
        [180, t('mount.aioHose.180')],
        [270, t('mount.aioHose.270')],
      ])
      : option(t('mount.airCooler'), 'coolerOrientationDeg', [
        [0, t('mount.airCooler.0')],
        [90, t('mount.airCooler.90')],
      ])}</div>);
  }

  const status = socket.occupied
    ? { text: t('socket.status.occupied'), cls: 'ok' }
    : { text: t('socket.status.empty'), cls: 'empty' };
  const socketLabel = translateSocketLabel(socket.label, locale);

  const mobile = viewportWidth <= MOBILE_BREAKPOINT;
  const maxHeight = Math.max(160, Math.min(SOCKET_POPOVER_MAX_HEIGHT, viewportHeight - MARGIN * 2));
  const style: React.CSSProperties = mobile ? {} : {
    left: Math.max(MARGIN, Math.min(socket.screenPos.x + 18, viewportWidth - SOCKET_POPOVER_WIDTH - MARGIN)),
    top: Math.max(MARGIN, Math.min(socket.screenPos.y - 24, viewportHeight - maxHeight - MARGIN)),
    width: SOCKET_POPOVER_WIDTH,
    maxHeight,
  };

  return (
    <div className={`socket-popover ${mobile ? 'sheet' : ''}`} role="dialog" aria-modal="false" aria-label={t('socket.popoverAria', { label: socketLabel })}
      style={style} data-testid="socket-popover">
      <header className="socket-popover-head">
        <strong>{socketLabel}</strong>
        <span className="socket-pill iface" title={t('socket.mountInterfaceTitle')}>{socket.mountInterface}</span>
        <span className={`socket-pill ${status.cls}`}>{status.text}</span>
        <button type="button" className="icon-close-btn ghost socket-popover-close" aria-label={t('common.close')} onClick={onClose}><X size={14} /></button>
      </header>
      <div className="socket-popover-body">
        {fanTopBlockedByAio ? (
          <div className="socket-info-banner" role="status">
            {t('socket.aioBlockedBanner')}
          </div>
        ) : (
          <>
            {relocate && (
              <button type="button" className="top-btn active socket-relocate" onClick={() => onChangeMountOptions(relocate!.patch)}>
                {relocate.label}
              </button>
            )}
            <input ref={searchRef} type="search" className="text-input" placeholder={t('socket.searchPlaceholder')} aria-label={t('socket.searchPlaceholder')}
              value={query} onChange={(e) => setQuery(e.target.value)} />
            <ul className="socket-part-list" aria-label={t('socket.listAria')}>
              {socket.occupied && (
                <li><button type="button" className="socket-part detach" onClick={onDetach}>
                  {detachLabel}
                </button></li>
              )}
              {visible.map((item) => {
                const active = socket.mountedPartId === item.id;
                return (
                  <li key={item.id}>
                    <button type="button" className={`socket-part ${active ? 'active' : ''}`} aria-pressed={active}
                      onClick={() => onPick(item)}>
                      <span className="socket-part-text">
                        <span className="socket-part-name">{item.name.replace(/^★\s*|\s*★$/g, '')}</span>
                        <span className="socket-part-sub">{[item.brand, item.subtitle].filter(Boolean).join(' / ')}</span>
                      </span>
                      {active && <Check size={14} aria-label={t('socket.mountedAria')} />}
                    </button>
                  </li>
                );
              })}
              {visible.length === 0 && <li className="socket-empty">{t('socket.emptyCompatible')}</li>}
            </ul>
          </>
        )}
        {inlineOptions.length > 0 && <div className="socket-options">{inlineOptions}</div>}
      </div>
    </div>
  );
}
