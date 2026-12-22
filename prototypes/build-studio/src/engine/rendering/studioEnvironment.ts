import * as THREE from 'three';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { kelvinToTintRgb } from '../domain/presets';

export interface StudioEnvMapSource {
  id: string;
  hemiSky: string;
  softboxPanels: Array<{ color: string }>;
}

/**
 * Builds a physically-based HDR studio environment based on Three.js RoomEnvironment
 * (Google <model-viewer> EnvironmentScene: architectural room walls + studio blockers +
 * true HDR 17-100x area lights) with preset Kelvin tint and sigma=0 PMREM so clear
 * tempered glass stays crystal-clear while catching sharp, realistic light reflections.
 */
export function buildStudioEnvMap(
  pmrem: THREE.PMREMGenerator,
  preset: StudioEnvMapSource,
  colorTempK: number
): THREE.WebGLRenderTarget {
  const [tr, tg, tb] = kelvinToTintRgb(colorTempK);
  const tint = new THREE.Color(tr, tg, tb);
  const isDark = preset.id === 'dark-gaming' || preset.id === 'embed-dark';

  const envScene = new RoomEnvironment();
  const accentColors = preset.softboxPanels.map((p) => new THREE.Color(p.color).multiply(tint));
  let areaLightIdx = 0;

  envScene.traverse((obj) => {
    if (obj instanceof THREE.PointLight) {
      obj.color.copy(tint);
      if (isDark) obj.intensity *= 0.25;
      return;
    }
    if (!(obj instanceof THREE.Mesh)) return;
    const mat = obj.material;
    if (mat instanceof THREE.MeshBasicMaterial) {
      // RoomEnvironment HDR area lights have scalar color 17..100; preserve HDR range while tinting
      const scalar = mat.color.r;
      const accent = accentColors.length > 0 ? accentColors[areaLightIdx % accentColors.length] : tint;
      areaLightIdx++;
      const scale = isDark ? 0.65 : 0.9;
      mat.color.copy(accent).multiplyScalar(scalar * scale);
    } else if (mat instanceof THREE.MeshStandardMaterial) {
      // Negative-fill studio walls keep flat glass crystal-clear while HDR area lights produce crisp highlights
      mat.color.copy(isDark ? new THREE.Color(preset.hemiSky).multiplyScalar(0.35) : new THREE.Color('#6a727e')).multiply(tint);
    }
  });

  // Reflection cards are baked once into PMREM, never drawn in the live scene.
  function card(x: number, y: number, z: number, w: number, h: number, color: string, power: number) {
    const panel = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({
      color: new THREE.Color(color).multiply(tint).multiplyScalar(power * (isDark ? .55 : 1)),
    }));
    panel.position.set(x, y, z);
    panel.lookAt(0, 0, 0);
    envScene.add(panel);
  }
  card(-3, 2.6, 2, 2.6, 1.8, '#fff1dc', 5.4);
  card(3, .6, -1.6, .36, 3.8, '#c7deff', 8);
  card(0, 4, .2, 3.8, 2.2, '#f7faff', 2.8);
  card(2.6, 0, 1.6, 1.25, 3.5, '#101218', 1);

  // sigma = 0 preserves sharp MIP 0 studio reflections on smooth glass while rough
  // anodized aluminum automatically samples prefiltered higher PMREM mip levels.
  const renderTarget = pmrem.fromScene(envScene, 0);
  envScene.dispose();

  return renderTarget;
}

/**
 * Generates a realistic photographic studio cyclorama backdrop texture with
 * vertical sweep + subtle radial studio spotlight pools + fine anti-banding dither.
 */
export function createBackdropGradientTexture(
  topHex: string,
  midHex: string,
  bottomHex: string,
  spotHex: string
): THREE.CanvasTexture {
  const w = 512;
  const h = 512;
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    // Base vertical studio cyclorama sweep
    const grad = ctx.createLinearGradient(0, 0, 0, h);
    grad.addColorStop(0.0, topHex);
    grad.addColorStop(0.42, midHex);
    grad.addColorStop(0.58, bottomHex);
    grad.addColorStop(1.0, bottomHex);
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, w, h);

    // Subtle studio background spotlight pools around the horizon band
    const drawPool = (cx: number, cy: number, radius: number, alpha: number) => {
      const rGrad = ctx.createRadialGradient(cx, cy, 0, cx, cy, radius);
      rGrad.addColorStop(0, spotHex);
      rGrad.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.save();
      ctx.globalAlpha = alpha;
      ctx.globalCompositeOperation = 'screen';
      ctx.fillStyle = rGrad;
      ctx.fillRect(0, 0, w, h);
      ctx.restore();
    };

    drawPool(w * 0.25, h * 0.48, w * 0.34, 0.22);
    drawPool(w * 0.72, h * 0.5, w * 0.3, 0.16);

    // Micro-dither eliminates 8-bit sky/cyclorama banding
    const img = ctx.getImageData(0, 0, w, h);
    const data = img.data;
    let seed = 918273;
    for (let i = 0; i < data.length; i += 4) {
      seed = (seed * 1664525 + 1013904223) >>> 0;
      const d = ((seed >>> 24) / 255 - 0.5) * 3.0;
      data[i] = Math.max(0, Math.min(255, data[i] + d));
      data[i + 1] = Math.max(0, Math.min(255, data[i + 1] + d));
      data[i + 2] = Math.max(0, Math.min(255, data[i + 2] + d));
    }
    ctx.putImageData(img, 0, 0);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.ClampToEdgeWrapping;
  return tex;
}

/**
 * Creates a soft radial shadow blob texture that anchors the case to the floor
 * even when real-time shadows are toggled off.
 */
export function createContactShadowTexture(core = false): THREE.CanvasTexture {
  const size = 256;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    const pixels = ctx.createImageData(size, size);
    const exponent = core ? 8 : 4;
    for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
      const u = (2 * x + 1) / size - 1, v = (2 * y + 1) / size - 1;
      const radius = (u ** exponent + v ** exponent) ** (1 / exponent);
      const fade = THREE.MathUtils.smoothstep(radius, core ? .68 : .18, 1);
      pixels.data[(y * size + x) * 4 + 3] = (core ? 208 : 127) * (1 - fade);
    }
    ctx.putImageData(pixels, 0, 0);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}
