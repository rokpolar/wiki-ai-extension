import { getCaseDefinition, getSeedCase } from '../engine/domain/caseRegistry';
import type { BuildSelection, CaseId, MountOptions } from '../engine/domain/types';

interface Props {
  caseId: CaseId;
  selection: BuildSelection;
  sfx: boolean;
  aio: boolean;
  value: MountOptions;
  showParticles?: boolean;
  onParticlesChange?: (show: boolean) => void;
  onChange: (options: MountOptions) => void;
}

export function MountControls({ caseId, selection, sfx, aio, value, onChange, showParticles, onParticlesChange }: Props) {
  const m2 = caseId === 'ncase-m2-round';
  const sandwich = getSeedCase(caseId).layout === 'sandwich';
  const supportsVerticalGpu = Boolean(getCaseDefinition(caseId).supportsVerticalGpu);
  const top = selection.fan_top && !aio;
  const rear = !sandwich && selection.fan_rear;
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
  if (!(selection.psu || selection.gpu || selection.cooler || top || rear)) return null;
  return <details className="panel-section mount-controls">
    <summary>장착 위치 · 방향</summary>
    {selection.psu && m2 && sfx && select('PSU 위치', 'psuPosition', [
      ['front', '전면'], ['side', '측면'], ['atx-adapter', 'ATX→SFX 어댑터 장착'],
    ])}
    {selection.psu && <label className="toggle-row">PSU 팬 반전
      <input type="checkbox" checked={value.psuFlip} onChange={e => change({ psuFlip: e.target.checked })}/>
    </label>}
    {selection.gpu && (sandwich ? <p>GPU · 샌드위치 기본 라이저</p> : supportsVerticalGpu ?
      select('GPU 장착', 'gpuMountMode', [['horizontal', '수평 직결'], ['vertical', '수직 장착 (라이저)']]) : null)}
    {top && select(caseId === 'formd-t1' ? '하단 팬' : '상단 팬', 'fanTopDirection', [['exhaust', '배기'], ['intake', '흡기']])}
    {rear && select('후면 팬', 'fanRearDirection', [['exhaust', '배기'], ['intake', '흡기']])}
    {m2 && (top || rear) && <label className="slider-row">
      <span>팬 레일 이동 ({value.fanRailOffsetMm} mm)</span>
      <input type="range" min={-30} max={30} value={value.fanRailOffsetMm}
        onChange={e => change({ fanRailOffsetMm: e.target.valueAsNumber })}/>
    </label>}
    {selection.cooler && (aio
      ? select('AIO 호스 방향', 'aioHoseOrientationDeg', [[0, '0° 하단'], [90, '90° 우측'], [180, '180° 상단'], [270, '270° 좌측']])
      : select('공랭 쿨러', 'coolerOrientationDeg', [[0, '수평 0°'], [90, '수직 90°']]))}
    {onParticlesChange && <label className="toggle-row">공기 흐름 표시
      <input type="checkbox" checked={showParticles} onChange={e => onParticlesChange(e.target.checked)}/>
    </label>}
  </details>;
}
