import * as THREE from 'three';
import { stripSandboxLightsAndCameras } from './disposeThree';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import type { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import type { HardwareCatalogItem, PartCategory } from './types';

export type SandboxAssetCategory = 'case' | PartCategory | 'aio';

export type CheckSeverity = 'pass' | 'warn' | 'fail' | 'info';

export interface GlbValidationCheck {
  id: string;
  label: string;
  severity: CheckSeverity;
  detail: string;
}

export interface TargetDimensionsMm {
  widthMm?: number;
  heightMm?: number;
  depthMm?: number;
}

export interface GlbValidationMetrics {
  fileName: string;
  fileBytes: number;
  triangles: number;
  meshes: number;
  materialCount: number;
  textureCount: number;
  maxTexturePx: number;
  dimensionsMm: [number, number, number]; // [X (W), Y (H), Z (D)]
  bboxMinMm: [number, number, number];
  bboxMaxMm: [number, number, number];
  detectedNodes: string[];
  materialNames: string[];
  hasNegativeScale: boolean;
}

export interface GlbValidationReport {
  category: SandboxAssetCategory;
  verdict: 'pass' | 'warn' | 'fail';
  metrics: GlbValidationMetrics;
  checks: GlbValidationCheck[];
  /** Parsed Three.js scene root for temporary mounting preview. Call dispose() when done. */
  sceneRoot: THREE.Group;
  dispose: (protectedTextures?: ReadonlySet<THREE.Texture>) => void;
}

export const MAX_SANDBOX_GLB_BYTES = 50 * 1024 * 1024; // 50 MB hard browser safety limit
const MAX_INLINE_IMAGE_BYTES = 16 * 1024 * 1024;
const INLINE_IMAGE_MIME_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp', 'image/ktx2', 'image/avif']);
const INLINE_BUFFER_MIME_TYPES = new Set(['application/octet-stream', 'application/gltf-buffer']);
const MAX_ACCESSOR_ELEMENTS = 5_000_000;

const GLB_MAGIC_LE = 0x46546c67; // 'glTF'
const GLB_JSON_CHUNK_TYPE = 0x4e4f534a; // 'JSON'

const STANDARD_MAT_PREFIXES = [
  'SFF_Case_Primary',
  'SFF_Case_Secondary',
  'SFF_Case_Fixed_',
  'SFF_Alu_Anodized_',
  'SFF_Steel_Powder_',
  'SFF_Heatsink_Fin_',
  'SFF_Copper_Pipe',
  'SFF_PCB_Matte',
  'SFF_Plastic_Matte_',
  'SFF_Glass_Smoke',
  'SFF_Perf_Mesh',
  'SFF_LED_Fixed_',
  'SFF_LED_ARGB',
  'SFF_LED_RGB_',
] as const;

interface CategoryBudget {
  label: string;
  targetPartCategory?: PartCategory;
  recTris: number;
  maxTris: number;
  targetBytes: number;
  warnBytes: number;
  maxTexPx: number;
  requiredNodes: string[];
  optionalNodes: string[];
}

export const SANDBOX_CATEGORY_BUDGETS: Record<SandboxAssetCategory, CategoryBudget> = {
  case: {
    label: 'SFF 케이스',
    recTris: 120_000,
    maxTris: 180_000,
    targetBytes: 1.5 * 1024 * 1024,
    warnBytes: 6 * 1024 * 1024,
    maxTexPx: 1024,
    requiredNodes: [
      'socket_mobo_itx',
      'socket_psu_sfx',
      'socket_gpu_pcie',
      'socket_fan_top_1',
      'socket_fan_rear_1',
    ],
    optionalNodes: ['socket_fan_rear_2', 'socket_fan_front_1'],
  },
  mobo: {
    label: '메인보드 (Mini-ITX)',
    targetPartCategory: 'mobo',
    recTris: 90_000,
    maxTris: 150_000,
    targetBytes: 1.5 * 1024 * 1024,
    warnBytes: 5 * 1024 * 1024,
    maxTexPx: 1024,
    requiredNodes: ['mate_am5', 'mate_ddr5', 'mate_pcie'],
    optionalNodes: ['port_atx24'],
  },
  gpu: {
    label: '그래픽카드 (GPU)',
    targetPartCategory: 'gpu',
    recTris: 90_000,
    maxTris: 150_000,
    targetBytes: 1.5 * 1024 * 1024,
    warnBytes: 5 * 1024 * 1024,
    maxTexPx: 1024,
    requiredNodes: [],
    optionalNodes: ['port_12v2x6', 'port_pcie8'],
  },
  cooler: {
    label: 'CPU 공랭 쿨러',
    targetPartCategory: 'cooler',
    recTris: 50_000,
    maxTris: 90_000,
    targetBytes: 1.0 * 1024 * 1024,
    warnBytes: 4 * 1024 * 1024,
    maxTexPx: 512,
    requiredNodes: [],
    optionalNodes: [],
  },
  aio: {
    label: '일체형 수냉 (AIO 워터블록)',
    targetPartCategory: 'cooler',
    recTris: 50_000,
    maxTris: 90_000,
    targetBytes: 1.0 * 1024 * 1024,
    warnBytes: 4 * 1024 * 1024,
    maxTexPx: 512,
    requiredNodes: ['port_tube_1', 'port_tube_2'],
    optionalNodes: ['port_rad_1', 'port_rad_2'],
  },
  psu: {
    label: '파워 (SFX / SFX-L)',
    targetPartCategory: 'psu',
    recTris: 50_000,
    maxTris: 90_000,
    targetBytes: 1.0 * 1024 * 1024,
    warnBytes: 4 * 1024 * 1024,
    maxTexPx: 512,
    requiredNodes: [],
    optionalNodes: ['port_atx24', 'port_gpu_pwr'],
  },
  ram: {
    label: '메모리 (DDR5 RAM)',
    targetPartCategory: 'ram',
    recTris: 25_000,
    maxTris: 50_000,
    targetBytes: 600 * 1024,
    warnBytes: 2 * 1024 * 1024,
    maxTexPx: 512,
    requiredNodes: [],
    optionalNodes: [],
  },
  fan_top: {
    label: '시스템 팬 (120/140mm)',
    targetPartCategory: 'fan_top',
    recTris: 25_000,
    maxTris: 50_000,
    targetBytes: 600 * 1024,
    warnBytes: 2 * 1024 * 1024,
    maxTexPx: 512,
    requiredNodes: [],
    optionalNodes: [],
  },
  fan_rear: {
    label: '시스템 팬 (92mm 후면)',
    targetPartCategory: 'fan_rear',
    recTris: 25_000,
    maxTris: 50_000,
    targetBytes: 600 * 1024,
    warnBytes: 2 * 1024 * 1024,
    maxTexPx: 512,
    requiredNodes: [],
    optionalNodes: [],
  },
};

export function disposeThreeTree(
  root: THREE.Object3D,
  protectedTextures?: ReadonlySet<THREE.Texture>
): void {
  const geometries = new Set<THREE.BufferGeometry>();
  const materials = new Set<THREE.Material>();
  const textures = new Set<THREE.Texture>();

  root.traverse((obj) => {
    const inst = obj as THREE.InstancedMesh;
    if (inst.isInstancedMesh && typeof inst.dispose === 'function') {
      inst.dispose();
    }
    const skinned = obj as THREE.SkinnedMesh;
    if (skinned.isSkinnedMesh && skinned.skeleton) {
      skinned.skeleton.dispose();
    }
    const mesh = obj as THREE.Mesh;
    if (mesh.geometry) geometries.add(mesh.geometry);
    const matList = Array.isArray(mesh.material)
      ? mesh.material
      : mesh.material
        ? [mesh.material]
        : [];
    for (const mat of matList) {
      materials.add(mat);
      const rec = mat as unknown as Record<string, unknown>;
      for (const val of Object.values(rec)) {
        if (val && typeof val === 'object' && (val as THREE.Texture).isTexture) {
          textures.add(val as THREE.Texture);
        }
      }
    }
  });

  const protectedImages = new Set(protectedTextures && Array.from(protectedTextures, (tex) => tex.image));
  for (const g of geometries) g.dispose();
  for (const t of textures) {
    if (protectedTextures?.has(t)) continue;
    const img = t.image as { close?: () => void } | undefined;
    if (img && !protectedImages.has(img) && typeof img.close === 'function') {
      try {
        img.close();
      } catch {
        // ignore already-closed ImageBitmap
      }
    }
    t.dispose();
  }
  for (const m of materials) m.dispose();
}

export function extractTargetDimsFromPart(part: HardwareCatalogItem | null): TargetDimensionsMm {
  if (!part) return {};
  const s = part.specs;
  if (part.category === 'gpu') {
    return { widthMm: s.widthMm, heightMm: s.heightMm, depthMm: s.lengthMm };
  }
  if (part.category === 'fan_top' || part.category === 'fan_rear') {
    const sz = s.fanSizeMm ?? s.widthMm;
    return { widthMm: sz, heightMm: s.fanThicknessMm ?? s.heightMm, depthMm: sz };
  }
  return { widthMm: s.widthMm, heightMm: s.heightMm, depthMm: s.lengthMm };
}

function fmtBytes(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
  return `${Math.round(bytes / 1024)} KB`;
}

function sanitizeMdToken(raw: string): string {
  return raw.replace(/[`\r\n|<>\[\]]/g, '_').slice(0, 80);
}

function isStandardMaterialName(name: string): boolean {
  return STANDARD_MAT_PREFIXES.some((prefix) => name.startsWith(prefix));
}

function getTextureSizePx(tex: THREE.Texture): number {
  const img = tex.image as { width?: number; height?: number } | undefined;
  if (!img) return 0;
  return Math.max(Number(img.width) || 0, Number(img.height) || 0);
}

function checkInlineDataUri(uri: string, kind: 'buffers' | 'images'): void {
  const comma = uri.indexOf(',');
  const header = comma < 0 ? '' : uri.slice(5, comma).toLowerCase();
  const isImage = kind === 'images';
  const allowedMimeTypes = isImage ? INLINE_IMAGE_MIME_TYPES : INLINE_BUFFER_MIME_TYPES;
  if (!header.endsWith(';base64') || !allowedMimeTypes.has(header.slice(0, -7))) {
    throw new Error('GLB 내장 data URI의 MIME 유형 또는 인코딩이 지원되지 않습니다.');
  }

  const maxBytes = isImage ? MAX_INLINE_IMAGE_BYTES : MAX_SANDBOX_GLB_BYTES;
  const encodedLength = uri.length - comma - 1;
  const padding = uri.endsWith('==') ? 2 : uri.endsWith('=') ? 1 : 0;
  if (encodedLength > 4 * Math.ceil(maxBytes / 3) ||
      (encodedLength / 4) * 3 - padding > maxBytes) {
    throw new Error(`GLB 내장 data URI가 ${fmtBytes(maxBytes)} 용량 상한을 초과합니다.`);
  }
  if (!encodedLength || encodedLength % 4 !== 0 ||
      /[^A-Za-z0-9+/]/.test(uri.slice(comma + 1, uri.length - padding))) {
    throw new Error('GLB 내장 data URI의 Base64 데이터가 올바르지 않습니다.');
  }
}

/**
 * Pre-validates GLB binary chunk 0 JSON before passing to Three.js GLTFLoader:
 * - Blocks external network URIs (images/buffers) so 100% local privacy is guaranteed.
 * - Guards against extreme decompression bombs via accessor element counts.
 */
function precheckGlbJsonChunk(buffer: ArrayBuffer): void {
  if (buffer.byteLength < 20) {
    throw new Error('GLB 청크 헤더가 손상되었습니다.');
  }
  const view = new DataView(buffer);
  const chunkLen = view.getUint32(12, true);
  const chunkType = view.getUint32(16, true);
  if (chunkType !== GLB_JSON_CHUNK_TYPE || 20 + chunkLen > buffer.byteLength) {
    throw new Error('유효한 glTF JSON 청크를 찾을 수 없습니다.');
  }
  const jsonBytes = new Uint8Array(buffer, 20, chunkLen);
  let doc: Record<string, unknown>;
  try {
    doc = JSON.parse(new TextDecoder('utf-8').decode(jsonBytes)) as Record<string, unknown>;
  } catch {
    throw new Error('GLB 내부 JSON 청크를 파싱할 수 없습니다.');
  }

  for (const listKey of ['buffers', 'images'] as const) {
    const arr = doc[listKey];
    if (!Array.isArray(arr)) continue;
    for (const entry of arr) {
      if (entry && typeof entry === 'object' && typeof (entry as { uri?: unknown }).uri === 'string') {
        const uri = ((entry as { uri: string }).uri || '').trim();
        if (uri && !/^data:/i.test(uri)) {
          throw new Error(
            '외부 URI를 참조하는 GLB는 보안 및 로컬 검수 정책상 허용되지 않습니다. 모든 버퍼·텍스처를 GLB 내부에 내장해 주세요.'
          );
        }
        if (uri) checkInlineDataUri(uri, listKey);
      }
    }
  }

  const accessors = doc.accessors;
  if (Array.isArray(accessors)) {
    let totalElements = 0;
    for (const acc of accessors) {
      if (acc && typeof acc === 'object' && typeof (acc as { count?: unknown }).count === 'number') {
        totalElements += Math.max(0, (acc as { count: number }).count);
        if (totalElements > MAX_ACCESSOR_ELEMENTS) {
          throw new Error('정점/인덱스 수가 너무 커 브라우저 안전 한도를 초과합니다.');
        }
      }
    }
  }
}

/**
 * Computes the best injective axis assignment between 1..3 target dimensions and
 * the 3 measured bounding-box dimensions (so partial specs like height-only work accurately).
 */
function minAxisAssignmentError(actual3: [number, number, number], targets: number[]): number {
  const perms: [number, number, number][] = [
    [0, 1, 2],
    [0, 2, 1],
    [1, 0, 2],
    [1, 2, 0],
    [2, 0, 1],
    [2, 1, 0],
  ];
  let best = Number.POSITIVE_INFINITY;
  for (const p of perms) {
    let maxErr = 0;
    for (let i = 0; i < targets.length; i++) {
      maxErr = Math.max(maxErr, Math.abs(actual3[p[i]] - targets[i]));
    }
    if (maxErr < best) best = maxErr;
  }
  return best;
}

/**
 * Validates a contributor's `.glb` binary in the browser against `docs/sffwiki-3d-asset-spec.md`.
 * Zero server uploads or external network fetches.
 */
export async function validateGlbBuffer(
  buffer: ArrayBuffer,
  fileName: string,
  category: SandboxAssetCategory,
  targetDims?: TargetDimensionsMm,
  ktx2Loader?: KTX2Loader | null
): Promise<GlbValidationReport> {
  if (buffer.byteLength < 12) {
    throw new Error('유효한 GLB 파일이 아닙니다 (파일 크기가 12바이트 미만).');
  }
  if (buffer.byteLength > MAX_SANDBOX_GLB_BYTES) {
    throw new Error(`파일 용량이 50MB 상한을 초과합니다 (${fmtBytes(buffer.byteLength)}).`);
  }
  const view = new DataView(buffer);
  const magic = view.getUint32(0, true);
  if (magic !== GLB_MAGIC_LE) {
    throw new Error('GLB 바이너리 매직 헤더(glTF)가 일치하지 않습니다. .glb 파일만 업로드하세요.');
  }

  precheckGlbJsonChunk(buffer);

  const manager = new THREE.LoadingManager();
  manager.setURLModifier((url) => {
    if (/^\s*(?:data|blob):/i.test(url)) {
      return url;
    }
    throw new Error(`외부 리소스 요청이 차단되었습니다: ${url}`);
  });

  const loader = new GLTFLoader(manager);
  loader.setMeshoptDecoder(MeshoptDecoder);
  if (ktx2Loader) {
    loader.setKTX2Loader(ktx2Loader);
  }

  const gltf = await new Promise<{ scene?: THREE.Group }>((resolve, reject) => {
    loader.parse(
      buffer,
      '',
      (parsed) => resolve(parsed as { scene?: THREE.Group }),
      (err) => {
        const msg = err instanceof Error ? err.message : String(err);
        if (msg.includes('KTX2Loader')) {
          reject(new Error('KTX2 텍스처 디코더가 초기화되지 않아 이 파일을 열 수 없습니다.'));
          return;
        }
        reject(new Error(msg));
      }
    );
  });

  const sceneRoot = gltf.scene;
  if (!sceneRoot) {
    throw new Error('GLB 파일에 기본 씬(scene)이 포함되어 있지 않습니다.');
  }

  // Strip embedded lights/cameras so contributor GLBs never alter studio or path-tracer lighting
  const strippedLightsOrCameras = stripSandboxLightsAndCameras(sceneRoot);

  sceneRoot.updateMatrixWorld(true);

  const budget = SANDBOX_CATEGORY_BUDGETS[category];
  const checks: GlbValidationCheck[] = [];

  let triangles = 0;
  let meshes = 0;
  let hasNegativeScale = false;
  let nonUnitScaleNodes = 0;
  let pureBlackMats = 0;
  let mirrorMats = 0;
  let doubleSideMats = 0;
  let extraLabelCount = 0;
  const nodeNameSet = new Set<string>();
  const uniqueMats = new Set<THREE.Material>();
  const uniqueTex = new Set<THREE.Texture>();
  const bbox = new THREE.Box3();
  const tempBox = new THREE.Box3();

  sceneRoot.traverse((obj) => {
    if (obj.name) nodeNameSet.add(obj.name);
    if (obj.userData && (obj.userData.label || obj.userData.travel || obj.userData.part !== undefined)) {
      extraLabelCount++;
    }
    if (obj !== sceneRoot) {
      if (obj.scale.x < 0 || obj.scale.y < 0 || obj.scale.z < 0 || obj.matrixWorld.determinant() < 0) {
        hasNegativeScale = true;
      }
      if (
        Math.abs(Math.abs(obj.scale.x) - 1) > 0.002 ||
        Math.abs(Math.abs(obj.scale.y) - 1) > 0.002 ||
        Math.abs(Math.abs(obj.scale.z) - 1) > 0.002
      ) {
        nonUnitScaleNodes++;
      }
    }

    const mesh = obj as THREE.Mesh;
    if (!mesh.isMesh || !mesh.geometry) return;
    meshes++;

    const geo = mesh.geometry;
    let meshTris = 0;
    if (geo.index) {
      meshTris = Math.floor(geo.index.count / 3);
    } else if (geo.attributes.position) {
      meshTris = Math.floor(geo.attributes.position.count / 3);
    }

    const inst = obj as THREE.InstancedMesh;
    if (inst.isInstancedMesh) {
      triangles += meshTris * Math.max(1, inst.count);
      inst.computeBoundingBox();
      if (inst.boundingBox) {
        tempBox.copy(inst.boundingBox).applyMatrix4(inst.matrixWorld);
        bbox.union(tempBox);
      }
    } else {
      triangles += meshTris;
      bbox.expandByObject(mesh);
    }

    const matList = Array.isArray(mesh.material)
      ? mesh.material
      : mesh.material
        ? [mesh.material]
        : [];
    for (const mat of matList) {
      if (uniqueMats.has(mat)) continue;
      uniqueMats.add(mat);

      if (mat.side === THREE.DoubleSide) doubleSideMats++;
      const std = mat as THREE.MeshStandardMaterial;
      const isGlass =
        mat.name.startsWith('SFF_Glass') ||
        (std.transparent && (std.opacity ?? 1) < 0.5) ||
        ('transmission' in std && Number((std as THREE.MeshPhysicalMaterial).transmission) > 0.2);

      if (std.color && !isGlass) {
        const lum = std.color.r * 0.2126 + std.color.g * 0.7152 + std.color.b * 0.0722;
        if (lum < 0.003 && !std.map) pureBlackMats++;
      }
      if (typeof std.roughness === 'number' && std.roughness < 0.04 && !isGlass) {
        mirrorMats++;
      }

      const rec = mat as unknown as Record<string, unknown>;
      for (const val of Object.values(rec)) {
        if (val && typeof val === 'object' && (val as THREE.Texture).isTexture) {
          uniqueTex.add(val as THREE.Texture);
        }
      }
    }
  });

  if (meshes === 0 || bbox.isEmpty()) {
    disposeThreeTree(sceneRoot);
    throw new Error('GLB 내부에 렌더링 가능한 메시가 없습니다.');
  }

  const sizeM = new THREE.Vector3();
  bbox.getSize(sizeM);
  const dimsMm: [number, number, number] = [
    Number((sizeM.x * 1000).toFixed(1)),
    Number((sizeM.y * 1000).toFixed(1)),
    Number((sizeM.z * 1000).toFixed(1)),
  ];
  const minMm: [number, number, number] = [
    Number((bbox.min.x * 1000).toFixed(1)),
    Number((bbox.min.y * 1000).toFixed(1)),
    Number((bbox.min.z * 1000).toFixed(1)),
  ];
  const maxMm: [number, number, number] = [
    Number((bbox.max.x * 1000).toFixed(1)),
    Number((bbox.max.y * 1000).toFixed(1)),
    Number((bbox.max.z * 1000).toFixed(1)),
  ];

  if (!dimsMm.every(Number.isFinite) || !minMm.every(Number.isFinite) || !maxMm.every(Number.isFinite)) {
    disposeThreeTree(sceneRoot);
    throw new Error('GLB 정점 좌표에 NaN 또는 Infinity가 포함되어 바운딩 박스를 계산할 수 없습니다.');
  }

  let maxTexturePx = 0;
  for (const t of uniqueTex) {
    maxTexturePx = Math.max(maxTexturePx, getTextureSizePx(t));
  }

  if (strippedLightsOrCameras > 0) {
    checks.push({
      id: 'lights-cameras',
      label: '내장 조명/카메라 제거',
      severity: 'warn',
      detail: `GLB 내부 조명·카메라 ${strippedLightsOrCameras}개를 프리뷰에서 자동 제외했습니다 (Export 시 조명·카메라 제외 권장).`,
    });
  }

  // 1. Scale / Unit sanity check
  const maxDim = Math.max(...dimsMm);
  const minDim = Math.min(...dimsMm);
  if (maxDim > 2000) {
    checks.push({
      id: 'units',
      label: '단위 및 바운딩 박스 (1 unit = 1m)',
      severity: 'fail',
      detail: `실측 ${dimsMm.join(' × ')} mm — Blender mm 단위를 ×0.001 변환 없이 내보낸 것으로 보입니다.`,
    });
  } else if (maxDim < 5 || minDim <= 0) {
    checks.push({
      id: 'units',
      label: '단위 및 바운딩 박스 (1 unit = 1m)',
      severity: 'fail',
      detail: `실측 ${dimsMm.join(' × ')} mm — 모델 크기가 비정상적으로 작습니다.`,
    });
  } else {
    checks.push({
      id: 'units',
      label: '단위 및 바운딩 박스 (1 unit = 1m)',
      severity: 'pass',
      detail: `실측 W ${dimsMm[0]} × H ${dimsMm[1]} × D ${dimsMm[2]} mm (glTF 미터 단위 정상)`,
    });
  }

  // 2. Target DB dimension comparison (±5mm pass, ±15mm warn, >15mm fail)
  const expectedList = [targetDims?.widthMm, targetDims?.heightMm, targetDims?.depthMm].filter(
    (v): v is number => typeof v === 'number' && Number.isFinite(v) && v > 0
  );
  if (expectedList.length > 0 && maxDim <= 2000) {
    const diffRounded = Number(minAxisAssignmentError(dimsMm, expectedList).toFixed(1));
    if (diffRounded <= 5) {
      checks.push({
        id: 'db-dims',
        label: 'SFFWiki DB 실측 치수 대조 (±5mm)',
        severity: 'pass',
        detail: `최대 오차 ${diffRounded}mm (목표 ${expectedList.join(' / ')} mm 이내 일치)`,
      });
    } else if (diffRounded <= 15) {
      checks.push({
        id: 'db-dims',
        label: 'SFFWiki DB 실측 치수 대조 (±5mm)',
        severity: 'warn',
        detail: `최대 오차 ${diffRounded}mm — 스펙(${expectedList.join(' / ')} mm)과 다소 차이가 있습니다.`,
      });
    } else {
      checks.push({
        id: 'db-dims',
        label: 'SFFWiki DB 실측 치수 대조 (±5mm)',
        severity: 'fail',
        detail: `최대 오차 ${diffRounded}mm 초과 — 목표 스펙(${expectedList.join(' / ')} mm)과 모델 치수를 확인하세요.`,
      });
    }
  }

  // 3. Negative scale & Apply Scale
  if (hasNegativeScale) {
    checks.push({
      id: 'scale',
      label: '트랜스폼 & 면 방향 (음수 스케일 금지)',
      severity: 'fail',
      detail: '음수 스케일 또는 행렬식 < 0 노드가 감지되었습니다. Blender에서 Apply Scale 후 노멀을 재계산하세요.',
    });
  } else if (nonUnitScaleNodes > 0) {
    checks.push({
      id: 'scale',
      label: '트랜스폼 & 면 방향 (Apply Scale)',
      severity: 'warn',
      detail: `스케일이 (1,1,1)이 아닌 노드 ${nonUnitScaleNodes}개 감지 — Export 전 Apply Scale 권장.`,
    });
  } else {
    checks.push({
      id: 'scale',
      label: '트랜스폼 & 면 방향 (Apply Scale)',
      severity: 'pass',
      detail: '음수 스케일 없음, 모든 노드 스케일 정상.',
    });
  }

  // 4. Origin convention check
  if (category === 'case') {
    const floorErr = Math.abs(minMm[1]);
    checks.push({
      id: 'origin',
      label: '원점 규약 (케이스 바닥 Y=0)',
      severity: floorErr <= 15 ? 'pass' : 'warn',
      detail: `바닥 최하단 Y = ${minMm[1]}mm (권장 0mm ±15mm, 발바닥 접지면 중심)`,
    });
  } else if (category === 'cooler' || category === 'aio') {
    const baseErr = Math.abs(minMm[1]);
    checks.push({
      id: 'origin',
      label: '원점 규약 (CPU 접촉면 Y=0)',
      severity: baseErr <= 15 ? 'pass' : 'warn',
      detail: `최하단 Y = ${minMm[1]}mm (표준: 히트스프레더 접촉면 중심 0mm, +Y 성장)`,
    });
  } else {
    const originNear =
      minMm[0] <= 20 && maxMm[0] >= -20 && minMm[1] <= 20 && maxMm[1] >= -20 && minMm[2] <= 20 && maxMm[2] >= -20;
    checks.push({
      id: 'origin',
      label: '원점 규약 (장착 기준점 근접)',
      severity: originNear ? 'pass' : 'warn',
      detail: `BBox 범위 X[${minMm[0]}..${maxMm[0]}], Y[${minMm[1]}..${maxMm[1]}], Z[${minMm[2]}..${maxMm[2]}] mm`,
    });
  }

  // 5. Required & optional socket / mate / port Empty nodes
  const allNames = [...nodeNameSet];
  const lowerMap = new Set(allNames.map((n) => n.toLowerCase()));
  if (budget.requiredNodes.length > 0) {
    const missing = budget.requiredNodes.filter((req) => !lowerMap.has(req.toLowerCase()));
    if (missing.length === 0) {
      checks.push({
        id: 'nodes',
        label: '필수 Empty 소켓/메이트 노드',
        severity: 'pass',
        detail: `필수 노드 ${budget.requiredNodes.length}개 모두 확인 (${budget.requiredNodes.join(', ')})`,
      });
    } else {
      checks.push({
        id: 'nodes',
        label: '필수 Empty 소켓/메이트 노드',
        severity: 'warn',
        detail: `누락된 표준 Empty: ${missing.join(', ')} (추가 시 자동 결착·튜브 연결 지원)`,
      });
    }
  } else if (budget.optionalNodes.length > 0) {
    const foundOpt = budget.optionalNodes.filter((opt) => lowerMap.has(opt.toLowerCase()));
    checks.push({
      id: 'nodes',
      label: '선택 포트 Empty (전원·피팅)',
      severity: foundOpt.length > 0 ? 'pass' : 'info',
      detail:
        foundOpt.length > 0
          ? `감지됨: ${foundOpt.join(', ')}`
          : `미포함 (선택 사항: ${budget.optionalNodes.join(', ')})`,
    });
  }

  if (category === 'case') {
    checks.push({
      id: 'case-extras',
      label: '케이스 분해도 메타데이터 (extras)',
      severity: extraLabelCount > 0 ? 'pass' : 'info',
      detail:
        extraLabelCount > 0
          ? `extras(label/part/travel) 포함 노드 ${extraLabelCount}개 확인`
          : 'extras 미포함 — 분해도/패널 개폐를 위해 label·part·travel 지정 권장',
    });
  }

  // 6. Triangle count budget
  if (triangles <= budget.recTris) {
    checks.push({
      id: 'tris',
      label: '폴리곤 예산 (삼각형 수)',
      severity: 'pass',
      detail: `${triangles.toLocaleString()} tris (권장 ≤${budget.recTris.toLocaleString()})`,
    });
  } else if (triangles <= budget.maxTris) {
    checks.push({
      id: 'tris',
      label: '폴리곤 예산 (삼각형 수)',
      severity: 'warn',
      detail: `${triangles.toLocaleString()} tris — 권장(${budget.recTris.toLocaleString()}) 초과, 상한(${budget.maxTris.toLocaleString()}) 이내`,
    });
  } else {
    checks.push({
      id: 'tris',
      label: '폴리곤 예산 (삼각형 수)',
      severity: 'fail',
      detail: `${triangles.toLocaleString()} tris — 상한(${budget.maxTris.toLocaleString()}) 초과! 타공 메쉬 평면화·베벨 1~2단 축소 필요`,
    });
  }

  // 7. File size budget
  if (buffer.byteLength <= budget.targetBytes) {
    checks.push({
      id: 'size',
      label: '파일 용량 예산',
      severity: 'pass',
      detail: `${fmtBytes(buffer.byteLength)} (목표 ≤${fmtBytes(budget.targetBytes)})`,
    });
  } else if (buffer.byteLength <= budget.warnBytes) {
    checks.push({
      id: 'size',
      label: '파일 용량 예산',
      severity: 'warn',
      detail: `${fmtBytes(buffer.byteLength)} — 승인 시 Meshopt(gltfpack) 압축으로 목표(${fmtBytes(budget.targetBytes)}) 이하 절감 권장`,
    });
  } else {
    checks.push({
      id: 'size',
      label: '파일 용량 예산',
      severity: 'fail',
      detail: `${fmtBytes(buffer.byteLength)} — 원본 용량이 과도합니다 (경고 한도 ${fmtBytes(budget.warnBytes)}). 텍스처 해상도·폴리곤을 줄여주세요.`,
    });
  }

  // 8. Embedded texture resolution budget
  if (uniqueTex.size > 0) {
    checks.push({
      id: 'textures',
      label: '내장 텍스처 해상도',
      severity: maxTexturePx <= budget.maxTexPx ? 'pass' : 'warn',
      detail: `텍스처 ${uniqueTex.size}개, 최대 ${maxTexturePx}px (권장 ≤${budget.maxTexPx}px)`,
    });
  }

  // 9. Standard PBR material naming & forbidden parameters
  const materialNames = [...uniqueMats].map((m) => m.name || '(이름 없음)');
  const stdCount = materialNames.filter((n) => isStandardMaterialName(n)).length;
  const matIssues: string[] = [];
  if (pureBlackMats > 0) matIssues.push(`순수 검정(#000000) ${pureBlackMats}개`);
  if (mirrorMats > 0) matIssues.push(`거울 Roughness(<0.04) ${mirrorMats}개`);
  if (doubleSideMats > Math.max(2, Math.ceil(uniqueMats.size * 0.4))) {
    matIssues.push(`DoubleSide 과다(${doubleSideMats}/${uniqueMats.size})`);
  }

  if (matIssues.length > 0) {
    checks.push({
      id: 'materials',
      label: '표준 PBR 재질 규약',
      severity: 'warn',
      detail: `${matIssues.join(' · ')} / 표준 프리픽스(SFF_*) ${stdCount}/${uniqueMats.size}개`,
    });
  } else if (stdCount === uniqueMats.size && uniqueMats.size > 0) {
    checks.push({
      id: 'materials',
      label: '표준 PBR 재질 규약',
      severity: 'pass',
      detail: `모든 재질(${stdCount}개)이 표준 SFF_* 프리픽스와 물리 파라미터를 준수합니다.`,
    });
  } else {
    checks.push({
      id: 'materials',
      label: '표준 PBR 재질 규약',
      severity: 'info',
      detail: `재질 ${uniqueMats.size}개 중 SFF_* 표준 프리픽스 ${stdCount}개 사용 (권장: SFF_Alu_Anodized_*, SFF_Plastic_Matte_* 등)`,
    });
  }

  const hasFail = checks.some((c) => c.severity === 'fail');
  const hasWarn = checks.some((c) => c.severity === 'warn');
  const verdict = hasFail ? 'fail' : hasWarn ? 'warn' : 'pass';

  return {
    category,
    verdict,
    metrics: {
      fileName,
      fileBytes: buffer.byteLength,
      triangles,
      meshes,
      materialCount: uniqueMats.size,
      textureCount: uniqueTex.size,
      maxTexturePx,
      dimensionsMm: dimsMm,
      bboxMinMm: minMm,
      bboxMaxMm: maxMm,
      detectedNodes: allNames.filter(
        (n) =>
          n.toLowerCase().startsWith('socket_') ||
          n.toLowerCase().startsWith('mate_') ||
          n.toLowerCase().startsWith('port_')
      ),
      materialNames,
      hasNegativeScale,
    },
    checks,
    sceneRoot,
    dispose: (protectedTextures) => disposeThreeTree(sceneRoot, protectedTextures),
  };
}

export function formatReportMarkdown(report: GlbValidationReport): string {
  const m = report.metrics;
  const budget = SANDBOX_CATEGORY_BUDGETS[report.category];
  const badge = report.verdict === 'pass' ? 'PASS' : report.verdict === 'warn' ? 'WARN' : 'FAIL';
  const safeFileName = sanitizeMdToken(m.fileName);
  const safeNodes = m.detectedNodes.map((n) => sanitizeMdToken(n));
  const lines = [
    `### SFFWiki 3D 에셋 자동 검수 리포트 — **${badge}**`,
    `- **파일**: \`${safeFileName}\` (${fmtBytes(m.fileBytes)})`,
    `- **카테고리**: ${budget.label} (\`${report.category}\`)`,
    `- **실측 치수**: ${m.dimensionsMm[0]} × ${m.dimensionsMm[1]} × ${m.dimensionsMm[2]} mm`,
    `- **폴리곤 / 메시 / 재질**: ${m.triangles.toLocaleString()} tris · ${m.meshes} meshes · ${m.materialCount} materials`,
    ...(safeNodes.length > 0 ? [`- **감지된 소켓/포트**: \`${safeNodes.join('`, `')}\``] : []),
    '',
    '| 항목 | 결과 | 상세 |',
    '|---|---|---|',
    ...report.checks.map(
      (c) => `| ${c.label} | **${c.severity.toUpperCase()}** | ${c.detail.replace(/\|/g, '/')} |`
    ),
  ];
  return lines.join('\n');
}

export function getAiPromptTemplate(category: SandboxAssetCategory): string {
  const budget = SANDBOX_CATEGORY_BUDGETS[category];
  const common = `너는 SFFWiki 3D Build Studio용 Blender 4.x Python 모델링 엔지니어다.
실제 제품 스펙(mm 단위)에 기반한 포토리얼리스틱 로우~미드폴리 3D 모델을 생성하는 단일 build.py 스크립트를 작성하라.

[공통 필수 규약]
1. 단위: Blender mm 치수를 미터(×0.001)로 변환해 정확한 실제 크기로 모델링한다.
2. Export: bpy.ops.export_scene.gltf(filepath=..., export_format='GLB', export_yup=True, export_extras=True, export_apply=True)로 .glb 저장 (조명·카메라 제외).
3. 음수 스케일 금지, 모든 메시 노멀 바깥쪽(CCW) 유지.
4. 재질명 프리픽스: SFF_Case_Primary, SFF_Case_Secondary, SFF_Case_Fixed_*, SFF_Alu_Anodized_*, SFF_Steel_Powder_*, SFF_Heatsink_Fin_*, SFF_Copper_Pipe, SFF_PCB_Matte, SFF_Plastic_Matte_*, SFF_Glass_Smoke, SFF_Perf_Mesh, SFF_LED_Fixed_*, SFF_LED_ARGB 사용 (순수 검정 #000000 금지, #16181d 이상).
5. 미세 타공·그릴은 2트라이 평면(SFF_Perf_Mesh)으로 두고 베벨은 1~2단 이하로 제한.`;

  if (category === 'case') {
    return `${common}\n\n[SFF 케이스 규약]\n- 원점 (0,0,0) = 발바닥 최하단 접지면 중심(Y=0), 전면 +Z, 창/좌측 -X, 후면 -Z.\n- 각 오브젝트에 obj["label"], obj["part"], obj["travel"]([dx,dy,dz] mm) 설정.\n- 필수 Empty: socket_mobo_itx, socket_psu_sfx, socket_gpu_pcie, socket_fan_top_1, socket_fan_rear_1.\n- 삼각형 총합 ${budget.recTris.toLocaleString()} 이하.`;
  }
  if (category === 'gpu') {
    return `${common}\n\n[GPU 규약]\n- 원점 (0,0,0) = PCIe x16 골드핑거 장착 중심점, 브래킷 -Z, 길이 +Z, 쿨러 팬 -Y, 백플레이트 +Y.\n- 전원 단자 중심에 port_12v2x6 (또는 port_pcie8) Empty 추가.\n- 삼각형 총합 ${budget.recTris.toLocaleString()} 이하.`;
  }
  if (category === 'aio') {
    return `${common}\n\n[AIO 워터블록 규약]\n- 워터블록(펌프 캡)만 모델링 (라디에이터·팬·2가닥 브레이드 튜브는 엔진 자동 생성).\n- 원점 (0,0,0) = 구리 콜드플레이트 밑면 중심, 높이 +Y 성장.\n- 90° 피팅 2곳에 port_tube_1, port_tube_2 Empty 배치.\n- 삼각형 총합 ${budget.recTris.toLocaleString()} 이하.`;
  }
  if (category === 'mobo') {
    return `${common}\n\n[Mini-ITX 메인보드 규약]\n- 원점 (0,0,0) = 스탠드오프 밑면 중심 (170×170mm), 후면 I/O -Z, 부품면 +Y.\n- 필수 Empty: mate_am5, mate_ddr5, mate_pcie.\n- 삼각형 총합 ${budget.recTris.toLocaleString()} 이하.`;
  }
  return `${common}\n\n[${budget.label} 규약]\n- CPU 쿨러: IHS 접촉면 중심 (0,0,0), +Y 성장 / SFX 파워: 브래킷 장착면 중심 / 시스템 팬: 나사면 중심, 배기 +Y.\n- 삼각형 총합 ${budget.recTris.toLocaleString()} 이하.`;
}
