import type { SocketMarkerInfo } from '../../engine/domain/types';
import type { ViewportSize } from '../../hooks/useSocketPicker';
import { translateSocketLabel, useI18n } from '../../i18n';

export interface SocketTooltipProps {
  socket: SocketMarkerInfo;
  viewportSize: ViewportSize;
}

export function SocketTooltip({ socket, viewportSize }: SocketTooltipProps) {
  const { locale, t } = useI18n();
  return (
    <div className="socket-tooltip" role="tooltip"
      style={{
        left: Math.max(8, Math.min(socket.screenPos.x + 14, Math.max(8, viewportSize.width - 210))),
        top: Math.max(8, Math.min(socket.screenPos.y - 12, Math.max(8, viewportSize.height - 64))),
      }}>
      <strong>{translateSocketLabel(socket.label, locale)}</strong>
      <span>{socket.mountedPartName ?? t('socket.emptyTooltip')}</span>
    </div>
  );
}
