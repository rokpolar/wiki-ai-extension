import { useRef } from 'react';
import { X } from 'lucide-react';
import { useI18n } from '../../i18n';

export interface SheetHandleProps {
  label: string;
  close: () => void;
}

/** Mobile bottom-sheet header: tap or swipe down (>48px) to close. */
export function SheetHandle({ label, close }: SheetHandleProps) {
  const startY = useRef<number | null>(null);
  const { t } = useI18n();
  const collapseLabel = t('mobile.collapseLabel', { label });
  return (
    <button type="button" className="mobile-drawer-header icon-close-btn"
      aria-label={collapseLabel}
      onPointerDown={event => {
        startY.current = event.clientY;
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerCancel={() => { startY.current = null; }}
      onPointerUp={event => {
        if (startY.current !== null && event.clientY - startY.current > 48) close();
        startY.current = null;
      }}
      onClick={close}>
      <span>{collapseLabel}</span>
      <X size={18} />
    </button>
  );
}
