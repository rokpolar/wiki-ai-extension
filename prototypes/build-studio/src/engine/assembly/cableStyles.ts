import * as THREE from 'three';
import type { CableStyleId } from '../domain/types';

export interface CableStyleDef {
  id: CableStyleId;
  label: string;
  primaryHex: string;
  accentHex: string;
  combHex: string;
  /** Strand radius relative to a sleeved lead of the same pitch. */
  strandScale?: number;
  finish: 'sleeved' | 'silicon' | 'silver';
}

export const CABLE_STYLES: Record<CableStyleId, CableStyleDef> = {
  'carbon-black': {
    id: 'carbon-black',
    label: '블랙',
    primaryHex: '#1b1f26',
    accentHex: '#252a34',
    combHex: '#111419',
    finish: 'sleeved',
  },
  'titanium-grey': {
    id: 'titanium-grey',
    label: '그레이',
    primaryHex: '#4b525e',
    accentHex: '#697282',
    combHex: '#1b1f27',
    finish: 'sleeved',
  },
  'black-vermilion': {
    id: 'black-vermilion',
    label: '레드 포인트',
    primaryHex: '#1b1f26',
    accentHex: '#c8341b',
    combHex: '#111419',
    finish: 'sleeved',
  },
  'unsleeved-silicon': {
    id: 'unsleeved-silicon',
    label: '무슬리빙',
    primaryHex: '#15171b',
    accentHex: '#1d2026',
    combHex: '#0f1114',
    strandScale: 0.74,
    finish: 'silicon',
  },
  'silver-plated': {
    id: 'silver-plated',
    label: '은도금',
    primaryHex: '#c3c9d1',
    accentHex: '#dfe3e8',
    combHex: '#23272e',
    strandScale: 0.86,
    finish: 'silver',
  },
  'pure-white': {
    id: 'pure-white',
    label: '화이트',
    primaryHex: '#eceef0',
    accentHex: '#dadde1',
    combHex: '#e4e6e9',
    finish: 'sleeved',
  },
};

/**
 * Generates a subtle braided paracord/sleeving weave texture (CanvasTexture)
 * for realistic custom SFF power cables.
 */
function createBraidedSleeveTexture(): THREE.CanvasTexture {
  const w = 64;
  const h = 64;
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    ctx.fillStyle = '#c8cdd6';
    ctx.fillRect(0, 0, w, h);
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const d1 = Math.sin(((x + y) / w) * Math.PI * 16) * 0.5 + 0.5;
        const d2 = Math.sin(((x - y) / w) * Math.PI * 16) * 0.5 + 0.5;
        const weave = 0.68 + 0.32 * Math.max(d1, d2);
        const v = Math.round(weave * 255);
        ctx.fillStyle = `rgb(${v},${v},${v})`;
        ctx.fillRect(x, y, 1, 1);
      }
    }
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.wrapS = THREE.RepeatWrapping;
  tex.wrapT = THREE.RepeatWrapping;
  tex.repeat.set(36, 2);
  tex.colorSpace = THREE.NoColorSpace;
  return tex;
}

/**
 * Every material the in-case cables use. One set is shared by all bundles so that static meshes merge into
 * one draw call per material.
 */
export interface CableMaterials {
  sleeve: THREE.Material;
  accent: THREE.Material;
  /** Connector housings and combs */
  plastic: THREE.Material;
  /** Sense pins, crimp contacts, connector shells */
  metal: THREE.Material;
  /** Fan, pump and front I/O leads */
  lead: THREE.Material;
  ribbonDark: THREE.Material;
  ribbonLight: THREE.Material;
}

export function createCableMaterials(styleId: CableStyleId): CableMaterials {
  const style = CABLE_STYLES[styleId];
  const weave = style.finish !== 'sleeved' || typeof document === 'undefined' ? null : createBraidedSleeveTexture();
  const strand = (color: string): THREE.Material => {
    if (style.finish === 'silver') {
      // Silver-plated copper under a clear jacket: the clearcoat stands in for the jacket without a blended pass.
      return new THREE.MeshPhysicalMaterial({
        color, metalness: .62, roughness: .34, clearcoat: .85, clearcoatRoughness: .16,
      });
    }
    if (style.finish === 'silicon') return new THREE.MeshStandardMaterial({ color, roughness: .66, metalness: 0 });
    return new THREE.MeshStandardMaterial({ color, roughness: .86, bumpMap: weave, bumpScale: .00015 });
  };
  const sleeve = strand(style.primaryHex);
  return {
    sleeve,
    // Only the two-tone style needs a second strand material (and its extra draw call).
    accent: styleId === 'black-vermilion' ? strand(style.accentHex) : sleeve,
    plastic: new THREE.MeshStandardMaterial({ color: style.combHex, roughness: .46 }),
    metal: new THREE.MeshStandardMaterial({ color: '#99774a', metalness: .65, roughness: .45 }),
    lead: new THREE.MeshStandardMaterial({ color: '#14161a', roughness: .82 }),
    ribbonDark: new THREE.MeshStandardMaterial({ color: '#171a20', roughness: .58, metalness: .05 }),
    ribbonLight: new THREE.MeshStandardMaterial({ color: '#cdd2d9', roughness: .52, metalness: .05 }),
  };
}

/** Frees the materials (and textures) that ended up on no mesh; the rest go with the cable root. */
export function disposeUnusedCableMaterials(materials: CableMaterials, root: THREE.Object3D): void {
  const used = new Set<THREE.Material>();
  root.traverse(node => { if (node instanceof THREE.Mesh) used.add(node.material as THREE.Material); });
  for (const material of new Set(Object.values(materials) as THREE.Material[])) {
    if (used.has(material)) continue;
    const { bumpMap } = material as THREE.MeshStandardMaterial;
    if (bumpMap && ![...used].some(m => (m as THREE.MeshStandardMaterial).bumpMap === bumpMap)) bumpMap.dispose();
    material.dispose();
  }
}
