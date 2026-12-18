// @vitest-environment jsdom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  LEGAL_CONTACT_EMAIL,
  LEGAL_CONTACT_URL,
  LegalNoticeModal,
} from '../../src/components/studio/LegalNoticeModal';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

describe('LegalNoticeModal', () => {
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
  });

  const render = (open: boolean, onClose = vi.fn()) => {
    act(() => root.render(<LegalNoticeModal open={open} onClose={onClose} />));
    return onClose;
  };

  it('renders nothing when closed', () => {
    render(false);
    expect(host.innerHTML).toBe('');
  });

  it('renders accessible dialog with disclaimer and takedown contact', () => {
    render(true);
    const dialog = host.querySelector('[role="dialog"]')!;
    expect(dialog.getAttribute('aria-modal')).toBe('true');
    const titleId = dialog.getAttribute('aria-labelledby')!;
    expect(document.getElementById(titleId)?.textContent).toContain('법적 고지');

    const text = dialog.textContent ?? '';
    expect(text).toContain('비공식');
    expect(text).toContain('근사');
    expect(text).toContain('상표');
    expect(text).toContain('권리자 수정·삭제 요청');
    expect(text).toContain('대상 모델명');

    expect(host.querySelector(`a[href="mailto:${LEGAL_CONTACT_EMAIL}"]`)).not.toBeNull();
    expect(host.querySelector(`a[href="${LEGAL_CONTACT_URL}"]`)).not.toBeNull();
    expect(LEGAL_CONTACT_URL).toBe('https://sffwiki.org/');
  });

  it('closes on close button click', () => {
    const onClose = render(true);
    act(() => host.querySelector<HTMLButtonElement>('button[aria-label="닫기"]')!.click());
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('closes on backdrop click but not on card click', () => {
    const onClose = render(true);
    act(() => host.querySelector<HTMLElement>('[role="dialog"]')!.click());
    expect(onClose).not.toHaveBeenCalled();
    act(() => host.querySelector<HTMLElement>('.modal-backdrop')!.click());
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('closes on Escape key', () => {
    const onClose = render(true);
    act(() => { window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' })); });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
