// @vitest-environment jsdom
import { act, type MutableRefObject } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CameraBar } from '../../src/components/studio/CameraBar';
import { DetachedPanelsChip } from '../../src/components/studio/DetachedPanelsChip';
import { PartManipulationBar } from '../../src/components/studio/PartManipulationBar';
import {
  useInteractiveManipulation, type InteractiveManipulationApi, type InteractiveManipulationOptions,
} from '../../src/hooks/useInteractiveManipulation';
import type { StudioEngine } from '../../src/engine/StudioEngine';
import {
  EMPTY_INTERACTIVE_SNAPSHOT, type ActiveDragInfo, type InteractiveSnapshot, type SelectedHardwareInfo,
} from '../../src/engine/domain/interactionTypes';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  document.body.innerHTML = '';
  vi.clearAllMocks();
});

const button = (text: string) =>
  [...host.querySelectorAll('button')].find((b) => b.textContent?.includes(text)) as HTMLButtonElement | undefined;
const click = (el: HTMLElement | null | undefined) => {
  expect(el).toBeTruthy();
  act(() => el!.click());
};

const selected = (over: Partial<SelectedHardwareInfo> = {}): SelectedHardwareInfo => ({
  socketId: 'socket_gpu', category: 'gpu', partId: 'gpu-a', partName: '★ RTX 4080 SFF ★',
  socketLabel: '그래픽카드 슬롯', pulledOut: false, canRotate: false, rotateLabel: null,
  hasRail: false, snapTargets: [], ...over,
});
const snap = (over: Partial<InteractiveSnapshot> = {}): InteractiveSnapshot => ({
  ...EMPTY_INTERACTIVE_SNAPSHOT, enabled: true, ...over,
});

describe('CameraBar interactive toggle', () => {
  const baseProps = {
    socketMarkersOpen: false, socketToggleDisabled: false,
    onCameraAngle: vi.fn(), onToggleSocketMarkers: vi.fn(),
  };

  it('omits the 직접 조작 button without a toggle handler', () => {
    act(() => root.render(<CameraBar {...baseProps} />));
    expect(button('직접 조작')).toBeUndefined();
  });

  it('renders 직접 조작 with aria-pressed, disabled state and click callback', () => {
    const onToggle = vi.fn();
    act(() => root.render(<CameraBar {...baseProps} interactiveMode={false} onToggleInteractiveMode={onToggle} />));
    const btn = button('직접 조작')!;
    expect(btn.getAttribute('aria-pressed')).toBe('false');
    expect(btn.disabled).toBe(false);
    click(btn);
    expect(onToggle).toHaveBeenCalledTimes(1);

    act(() => root.render(<CameraBar {...baseProps} interactiveMode onToggleInteractiveMode={onToggle} />));
    expect(button('직접 조작')!.getAttribute('aria-pressed')).toBe('true');
    expect(button('직접 조작')!.classList.contains('active')).toBe(true);

    act(() => root.render(
      <CameraBar {...baseProps} interactiveMode interactiveToggleDisabled onToggleInteractiveMode={onToggle} />,
    ));
    expect(button('직접 조작')!.disabled).toBe(true);
    act(() => button('직접 조작')!.click());
    expect(onToggle).toHaveBeenCalledTimes(1);
  });
});

describe('DetachedPanelsChip', () => {
  const onRestorePanel = vi.fn();
  const onRestoreAll = vi.fn();

  it('renders nothing when no panels are detached', () => {
    act(() => root.render(<DetachedPanelsChip panels={[]} onRestorePanel={onRestorePanel} onRestoreAll={onRestoreAll} />));
    expect(host.innerHTML).toBe('');
  });

  it('restores an individual panel by uuid and all panels via 모두 닫기', () => {
    const panels = [
      { uuid: 'uuid-left', label: '좌측 패널', partGroup: 1 },
      { uuid: 'uuid-top', label: '상단 패널', partGroup: 2 },
    ];
    act(() => root.render(<DetachedPanelsChip panels={panels} onRestorePanel={onRestorePanel} onRestoreAll={onRestoreAll} />));
    expect(host.querySelector('[data-testid="detached-panels-chip"]')?.textContent).toContain('탈거 2');
    click(button('상단 패널'));
    expect(onRestorePanel).toHaveBeenCalledWith('uuid-top');
    click(button('좌측 패널'));
    expect(onRestorePanel).toHaveBeenLastCalledWith('uuid-left');
    click(button('모두 닫기'));
    expect(onRestoreAll).toHaveBeenCalledTimes(1);
    expect(onRestorePanel).toHaveBeenCalledTimes(2);
  });
});

describe('PartManipulationBar', () => {
  const handlers = {
    onTogglePullOut: vi.fn(), onRotate: vi.fn(), onOpenReplace: vi.fn(),
    onClearSelection: vi.fn(), onResetAll: vi.fn(),
  };
  const render = (snapshot: InteractiveSnapshot, withReplace = true) => act(() => root.render(
    <PartManipulationBar snapshot={snapshot} {...handlers} onOpenReplace={withReplace ? handlers.onOpenReplace : undefined} />,
  ));
  const testId = (id: string) => host.querySelector(`[data-testid="${id}"]`);

  it('renders nothing when interactive mode is disabled and nothing is selected', () => {
    render(EMPTY_INTERACTIVE_SNAPSHOT);
    expect(host.innerHTML).toBe('');
  });

  it('shows the one-line guide, then hover hints for panels and parts', () => {
    render(snap());
    expect(testId('interactive-mode-hint')?.textContent).toContain('직접 조작 · 패널 클릭 탈거 · 부품 클릭/드래그');

    render(snap({ hovered: { kind: 'panel', uuid: 'p1', label: '좌측 패널' } }));
    expect(testId('interactive-mode-hint')).toBeNull();
    expect(testId('interactive-hover-hint')?.textContent).toBe('좌측 패널 · 클릭해 탈거');

    render(snap({
      hovered: { kind: 'part', socketId: 'socket_gpu', category: 'gpu', label: 'GPU', partName: '★ RTX 4080 SFF' },
    }));
    expect(testId('interactive-hover-hint')?.textContent).toBe('RTX 4080 SFF · 클릭 선택 · 드래그 이동');
  });

  it('renders the selected-part toolbar with all actions wired', () => {
    render(snap({
      selectedPart: selected({
        canRotate: true, rotateLabel: '90° 회전', hasRail: true, railOffsetMm: 8,
        snapTargets: [{ socketId: 'socket_gpu_alt', label: '하단 슬롯', position: [0, 0, 0], mountOptionPatch: {} }],
      }),
    }));
    const bar = testId('part-manipulation-bar')!;
    expect(bar.getAttribute('role')).toBe('toolbar');
    expect(bar.querySelector('strong')?.textContent).toBe('RTX 4080 SFF');
    expect(bar.textContent).not.toContain('★');
    expect(bar.querySelector('.pmb-socket')?.textContent).toBe('그래픽카드 슬롯');
    expect(bar.textContent).toContain('8mm · 드래그 이동');
    expect(bar.textContent).toContain('드래그로 위치 이동');

    const pull = button('꺼내기')!;
    expect(pull.getAttribute('aria-pressed')).toBe('false');
    click(pull);
    expect(handlers.onTogglePullOut).toHaveBeenCalledTimes(1);
    click(button('90° 회전'));
    expect(handlers.onRotate).toHaveBeenCalledTimes(1);
    click(button('교체'));
    expect(handlers.onOpenReplace).toHaveBeenCalledWith('socket_gpu');
    const reset = button('초기화')!;
    expect(reset.getAttribute('title')).toBe('탈거한 패널과 꺼낸 부품을 원위치로 복귀');
    click(reset);
    expect(handlers.onResetAll).toHaveBeenCalledTimes(1);
    click(host.querySelector<HTMLButtonElement>('button[aria-label="선택 해제"]'));
    expect(handlers.onClearSelection).toHaveBeenCalledTimes(1);
  });

  it('toggles 꺼내기 → 원위치 and hides optional controls when not applicable', () => {
    render(snap({ selectedPart: selected({ pulledOut: true }) }), false);
    const pull = button('원위치')!;
    expect(pull.getAttribute('aria-pressed')).toBe('true');
    expect(pull.classList.contains('active')).toBe(true);
    expect(button('꺼내기')).toBeUndefined();
    expect(button('회전')).toBeUndefined();
    expect(button('교체')).toBeUndefined();
    expect(host.querySelector('.pmb-badge')).toBeNull();
  });

  it('shows drag badges for rail, snap and pullout drags', () => {
    const drag = (over: Partial<ActiveDragInfo> & Pick<ActiveDragInfo, 'kind'>) =>
      snap({ activeDrag: { socketId: 'socket_fan', partName: '★ NF-A12x25', ...over }, selectedPart: selected() });
    const badge = () => testId('interactive-drag-badge');

    render(drag({ kind: 'rail', railOffsetMm: 12 }));
    expect(testId('part-manipulation-bar')).toBeNull();
    expect(badge()?.getAttribute('role')).toBe('status');
    expect(badge()?.textContent).toBe('NF-A12x25 · 레일 이동 12 mm');

    render(drag({ kind: 'snap', snappedLabel: '상단 팬' }));
    expect(badge()?.textContent).toBe('NF-A12x25 → 상단 팬 스냅 준비');
    render(drag({ kind: 'snap', snappedLabel: null }));
    expect(badge()?.textContent).toBe('NF-A12x25 · 호환 결착점으로 드래그');

    render(drag({ kind: 'pullout', pullOutRatio: 0.456 }));
    expect(badge()?.textContent).toBe('NF-A12x25 · 당겨서 꺼내기 (46%)');
  });
});

describe('useInteractiveManipulation', () => {
  const engine = {
    setInteractiveMode: vi.fn(),
    rotateSelectedPart: vi.fn(),
    toggleSelectedPartPullOut: vi.fn(),
    selectInteractivePart: vi.fn(),
  };
  const engineRef = { current: engine as unknown as StudioEngine } as MutableRefObject<StudioEngine | null>;
  const onCloseSocketPopover = vi.fn();
  let api: InteractiveManipulationApi;

  function Harness(props: Omit<InteractiveManipulationOptions, 'engineRef' | 'onCloseSocketPopover'>) {
    api = useInteractiveManipulation({ engineRef, onCloseSocketPopover, ...props });
    return null;
  }
  const mount = (over: Partial<Omit<InteractiveManipulationOptions, 'engineRef' | 'onCloseSocketPopover'>> = {}) =>
    act(() => root.render(<Harness comparing={false} loading={false} sandboxPreviewActive={false} {...over} />));
  const enable = () => act(() => api.toggleInteractiveMode());
  const select = () => act(() => api.setSnapshot(snap({ selectedPart: selected() })));
  const press = (key: string, init: KeyboardEventInit = {}, target: EventTarget = document.body) => {
    const event = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...init });
    act(() => { target.dispatchEvent(event); });
    return event;
  };
  const engineActions = () => [engine.rotateSelectedPart, engine.toggleSelectedPartPullOut, engine.selectInteractivePart];

  it('toggleInteractiveMode enables the engine and closes the socket popover', () => {
    mount();
    expect(api.interactiveMode).toBe(false);
    enable();
    expect(api.interactiveMode).toBe(true);
    expect(api.effectiveOn).toBe(true);
    expect(engine.setInteractiveMode).toHaveBeenLastCalledWith(true);
    expect(onCloseSocketPopover).toHaveBeenCalledTimes(1);

    enable();
    expect(api.interactiveMode).toBe(false);
    expect(engine.setInteractiveMode).toHaveBeenLastCalledWith(false);
    expect(onCloseSocketPopover).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['comparing', { comparing: true }],
    ['sandboxPreviewActive', { sandboxPreviewActive: true }],
  ] as const)('drops interactive mode when %s turns on', (_label, over) => {
    mount();
    enable();
    expect(engine.setInteractiveMode).toHaveBeenLastCalledWith(true);
    mount(over);
    expect(api.interactiveMode).toBe(false);
    expect(api.effectiveOn).toBe(false);
    expect(engine.setInteractiveMode).toHaveBeenLastCalledWith(false);
    // The user request was cleared, so ending compare/preview does not re-enable it.
    mount();
    expect(api.interactiveMode).toBe(false);
    expect(engine.setInteractiveMode).toHaveBeenLastCalledWith(false);
  });

  it('routes R / I / Escape to the engine when a part is selected', () => {
    mount();
    enable();
    select();
    expect(press('r').defaultPrevented).toBe(true);
    press('R');
    expect(engine.rotateSelectedPart).toHaveBeenCalledTimes(2);
    press('i');
    press('I');
    expect(engine.toggleSelectedPartPullOut).toHaveBeenCalledTimes(2);
    press('Escape');
    expect(engine.selectInteractivePart).toHaveBeenCalledWith(null);
  });

  it('ignores Cmd+R / Ctrl+R and keys typed into an input', () => {
    mount();
    enable();
    select();
    expect(press('r', { metaKey: true }).defaultPrevented).toBe(false);
    press('r', { ctrlKey: true });
    press('i', { metaKey: true });

    const input = document.createElement('input');
    document.body.appendChild(input);
    input.focus();
    press('r', {}, input);
    press('i', {}, input);
    press('Escape', {}, input);
    // Focus inside the input also blocks events dispatched elsewhere.
    press('r');
    for (const fn of engineActions()) expect(fn).not.toHaveBeenCalled();

    input.blur();
    press('r');
    expect(engine.rotateSelectedPart).toHaveBeenCalledTimes(1);
  });

  it('does not call engine actions without a selected part or while the mode is off', () => {
    mount();
    press('r');
    press('Escape');
    enable();
    press('r');
    press('i');
    expect(press('Escape').defaultPrevented).toBe(false);
    for (const fn of engineActions()) expect(fn).not.toHaveBeenCalled();
  });
});
