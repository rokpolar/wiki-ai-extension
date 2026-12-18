import { useEffect, useId, useRef } from 'react';
import { Scale, X } from 'lucide-react';

/** SFFWiki 사이트 (권리자 문의 안내 경로). */
export const LEGAL_CONTACT_URL = 'https://sffwiki.org/';
/** 권리자 수정·삭제 요청 접수 이메일. 운영 정책 확정 시 이 상수만 교체한다. */
export const LEGAL_CONTACT_EMAIL = 'contact@sffwiki.org';

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

interface LegalNoticeModalProps {
  open: boolean;
  onClose: () => void;
}

export function LegalNoticeModal({ open, onClose }: LegalNoticeModalProps) {
  const titleId = useId();
  const cardRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  // Focus management: save trigger, focus close button, restore on close.
  useEffect(() => {
    if (!open) return;
    const returnTo = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    closeRef.current?.focus();
    return () => {
      if (returnTo?.isConnected) returnTo.focus();
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopImmediatePropagation();
        e.stopPropagation();
        onCloseRef.current();
        return;
      }
      if (e.key !== 'Tab' || !cardRef.current) return;
      const focusables = Array.from(cardRef.current.querySelectorAll<HTMLElement>(FOCUSABLE));
      if (focusables.length === 0) { e.preventDefault(); return; }
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const current = document.activeElement;
      const inside = current instanceof Node && cardRef.current.contains(current);
      if (e.shiftKey && (current === first || !inside)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (current === last || !inside)) {
        e.preventDefault();
        first.focus();
      }
    };
    // capture phase so the modal handles Escape before other window listeners
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [open]);

  if (!open) return null;

  return (
    <div className="modal-backdrop" data-testid="legal-notice-backdrop" onClick={onClose}>
      <div
        ref={cardRef}
        className="modal-card legal-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header">
          <div className="modal-title-row">
            <Scale size={15} />
            <h2 id={titleId}>비공식 참고 모델 · 법적 고지</h2>
          </div>
          <button ref={closeRef} type="button" className="icon-close-btn" onClick={onClose} aria-label="닫기">
            <X size={16} />
          </button>
        </div>

        <div className="legal-body">
          <section>
            <h3>비공식 시뮬레이터 · 면책 고지</h3>
            <ul>
              <li>
                표시되는 3D 모델은 공개 사양을 바탕으로 제작된 <strong>단순화 근사 모델(참고용)</strong>이며,
                실제 조립 호환성·열/소음 성능·제조사 공식 스펙을 보장하지 않습니다.
              </li>
              <li>
                SFFWiki Build Studio는 <strong>비공식 커뮤니티 도구</strong>이며, 표시되는 모든 제품명·로고·상표의
                권리는 각 제조사 및 원권리자에게 귀속됩니다.
              </li>
            </ul>
          </section>

          <section>
            <h3>권리자 수정·삭제 요청</h3>
            <p>
              제조사 또는 권리자가 특정 3D 모델·이미지·표기의 수정 또는 삭제를 원하실 경우, 대상 모델명과 요청
              사유를 기재해 아래 창구로 연락해 주세요. 검토 후 신속히 반영하거나 비공개 처리합니다.
            </p>
            <dl className="legal-contact">
              <dt>이메일</dt>
              <dd><a href={`mailto:${LEGAL_CONTACT_EMAIL}`}>{LEGAL_CONTACT_EMAIL}</a></dd>
              <dt>사이트</dt>
              <dd><a href={LEGAL_CONTACT_URL} target="_blank" rel="noopener noreferrer">sffwiki.org</a></dd>
            </dl>
          </section>
        </div>
      </div>
    </div>
  );
}
