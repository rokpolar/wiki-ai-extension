import { useStudioState } from '../../state/studioStore';

/** Loading / WebGL context-loss / error overlays over the 3D viewport. */
export function ViewportStatus() {
  const { loading, contextLost, error } = useStudioState();
  return (
    <>
      {loading && <div className="viewport-overlay">로딩 중...</div>}
      {contextLost && (
        <div className="viewport-overlay error">
          WebGL 컨텍스트 복구 중...
        </div>
      )}
      {error && <div className="viewport-overlay error">오류: {error}</div>}
    </>
  );
}
