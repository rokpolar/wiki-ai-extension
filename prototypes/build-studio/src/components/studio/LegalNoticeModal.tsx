import { useEffect, useId, useRef } from 'react';
import { Scale, X } from 'lucide-react';
import { useI18n } from '../../i18n';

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
  const { t } = useI18n();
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
            <h2 id={titleId}>{t('legal.title')}</h2>
          </div>
          <button ref={closeRef} type="button" className="icon-close-btn" onClick={onClose} aria-label={t('common.close')}>
            <X size={16} />
          </button>
        </div>

        <div className="legal-body">
          <section>
            <h3>{t('legal.disclaimerHeading')}</h3>
            <ul>
              <li>
                {t('legal.disclaimer1Pre')}<strong>{t('legal.disclaimer1Strong')}</strong>{t('legal.disclaimer1Post')}
              </li>
              <li>
                {t('legal.disclaimer2Pre')}<strong>{t('legal.disclaimer2Strong')}</strong>{t('legal.disclaimer2Post')}
              </li>
            </ul>
          </section>

          <section>
            <h3>{t('legal.takedownHeading')}</h3>
            <p>{t('legal.takedownBody')}</p>
            <dl className="legal-contact">
              <dt>{t('legal.email')}</dt>
              <dd><a href={`mailto:${LEGAL_CONTACT_EMAIL}`}>{LEGAL_CONTACT_EMAIL}</a></dd>
              <dt>{t('legal.site')}</dt>
              <dd><a href={LEGAL_CONTACT_URL} target="_blank" rel="noopener noreferrer">sffwiki.org</a></dd>
            </dl>
          </section>
        </div>
      </div>
    </div>
  );
}
