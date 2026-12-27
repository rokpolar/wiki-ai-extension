import type * as THREE from 'three';
import type assetCompatRules from '../../../../backend/data/asset_compat_rules.json';
import type { PartCategory } from '../types';

export type SandboxAssetCategory = 'case' | PartCategory | 'aio' | 'aio_rad';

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

/** Compatibility facts a case socket declares in its node extras. Extracted by the server only. */
export interface GlbSocketMetadata {
  mountInterface?: string;
  compatibleInterfaces?: string[];
  zone?: 'top' | 'bottom' | 'front' | 'rear' | 'side';
  sizes_mm?: number[];
  rad_support_mm?: number;
  rad_max_stack_mm?: number;
  max_thickness_mm?: number;
  default_dir?: 'intake' | 'exhaust';
  exclusiveGroup?: string;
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

export interface MatingRelationshipRule {
  parentCategory: SandboxAssetCategory;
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
  /** Older name -> current name of the same physical mount. */
  mountInterfaceAliases: Record<string, string>;
  datumNodes: {
    mate: string;
    assetSpecVersion: string;
    socketExtras: string[];
    mateExtras: string[];
    extraSocketInterfaces: string[];
    moboSocketInterfaces: string[];
    gpuSocketInterfaces: string[];
  };
  matingRelationships: MatingRelationshipRule[];
  categories: Record<SandboxAssetCategory, CategoryCompatRule>;
  modelingRules?: typeof assetCompatRules.modelingRules;
}
