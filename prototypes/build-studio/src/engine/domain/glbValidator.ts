import assetCompatRules from '../../../backend/data/asset_compat_rules.json';
import * as THREE from 'three';
import { stripSandboxLightsAndCameras } from '../core/disposeThree';
import { GLTFLoader, type GLTF } from 'three/addons/loaders/GLTFLoader.js';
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
  eligibleForSubmission: boolean;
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

export interface MatingRelationshipRule {
  parentCategory: SandboxAssetCategory | 'rad';
  childCategory: SandboxAssetCategory;
  parentNode: string;
  /** Datum v2 interface both sides must agree on */
  mountInterface: string;
  childOrigin: string;
  description: string;
}

/** One [lo, hi] window (null = open) on the datum-frame AABB, in millimetres. */
export interface DatumBoundsCheck {
  axis: 'x' | 'y' | 'z';
  bound: 'min' | 'max' | 'center' | 'size';
  rangeMm: [number | null, number | null];
}

export interface CategoryCompatRule {
  label: string;
  targetPartCategory: PartCategory | null;
  socketId: string | null;
  originSummary: string;
  orientationSummary: string;
  originCheck: { type: 'datumBounds'; checks: DatumBoundsCheck[] };
  /** Interface the part's `mate_primary` must declare (categories with several, e.g. psu, list `mountInterfaces`) */
  mountInterface?: string;
  mountInterfaces?: string[];
  requiredNodes: string[];
  optionalNodes: string[];
  budgets: typeof assetCompatRules.categories.case.budgets;
}

export interface AssetCompatRules {
  specVersion: string;
  coordinateSystem: typeof assetCompatRules.coordinateSystem;
  standardMaterialPrefixes: string[];
  socketFanExtrasSchema: typeof assetCompatRules.socketFanExtrasSchema;
  mountInterfaces: Record<string, string>;
  datumNodes: { mate: string; assetSpecVersion: string; socketExtras: string[]; mateExtras: string[] };
  matingRelationships: MatingRelationshipRule[];
  categories: Record<SandboxAssetCategory, CategoryCompatRule>;
}

export const ASSET_COMPAT_RULES = assetCompatRules as unknown as AssetCompatRules;
export const STANDARD_MAT_PREFIXES = ASSET_COMPAT_RULES.standardMaterialPrefixes;
export const getCategoryCompatRule = (category: SandboxAssetCategory) => ASSET_COMPAT_RULES.categories[category];
export const SANDBOX_CATEGORY_BUDGETS = Object.fromEntries(
  Object.entries(ASSET_COMPAT_RULES.categories).map(([id, rule]) => [id, { ...rule, ...rule.budgets }])
) as Record<SandboxAssetCategory, CategoryCompatRule & CategoryCompatRule['budgets']>;

function validFanExtras(data: THREE.Object3D['userData']) {
  const schema = ASSET_COMPAT_RULES.socketFanExtrasSchema;
  // Datum v2 fan sockets only need their interface; the legacy zone/size metadata is optional
  if (data.mountInterface === ASSET_COMPAT_RULES.mountInterfaces.fan && !('zone' in data)) return true;
  return schema.zones.includes(data.zone) && schema.defaultDirs.includes(data.default_dir)
    && Array.isArray(data.sizes_mm) && data.sizes_mm.length > 0
    && data.sizes_mm.every((size: number) => schema.sizesMm.includes(size))
    && Number.isFinite(data.max_thickness_mm) && data.max_thickness_mm > 0
    && (!('rad_support_mm' in data) || schema.radSupportMm.includes(data.rad_support_mm));
}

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

  const gltf = await new Promise<GLTF>((resolve, reject) => {
    loader.parse(
      buffer,
      '',
      resolve,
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
  const positions = new Map<string, THREE.Vector3>();
  const fanSockets: THREE.Object3D[] = [];
  let mateNode: THREE.Object3D | undefined;
  const socketNodes: THREE.Object3D[] = [];
  const uniqueMats = new Set<THREE.Material>();
  const uniqueTex = new Set<THREE.Texture>();
  const bbox = new THREE.Box3();
  const tempBox = new THREE.Box3();

  sceneRoot.traverse((obj) => {
    // Use the authored node name, independent of Three's renaming and extras.name.
    const index = gltf.parser.associations.get(obj)?.nodes;
    const node = index === undefined ? undefined : gltf.parser.json.nodes[index];
    const name = node?.name;
    if (typeof name === 'string' && /^(socket_|mate_|port_)/i.test(name)) {
      positions.set(name, new THREE.Vector3().setFromMatrixPosition(obj.matrixWorld));
      if (name.startsWith('socket_fan_') && node.extras !== undefined) fanSockets.push(obj);
      if (name === ASSET_COMPAT_RULES.datumNodes.mate) mateNode = obj;
      if (name.startsWith('socket_')) socketNodes.push(obj);
    }
    if (['label', 'part', 'travel'].every(key => Object.hasOwn(obj.userData, key))) extraLabelCount++;
    if (obj !== sceneRoot) {
      if (obj.scale.x < 0 || obj.scale.y < 0 || obj.scale.z < 0 || obj.matrixWorld.determinant() < 0) {
        hasNegativeScale = true;
      }
      if (
        Math.abs(Math.abs(obj.scale.x) - 1) > 1e-4 ||
        Math.abs(Math.abs(obj.scale.y) - 1) > 1e-4 ||
        Math.abs(Math.abs(obj.scale.z) - 1) > 1e-4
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

  // Mechanical Datum Contract v2: windows on the datum-frame AABB (millimetres, parts are already in their datum)
  const axisValue = (check: DatumBoundsCheck) => {
    const i = 'xyz'.indexOf(check.axis);
    const lo = minMm[i];
    const hi = maxMm[i];
    return check.bound === 'min' ? lo : check.bound === 'max' ? hi : check.bound === 'center' ? (lo + hi) / 2 : hi - lo;
  };
  const violated = budget.originCheck.checks.filter((check) => {
    const [lo, hi] = check.rangeMm;
    const value = axisValue(check);
    return (lo !== null && value < lo) || (hi !== null && value > hi);
  });
  checks.push({
    id: 'origin', label: '원점 및 방향', severity: violated.length === 0 ? 'pass' : 'warn',
    detail: `${budget.originSummary} · ${budget.orientationSummary} · 범위 [${minMm}] ~ [${maxMm}] mm` +
      (violated.length ? ` · 벗어남: ${violated.map((c) => `${c.axis}.${c.bound}=${Number(axisValue(c).toFixed(1))}`).join(', ')}` : ''),
  });

  // mate_primary == local origin, identity rotation, unit scale, matching mountInterface (datum v2)
  const datum = ASSET_COMPAT_RULES.datumNodes;
  const mateProblems: string[] = [];
  if (!mateNode) {
    mateProblems.push(`${datum.mate} 누락`);
  } else {
    const world = mateNode.matrixWorld.elements;
    const identity = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
    if (world.some((v, i) => Math.abs(v - identity[i]) > 1e-6)) {
      mateProblems.push(`${datum.mate}가 원점/단위 회전이 아닙니다 (모델 원점이 곧 결착점이어야 합니다)`);
    }
    const accepted = budget.mountInterfaces ?? (budget.mountInterface ? [budget.mountInterface] : []);
    if (!accepted.includes(mateNode.userData.mountInterface)) {
      mateProblems.push(`mountInterface ${JSON.stringify(mateNode.userData.mountInterface)} ∉ [${accepted.join(', ')}]`);
    }
    if (mateNode.userData.assetSpecVersion !== datum.assetSpecVersion) {
      mateProblems.push(`assetSpecVersion ≠ ${datum.assetSpecVersion}`);
    }
  }
  const knownInterfaces = new Set(Object.values(ASSET_COMPAT_RULES.mountInterfaces));
  const unknownSockets = socketNodes.filter((obj) => !knownInterfaces.has(obj.userData.mountInterface)).map((obj) => obj.name);
  checks.push({
    id: 'datum',
    label: '메카니컬 데이텀 v2 (mate_primary)',
    severity: mateProblems.length ? 'fail' : unknownSockets.length ? 'warn' : 'pass',
    detail: mateProblems.join(' / ') || (unknownSockets.length
      ? `소켓 extras.mountInterface 누락/미등록: ${unknownSockets.join(', ')}`
      : `${datum.mate} 원점 일치 · ${mateNode?.userData.mountInterface}`),
  });

  const missing = budget.requiredNodes.filter(name => !positions.has(name));
  const expanded = bbox.clone().expandByScalar(0.08);
  const stray = [...positions].filter(([, pos]) => !expanded.containsPoint(pos)).map(([name]) => name);
  const notes: string[] = [];
  if (missing.length) notes.push(`제출 불가 · Blender에서 필수 Empty를 추가하고 다시 내보내세요 (${missing.join(', ')})`);
  if (stray.length) notes.push(`모델 범위에서 80mm 초과 이탈 · ${stray.join(', ')}`);
  const first = positions.get('port_tube_1');
  const second = positions.get('port_tube_2');
  if (category === 'aio' && first && second && first.distanceTo(second) < 0.002) {
    notes.push('튜브 포트 간격을 2mm 이상으로 조정하세요.');
  }
  checks.push({
    id: 'nodes', label: '결착 Empty 노드',
    severity: missing.length ? 'fail' : notes.length ? 'warn' : 'pass',
    detail: notes.join(' / ') || budget.requiredNodes.join(', ') || '필수 노드 없음',
  });

  if (category === 'case' && fanSockets.length) {
    const invalid = fanSockets.filter(obj => !validFanExtras(obj.userData));
    checks.push({
      id: 'fan-sockets', label: '팬 소켓 extras', severity: invalid.length ? 'warn' : 'pass',
      detail: invalid.length ? `부품 호환성 규칙의 팬 메타데이터를 확인하세요 · ${invalid.map(o => o.name).join(', ')}` : '정상',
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
  if (doubleSideMats > 0) {
    matIssues.push(`DoubleSide 사용(${doubleSideMats}/${uniqueMats.size})`);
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
      severity: gltf.parser.json.materials?.length ? 'warn' : 'info',
      detail: `재질 ${uniqueMats.size}개 중 SFF_* 표준 프리픽스 ${stdCount}개 사용 (권장: SFF_Alu_Anodized_*, SFF_Plastic_Matte_* 등)`,
    });
  }

  const hasFail = checks.some((c) => c.severity === 'fail');
  const hasWarn = checks.some((c) => c.severity === 'warn');
  const verdict = hasFail ? 'fail' : hasWarn ? 'warn' : 'pass';

  return {
    category,
    verdict,
    eligibleForSubmission: verdict !== 'fail',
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
      detectedNodes: [...positions.keys()],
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
4. 재질명 프리픽스 ${STANDARD_MAT_PREFIXES.join(', ')} 사용 (순수 검정 금지).
5. 미세 타공·그릴은 2트라이 평면(SFF_Perf_Mesh)으로 두고 베벨은 1~2단 이하로 제한.`;

  return `${common}

[${budget.label} 규약]
- 원점 (0,0,0) = ${budget.originSummary}, ${budget.orientationSummary}
- 필수 Empty ${budget.requiredNodes.join(', ') || '없음'}
- 선택 Empty ${budget.optionalNodes.join(', ') || '없음'}
- 삼각형 총합 ${budget.recTris.toLocaleString()} 이하.
${category === 'case' ? '분해도용 label, part, travel(mm) extras 설정.' : ''}
${category === 'aio' ? '워터블록만 모델링하고 피팅 2곳에 2mm 이상 간격으로 포트를 배치.' : ''}`.trim();
}
