import { useRef } from 'react';
import { X } from 'lucide-react';

export interface SheetHandleProps {
  label: string;
  close: () => void;
}

/** Mobile bottom-sheet header: tap or swipe down (>48px) to close. */
export function SheetHandle({ label, close }: SheetHandleProps) {
  const startY = useRef<number | null>(null);
  return (
    <button type="button" className="mobile-drawer-header icon-close-btn"
      aria-label={label + ' 접기'}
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
      <span>{label} 접기</span>
      <X size={18} />
    </button>
  );
}
