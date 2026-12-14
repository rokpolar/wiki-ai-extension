/**
 * Photographic optical finishing pass applied to high-resolution studio snapshots:
 * 1. Cross-browser pyramid-blur highlight bloom / halation (works on Safari, Chrome, Firefox, iOS)
 * 2. Gentle studio lens vignette (when background is opaque)
 * 3. Subtle photographic micro-grain to eliminate 8-bit cyclorama gradient banding
 */

export interface OpticalFinishOptions {
  enableBloom: boolean;
  transparentBg: boolean;
  isDarkPreset: boolean;
}

/**
 * Cross-browser smooth Gaussian-like blur using a downsample/upsample pyramid.
 * Avoids Safari's lack of CanvasRenderingContext2D.filter support (Opus audit H3).
 */
function pyramidBlurCanvas(src: HTMLCanvasElement): HTMLCanvasElement {
  const levels: HTMLCanvasElement[] = [];
  let prev = src;

  try {
    // Downsample 3 levels (1/2 -> 1/4 -> 1/8 of bright-pass buffer)
    for (let i = 0; i < 3; i++) {
      const nextW = Math.max(16, Math.round(prev.width / 2));
      const nextH = Math.max(16, Math.round(prev.height / 2));
      const c = document.createElement('canvas');
      c.width = nextW;
      c.height = nextH;
      const ctx = c.getContext('2d');
      if (ctx) {
        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = 'high';
        ctx.drawImage(prev, 0, 0, nextW, nextH);
      }
      levels.push(c);
      prev = c;
    }

    // Upsample back through intermediate levels for silky multi-radius soft glow
    for (let i = levels.length - 2; i >= 0; i--) {
      const target = levels[i];
      const ctx = target.getContext('2d');
      if (ctx) {
        ctx.save();
        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = 'high';
        ctx.globalCompositeOperation = 'lighter';
        ctx.globalAlpha = 0.65;
        ctx.drawImage(levels[i + 1], 0, 0, target.width, target.height);
        ctx.restore();
      }
    }

    const result = document.createElement('canvas');
    result.width = src.width;
    result.height = src.height;
    const rCtx = result.getContext('2d');
    if (rCtx && levels[0]) {
      rCtx.imageSmoothingEnabled = true;
      rCtx.imageSmoothingQuality = 'high';
      rCtx.drawImage(levels[0], 0, 0, src.width, src.height);
    }
    return result;
  } finally {
    for (const c of levels) {
      c.width = 0;
      c.height = 0;
    }
  }
}

// Check before vignette/grain or card decorations can hide an empty WebGL readback.
export function assertSnapshotVisible(canvas: HTMLCanvasElement): void {
  const ctx = canvas.getContext('2d');
  if (ctx && canvas.width > 0) {
    // Bound scratch memory even for 4K. Normally only the first strip is needed.
    for (let y = 0; y < canvas.height; y += 64) {
      const pixels = ctx.getImageData(0, y, canvas.width, Math.min(64, canvas.height - y)).data;
      for (let i = 0; i < pixels.length; i += 4) {
        if (pixels[i + 3] && (pixels[i] || pixels[i + 1] || pixels[i + 2])) return;
      }
    }
  }
  throw new Error('촬영 결과가 검거나 비어 있어 저장을 중단했습니다. 다시 촬영해 주세요.');
}

export function applyPhotographicFinish(
  canvas: HTMLCanvasElement,
  options: OpticalFinishOptions
): void {
  const width = canvas.width;
  const height = canvas.height;
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  assertSnapshotVisible(canvas);
  if (!ctx) throw new Error('Could not acquire snapshot context');

  // 1. Cross-browser optical highlight bloom (skip on transparent cutouts to avoid glow fringes)
  if (options.enableBloom && !options.transparentBg) {
    const bloomW = Math.max(64, Math.round(width / 4));
    const bloomH = Math.max(64, Math.round(height / 4));

    const brightCanvas = document.createElement('canvas');
    brightCanvas.width = bloomW;
    brightCanvas.height = bloomH;
    let blurredCanvas: HTMLCanvasElement | null = null;

    try {
      const bCtx = brightCanvas.getContext('2d', { willReadFrequently: true });
      if (bCtx) {
        bCtx.imageSmoothingEnabled = true;
        bCtx.imageSmoothingQuality = 'high';
        bCtx.drawImage(canvas, 0, 0, bloomW, bloomH);
        const img = bCtx.getImageData(0, 0, bloomW, bloomH);
        const d = img.data;
        // High threshold on white-studio avoids hazing the #ebeef3 backdrop (Opus audit M5)
        const threshold = options.isDarkPreset ? 180 : 244;
        const range = Math.max(1, 255 - threshold);

        for (let i = 0; i < d.length; i += 4) {
          const lum = 0.2126 * d[i] + 0.7152 * d[i + 1] + 0.0722 * d[i + 2];
          if (lum <= threshold || d[i + 3] < 32) {
            d[i] = 0;
            d[i + 1] = 0;
            d[i + 2] = 0;
            d[i + 3] = 0;
          } else {
            const k = Math.pow((lum - threshold) / range, 1.6);
            d[i] = Math.round(d[i] * k);
            d[i + 1] = Math.round(d[i + 1] * k);
            d[i + 2] = Math.round(d[i + 2] * k);
            d[i + 3] = Math.round(d[i + 3] * k);
          }
        }
        bCtx.putImageData(img, 0, 0);

        blurredCanvas = pyramidBlurCanvas(brightCanvas);

        ctx.save();
        ctx.imageSmoothingEnabled = true;
        ctx.imageSmoothingQuality = 'high';
        ctx.globalCompositeOperation = 'screen';
        ctx.globalAlpha = options.isDarkPreset ? 0.38 : 0.2;
        ctx.drawImage(blurredCanvas, 0, 0, width, height);
        ctx.restore();
      }
    } finally {
      brightCanvas.width = 0;
      brightCanvas.height = 0;
      if (blurredCanvas) {
        blurredCanvas.width = 0;
        blurredCanvas.height = 0;
      }
    }
  }

  // 2. Subtle natural lens vignette (opaque studio backgrounds only)
  if (!options.transparentBg) {
    const cx = width / 2;
    const cy = height / 2;
    const outerR = Math.hypot(cx, cy);
    const vig = ctx.createRadialGradient(cx, cy, outerR * 0.54, cx, cy, outerR);
    vig.addColorStop(0.0, 'rgba(0, 0, 0, 0.0)');
    vig.addColorStop(0.78, 'rgba(0, 0, 0, 0.035)');
    vig.addColorStop(1.0, options.isDarkPreset ? 'rgba(0, 0, 0, 0.32)' : 'rgba(18, 24, 36, 0.14)');

    ctx.save();
    ctx.fillStyle = vig;
    ctx.fillRect(0, 0, width, height);
    ctx.restore();
  }

  // 3. Subtle photographic sensor micro-grain (removes 8-bit banding on studio sweeps)
  const fullImg = ctx.getImageData(0, 0, width, height);
  const px = fullImg.data;
  const grainAmp = options.isDarkPreset ? 3.0 : 2.0;
  let seed = 0x51a7b3c9;
  for (let i = 0; i < px.length; i += 4) {
    if (px[i + 3] < 250) continue;
    seed = (seed * 1664525 + 1013904223) >>> 0;
    const n = ((seed >>> 24) / 255 - 0.5) * grainAmp;
    px[i] = Math.max(0, Math.min(255, px[i] + n));
    px[i + 1] = Math.max(0, Math.min(255, px[i + 1] + n));
    px[i + 2] = Math.max(0, Math.min(255, px[i + 2] + n));
  }
  ctx.putImageData(fullImg, 0, 0);
}
