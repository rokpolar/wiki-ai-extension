import { useEffect, useMemo, useRef, useState } from 'react';
import { Check, X } from 'lucide-react';
import { isAioCooler } from '../engine/aioBuilder';
import { getCaseDefinition, getSeedCase } from '../engine/caseRegistry';
import { isPartCompatibleWithSocket } from '../engine/socketOverlay';
import type {
  BuildSelection,
  CaseId,
  HardwareCatalogItem,
  MountOptions,
  PartCategory,
  SocketMarkerInfo,
  VolumetricInterferenceItem,
} from '../engine/types';

export const SOCKET_POPOVER_WIDTH = 308;
export const SOCKET_POPOVER_MAX_HEIGHT = 440;
const MOBILE_BREAKPOINT = 768;
const MARGIN = 8;

interface Props {
  socket: SocketMarkerInfo;
  caseId: CaseId;
  /** Modeled catalog parts that can be offered in the picker. */
  parts: readonly HardwareCatalogItem[];
  selection: BuildSelection;
  mountOptions: MountOptions;
  interferences: readonly VolumetricInterferenceItem[];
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
function optionPatchForSocket(socketId: string, item: HardwareCatalogItem): Partial<MountOptions> | undefined {
  if (item.category === 'psu' && isSfxPsu(item)) {
    if (socketId === 'socket_psu_sfx_side') return { psuPosition: 'side' };
    if (socketId === 'socket_psu_sfx') return { psuPosition: 'front' };
    if (socketId === 'socket_psu_atx') return { psuPosition: 'atx-adapter' };
  }
  if (item.category === 'gpu') {
    if (socketId === 'socket_gpu_vertical') return { gpuMountMode: 'vertical' };
    if (socketId === 'socket_gpu_pcie') return { gpuMountMode: 'horizontal' };
  }
  return undefined;
}

export function SocketPopover({
  socket, caseId, parts, selection, mountOptions, interferences, viewportWidth, viewportHeight,
  onSelectPart, onChangeMountOptions, onClose,
}: Props) {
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

  const issues = interferences.filter((i) => i.socketA === socket.socketId || i.socketB === socket.socketId);
  const hasInterference = socket.hasInterference || issues.length > 0;
  const mountedItem = parts.find((p) => p.id === selection[socket.category]);
  const m2 = caseId === 'ncase-m2-round';
  const sandwich = (() => { try { return getSeedCase(caseId).layout === 'sandwich'; } catch { return false; } })();
  const supportsVerticalGpu = Boolean(getCaseDefinition(caseId).supportsVerticalGpu);
  const sfxMounted = socket.category === 'psu' && isSfxPsu(mountedItem);

  // Quick relocation of the already-mounted part onto this alternate socket.
  let relocate: { label: string; patch: Partial<MountOptions> } | null = null;
  if (sfxMounted) {
    if (socket.socketId === 'socket_psu_sfx_side' && mountOptions.psuPosition !== 'side')
      relocate = { label: '현재 파워를 측면 브래킷으로 이동', patch: { psuPosition: 'side' } };
    else if (socket.socketId === 'socket_psu_sfx' && mountOptions.psuPosition !== 'front')
      relocate = { label: '현재 파워를 전면 SFX로 이동', patch: { psuPosition: 'front' } };
    else if (socket.socketId === 'socket_psu_atx' && mountOptions.psuPosition !== 'atx-adapter')
      relocate = { label: 'ATX→SFX 어댑터로 이 위치에 장착', patch: { psuPosition: 'atx-adapter' } };
  }
  if (socket.category === 'gpu' && selection.gpu) {
    if (socket.socketId === 'socket_gpu_vertical' && mountOptions.gpuMountMode === 'horizontal')
      relocate = { label: '현재 GPU를 수직 장착(라이저)으로 이동', patch: { gpuMountMode: 'vertical' } };
    else if (socket.socketId === 'socket_gpu_pcie' && mountOptions.gpuMountMode === 'vertical')
      relocate = { label: '현재 GPU를 수평 직결로 이동', patch: { gpuMountMode: 'horizontal' } };
  }

  const aioCoolerMounted = isAioCooler(parts.find((p) => p.id === selection.cooler));
  const fanTopBlockedByAio = socket.category === 'fan_top' && aioCoolerMounted;
  const aio = socket.isRadiatorSocket || isAioCooler(mountedItem);
  const multiSlotCategory = socket.category === 'ram' || socket.category === 'fan_top' || socket.category === 'fan_rear';
  const detachLabel = multiSlotCategory ? '미장착 (전체 탈착)' : '미장착 (탈착)';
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

  const fanLabel = socket.category === 'fan_top' ? (caseId === 'formd-t1' ? '하단 팬' : '상단 팬') : '후면 팬';
  const inlineOptions: React.ReactNode[] = [];
  if (socket.category === 'psu' && selection.psu) {
    inlineOptions.push(<label key="flip" className="socket-option-row">
      <span>PSU 팬 반전</span>
      <input type="checkbox" checked={mountOptions.psuFlip} onChange={(e) => onChangeMountOptions({ psuFlip: e.target.checked })} />
    </label>);
    if (m2 && sfxMounted) inlineOptions.push(<div key="pos">{option('PSU 위치', 'psuPosition',
      [['front', '전면'], ['side', '측면'], ['atx-adapter', 'ATX→SFX 어댑터 장착']])}</div>);
  }
  if (socket.category === 'gpu' && selection.gpu && !sandwich && supportsVerticalGpu) {
    inlineOptions.push(<div key="gpu">{option('GPU 장착', 'gpuMountMode',
      [['horizontal', '수평 직결'], ['vertical', '수직 장착 (라이저)']])}</div>);
  }
  if ((socket.category === 'fan_top' || socket.category === 'fan_rear') && !fanTopBlockedByAio && selection[socket.category]) {
    const key = socket.category === 'fan_top' ? 'fanTopDirection' : 'fanRearDirection';
    inlineOptions.push(<div key="fan">{option(fanLabel, key, [['exhaust', '배기'], ['intake', '흡기']])}</div>);
    if (socket.hasRail) {
      const [minMm, maxMm] = socket.railRange ?? [-30, 30];
      inlineOptions.push(<label key="rail" className="socket-option-row slider">
        <span>팬 레일 이동 ({mountOptions.fanRailOffsetMm} mm)</span>
        <input type="range" aria-label="팬 레일 이동" min={minMm} max={maxMm} value={mountOptions.fanRailOffsetMm}
          onChange={(e) => onChangeMountOptions({ fanRailOffsetMm: e.target.valueAsNumber })} />
      </label>);
    }
  }
  if (socket.category === 'cooler' && selection.cooler) {
    inlineOptions.push(<div key="cooler">{aio
      ? option('AIO 호스 방향', 'aioHoseOrientationDeg', [[0, '0° 하단'], [90, '90° 우측'], [180, '180° 상단'], [270, '270° 좌측']])
      : option('공랭 쿨러', 'coolerOrientationDeg', [[0, '수평 0°'], [90, '수직 90°']])}</div>);
  }

  const status = hasInterference ? { text: '간섭', cls: 'warn' }
    : socket.occupied ? { text: '장착됨', cls: 'ok' } : { text: '비어 있음', cls: 'empty' };

  const mobile = viewportWidth <= MOBILE_BREAKPOINT;
  const maxHeight = Math.max(160, Math.min(SOCKET_POPOVER_MAX_HEIGHT, viewportHeight - MARGIN * 2));
  const style: React.CSSProperties = mobile ? {} : {
    left: Math.max(MARGIN, Math.min(socket.screenPos.x + 18, viewportWidth - SOCKET_POPOVER_WIDTH - MARGIN)),
    top: Math.max(MARGIN, Math.min(socket.screenPos.y - 24, viewportHeight - maxHeight - MARGIN)),
    width: SOCKET_POPOVER_WIDTH,
    maxHeight,
  };

  return (
    <div className={`socket-popover ${mobile ? 'sheet' : ''}`} role="dialog" aria-modal="false" aria-label={`${socket.label} 결착점`}
      style={style} data-testid="socket-popover">
      <header className="socket-popover-head">
        <strong>{socket.label}</strong>
        <span className="socket-pill iface" title="마운트 인터페이스">{socket.mountInterface}</span>
        <span className={`socket-pill ${status.cls}`}>{status.text}</span>
        <button type="button" className="socket-popover-close" aria-label="닫기" onClick={onClose}><X size={14} /></button>
      </header>
      <div className="socket-popover-body">
        {hasInterference && (
          <div className="socket-interference" role="alert">
            {issues.length ? issues.map((i) => <p key={i.id}>{i.message}</p>) : <p>다른 부품과 체적이 겹칩니다.</p>}
          </div>
        )}
        {fanTopBlockedByAio ? (
          <div className="socket-info-banner" role="status">
            AIO 라디에이터 장착 중에는 상단 단독 팬 슬롯이 비활성화됩니다. 쿨러 변경은 AIO 라디에이터 결착점을 사용해 주세요.
          </div>
        ) : (
          <>
            {relocate && (
              <button type="button" className="socket-relocate" onClick={() => onChangeMountOptions(relocate!.patch)}>
                {relocate.label}
              </button>
            )}
            <input ref={searchRef} type="search" className="socket-search" placeholder="호환 부품 검색" aria-label="호환 부품 검색"
              value={query} onChange={(e) => setQuery(e.target.value)} />
            <ul className="socket-part-list" aria-label="호환 부품">
              {socket.occupied && (
                <li><button type="button" className="socket-part detach" onClick={() => onSelectPart(socket.category, null)}>
                  {detachLabel}
                </button></li>
              )}
              {visible.map((item) => {
                const active = socket.mountedPartId === item.id;
                return (
                  <li key={item.id}>
                    <button type="button" className={`socket-part ${active ? 'active' : ''}`} aria-pressed={active}
                      onClick={() => onSelectPart(socket.category, item.id, optionPatchForSocket(socket.socketId, item))}>
                      <span className="socket-part-text">
                        <span className="socket-part-name">{item.name.replace(/^★\s*|\s*★$/g, '')}</span>
                        <span className="socket-part-sub">{[item.brand, item.subtitle].filter(Boolean).join(' · ')}</span>
                      </span>
                      {active && <Check size={14} aria-label="장착 중" />}
                    </button>
                  </li>
                );
              })}
              {visible.length === 0 && <li className="socket-empty">호환되는 3D 모델 부품이 없습니다</li>}
            </ul>
          </>
        )}
        {inlineOptions.length > 0 && <div className="socket-options">{inlineOptions}</div>}
      </div>
    </div>
  );
}
