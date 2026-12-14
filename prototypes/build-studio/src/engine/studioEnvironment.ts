import * as THREE from 'three';
import { kelvinToTintRgb, type StudioPresetDef } from './presets';

/**
 * Generates a realistic softbox diffuser falloff alpha texture so studio softbox
 * reflections on brushed/anodized aluminum & glass roll off organically at the edges.
 */
function createSoftboxDiffuserTexture(): THREE.CanvasTexture {
  const size = 128;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    const grad = ctx.createRadialGradient(
      size / 2,
      size / 2,
      size * 0.08,
      size / 2,
      size / 2,
      size * 0.5
    );
    grad.addColorStop(0.0, '#ffffff');
    grad.addColorStop(0.62, '#e8e8e8');
    grad.addColorStop(0.88, '#666666');
    grad.addColorStop(1.0, '#000000');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, size, size);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.NoColorSpace;
  return tex;
}

/**
 * Builds a procedural HDR studio softbox environment using a reusable PMREMGenerator.
 * Uses softbox diffuser falloff + Kelvin tint so anodized aluminum and glass catch
 * realistic photographic light gradients.
 */
export function buildStudioEnvMap(
  pmrem: THREE.PMREMGenerator,
  preset: StudioPresetDef,
  colorTempK: number
): THREE.WebGLRenderTarget {
  const [tr, tg, tb] = kelvinToTintRgb(colorTempK);
  const tint = new THREE.Color(tr, tg, tb);

  const envScene = new THREE.Scene();
  envScene.background = new THREE.Color(preset.backdropTopHex).multiplyScalar(0.35);

  const domeGeo = new THREE.SphereGeometry(8, 24, 16);
  const domeMat = new THREE.MeshBasicMaterial({
    color: new THREE.Color(preset.hemiSky).multiplyScalar(0.42).multiply(tint),
    side: THREE.BackSide,
  });
  envScene.add(new THREE.Mesh(domeGeo, domeMat));

  const floorBounceGeo = new THREE.PlaneGeometry(12, 12);
  const floorBounceMat = new THREE.MeshBasicMaterial({
    color: new THREE.Color(preset.floorColorHex).multiplyScalar(0.42),
  });
  const floorBounce = new THREE.Mesh(floorBounceGeo, floorBounceMat);
  floorBounce.rotation.x = -Math.PI / 2;
  floorBounce.position.y = -1.2;
  envScene.add(floorBounce);

  const softboxTex = createSoftboxDiffuserTexture();
  const panelGeo = new THREE.PlaneGeometry(1, 1);
  const panelMats: THREE.MeshBasicMaterial[] = [];

  for (const panel of preset.softboxPanels) {
    const col = new THREE.Color(panel.color).multiply(tint).multiplyScalar(panel.intensity);
    const mat = new THREE.MeshBasicMaterial({
      color: col,
      map: softboxTex,
      transparent: true,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      side: THREE.DoubleSide,
    });
    panelMats.push(mat);
    const mesh = new THREE.Mesh(panelGeo, mat);
    mesh.position.set(...panel.position);
    mesh.rotation.set(...panel.rotation);
    mesh.scale.set(...panel.scale);
    envScene.add(mesh);
  }

  const renderTarget = pmrem.fromScene(envScene, 0.03);

  domeGeo.dispose();
  domeMat.dispose();
  floorBounceGeo.dispose();
  floorBounceMat.dispose();
  panelGeo.dispose();
  softboxTex.dispose();
  for (const m of panelMats) m.dispose();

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
export function createContactShadowTexture(): THREE.CanvasTexture {
  const size = 256;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    const grad = ctx.createRadialGradient(
      size / 2,
      size / 2,
      size * 0.08,
      size / 2,
      size / 2,
      size * 0.5
    );
    grad.addColorStop(0, 'rgba(0, 0, 0, 0.44)');
    grad.addColorStop(0.52, 'rgba(0, 0, 0, 0.22)');
    grad.addColorStop(0.82, 'rgba(0, 0, 0, 0.05)');
    grad.addColorStop(1, 'rgba(0, 0, 0, 0.0)');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, size, size);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}
