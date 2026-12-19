// Blend the overlapping strips in premultiplied alpha. Assemble columns into
// a row first so crossing seams get the same weights in both directions.
export function joinView(
  dest: CanvasRenderingContext2D, src: HTMLCanvasElement,
  x: number, y: number, overlap: number, vertical: boolean
): void {
  const w = Math.min(src.width, dest.canvas.width - x);
  const h = Math.min(src.height, dest.canvas.height - y);
  if (!overlap) {
    dest.drawImage(src, x, y);
    return;
  }
  const sw = vertical ? w : overlap;
  const sh = vertical ? overlap : h;
  const prev = dest.getImageData(x, y, sw, sh);
  dest.clearRect(x, y, w, h);
  dest.drawImage(src, x, y);
  const next = dest.getImageData(x, y, sw, sh);
  const a = prev.data;
  const b = next.data;
  for (let i = 0; i < b.length; i += 4) {
    const d = vertical ? Math.floor(i / 4 / sw) : (i / 4) % sw;
    const t = (d + 0.5) / overlap;
    const wa = (1 - t) * a[i + 3];
    const wb = t * b[i + 3];
    if (wa + wb > 0) {
      for (let c = i; c < i + 3; c++) b[c] = (wa * a[c] + wb * b[c]) / (wa + wb);
    }
    b[i + 3] = wa + wb;
  }
  dest.putImageData(next, x, y);
}
