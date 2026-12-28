import { patchGpuSocketSelection, resolveActiveGpuSocketId } from '../engine/assembly/variableMounting';
import { getCaseDefinition, getSeedCase } from '../engine/domain/caseRegistry';
import type { BuildSelection, CaseId, MountOptions, SocketMarkerInfo } from '../engine/domain/types';
import { translateSocketLabel, useI18n } from '../i18n';

interface Props {
  caseId: CaseId;
  selection: BuildSelection;
  sfx: boolean;
  aio: boolean;
  value: MountOptions;
  /** Optional discovered GPU mount sockets from the loaded case GLB (supports 2+ arbitrary GPU slots). */
  gpuSockets?: readonly SocketMarkerInfo[];
  showParticles?: boolean;
  onParticlesChange?: (show: boolean) => void;
  onChange: (options: MountOptions) => void;
}

export function MountControls({ caseId, selection, sfx, aio, value, gpuSockets, onChange, showParticles, onParticlesChange }: Props) {
  const { locale, t } = useI18n();
  const m2 = caseId === 'ncase-m2-round';
  const sandwich = (() => { try { return getSeedCase(caseId).layout === 'sandwich'; } catch { return false; } })();
  const supportsVerticalGpu = Boolean(getCaseDefinition(caseId).supportsVerticalGpu);
  const top = selection.fan_top && !aio;
  const rear = Boolean(selection.fan_rear);
  const multiGpu = Boolean(gpuSockets && gpuSockets.length > 1);
  const change = (patch: Partial<MountOptions>) => onChange({ ...value, ...patch });
  function select<K extends keyof MountOptions>(label: string, key: K, choices: [MountOptions[K], string][]) {
    return <label className="toggle-row">
      {label}
      <select aria-label={label} value={String(value[key])} onChange={event => {
        const choice = choices.find(([id]) => String(id) === event.target.value);
        if (choice) change({ [key]: choice[0] });
      }}>
        {choices.map(([id, text]) => <option key={String(id)} value={String(id)}>{text}</option>)}
      </select>
    </label>;
  }
  const gpuIds = gpuSockets?.map((s) => s.socketId) ?? [];
  const activeGpuSocketId = gpuSockets ? resolveActiveGpuSocketId(gpuSockets, value) : '';
  if (!(selection.psu || selection.gpu || selection.cooler || top || rear)) return null;
  return <details className="disclosure mount-controls">
    <summary>{t('mount.summary')}</summary>
    <div className="disclosure-body">
    {selection.psu && m2 && sfx && select(t('mount.psuPosition'), 'psuPosition', [
      ['front', t('mount.psuPos.front')],
      ['side', t('mount.psuPos.side')],
      ['atx-adapter', t('mount.psuPos.atxAdapter')],
    ])}
    {selection.psu && <label className="toggle-row">{t('mount.psuFlip')}
      <input type="checkbox" checked={value.psuFlip} onChange={e => change({ psuFlip: e.target.checked })}/>
    </label>}
    {selection.gpu && (multiGpu ? (
      <label className="toggle-row">
        {t('mount.gpuMount')}
        <select
          aria-label={t('mount.gpuMount')}
          value={activeGpuSocketId}
          onChange={(event) => {
            const patch = patchGpuSocketSelection(event.target.value, gpuIds);
            change(value.gpuSocketId && !('gpuSocketId' in patch) ? { ...patch, gpuSocketId: undefined } : patch);
          }}
        >
          {gpuSockets!.map((sock) => (
            <option key={sock.socketId} value={sock.socketId}>
              {translateSocketLabel(sock.label, locale)}
            </option>
          ))}
        </select>
      </label>
    ) : sandwich ? <p>{t('mount.gpuSandwichRiser')}</p> : supportsVerticalGpu ?
      select(t('mount.gpuMount'), 'gpuMountMode', [
        ['horizontal', t('mount.gpuMount.horizontal')],
        ['vertical', t('mount.gpuMount.vertical')],
      ]) : null)}
    {top && select(caseId === 'formd-t1' ? t('mount.fanBottom') : t('mount.fanTop'), 'fanTopDirection', [
      ['exhaust', t('mount.fanDir.exhaust')],
      ['intake', t('mount.fanDir.intake')],
    ])}
    {rear && select(t('mount.fanRear'), 'fanRearDirection', [
      ['exhaust', t('mount.fanDir.exhaust')],
      ['intake', t('mount.fanDir.intake')],
    ])}
    {m2 && (top || rear) && <label className="slider-row">
      <span>{t('mount.fanRailOffset', { mm: value.fanRailOffsetMm })}</span>
      <input type="range" min={-30} max={30} value={value.fanRailOffsetMm}
        onChange={e => change({ fanRailOffsetMm: e.target.valueAsNumber })}/>
    </label>}
    {selection.cooler && (aio
      ? select(t('mount.aioHose'), 'aioHoseOrientationDeg', [
        [0, t('mount.aioHose.0')],
        [90, t('mount.aioHose.90')],
        [180, t('mount.aioHose.180')],
        [270, t('mount.aioHose.270')],
      ])
      : select(t('mount.airCooler'), 'coolerOrientationDeg', [
        [0, t('mount.airCooler.0')],
        [90, t('mount.airCooler.90')],
      ]))}
    {onParticlesChange && <label className="toggle-row">{t('mount.showAirflow')}
      <input type="checkbox" checked={showParticles} onChange={e => onParticlesChange(e.target.checked)}/>
    </label>}
    </div>
  </details>;
}
