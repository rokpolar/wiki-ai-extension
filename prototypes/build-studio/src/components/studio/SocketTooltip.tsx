import type { SocketMarkerInfo } from '../../engine/domain/types';
import type { ViewportSize } from '../../hooks/useSocketPicker';

export interface SocketTooltipProps {
  socket: SocketMarkerInfo;
  viewportSize: ViewportSize;
}

export function SocketTooltip({ socket, viewportSize }: SocketTooltipProps) {
  return (
    <div className="socket-tooltip" role="tooltip"
      style={{
        left: Math.max(8, Math.min(socket.screenPos.x + 14, Math.max(8, viewportSize.width - 210))),
        top: Math.max(8, Math.min(socket.screenPos.y - 12, Math.max(8, viewportSize.height - 64))),
      }}>
      <strong>{socket.label}</strong>
      <span>{socket.mountedPartName ?? '비어 있음 · 클릭하여 장착'}</span>
    </div>
  );
}
