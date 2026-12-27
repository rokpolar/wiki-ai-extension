import * as THREE from 'three';
import { stripSandboxLightsAndCameras } from '../core/disposeThree';
import { GLTFLoader, type GLTF } from 'three/addons/loaders/GLTFLoader.js';
import type { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { precheckGlbHeader, precheckGlbJsonChunk } from './glb/binaryPrecheck';
import { budgetChecks } from './glb/budgetChecks';
import { datumChecks } from './glb/datumChecks';
import { disposeThreeTree } from './glb/dispose';
import { geometryChecks } from './glb/geometryChecks';
import { inspectScene } from './glb/sceneInspection';
import type {
  GlbValidationCheck,
  GlbValidationReport,
  SandboxAssetCategory,
  TargetDimensionsMm,
} from './glb/types';

// Public API facade — implementation lives in ./glb/*
export type {
  AssetCompatRules,
  CategoryCompatRule,
  CheckSeverity,
  DatumBoundsCheck,
  GlbValidationCheck,
  GlbValidationMetrics,
  GlbValidationReport,
  MatingRelationshipRule,
  SandboxAssetCategory,
  TargetDimensionsMm,
} from './glb/types';
export { MAX_SANDBOX_GLB_BYTES } from './glb/binaryPrecheck';
export {
  ASSET_COMPAT_RULES,
  getCategoryCompatRule,
  SANDBOX_CATEGORY_BUDGETS,
  STANDARD_MAT_PREFIXES,
} from './glb/rules';
export { disposeThreeTree } from './glb/dispose';
export { extractTargetDimsFromPart } from './glb/targetDims';
export { formatReportMarkdown, getAiPromptTemplate } from './glb/report';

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
  precheckGlbHeader(buffer);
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

  const scene = inspectScene(gltf, sceneRoot);
  const checks: GlbValidationCheck[] = [];

  if (strippedLightsOrCameras > 0) {
    checks.push({
      id: 'lights-cameras',
      label: '내장 조명/카메라 제거',
      severity: 'warn',
      detail: `GLB 내부 조명, 카메라 ${strippedLightsOrCameras}개를 프리뷰에서 자동 제외했습니다 (Export 시 조명, 카메라 제외 권장).`,
    });
  }

  checks.push(...geometryChecks(scene.dimsMm, scene.bodyDimsMm, targetDims, scene.hasNegativeScale, scene.nonUnitScaleNodes));
  checks.push(...datumChecks(category, scene));
  const budgetResult = budgetChecks(category, buffer, scene, gltf.parser.json.materials?.length);
  checks.push(...budgetResult.checks);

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
      triangles: scene.triangles,
      meshes: scene.meshes,
      materialCount: scene.uniqueMats.size,
      textureCount: scene.uniqueTex.size,
      maxTexturePx: scene.maxTexturePx,
      dimensionsMm: scene.dimsMm,
      bboxMinMm: scene.minMm,
      bboxMaxMm: scene.maxMm,
      detectedNodes: [...scene.positions.keys()],
      materialNames: budgetResult.materialNames,
      hasNegativeScale: scene.hasNegativeScale,
    },
    checks,
    sceneRoot,
    dispose: (protectedTextures) => disposeThreeTree(sceneRoot, protectedTextures),
  };
}
