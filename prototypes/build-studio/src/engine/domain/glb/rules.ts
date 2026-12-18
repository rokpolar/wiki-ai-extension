import assetCompatRules from '../../../../backend/data/asset_compat_rules.json';
import type * as THREE from 'three';
import type { AssetCompatRules, CategoryCompatRule, SandboxAssetCategory } from './types';

export const ASSET_COMPAT_RULES = assetCompatRules as unknown as AssetCompatRules;
export const STANDARD_MAT_PREFIXES = ASSET_COMPAT_RULES.standardMaterialPrefixes;
export const getCategoryCompatRule = (category: SandboxAssetCategory) => ASSET_COMPAT_RULES.categories[category];
export const SANDBOX_CATEGORY_BUDGETS = Object.fromEntries(
  Object.entries(ASSET_COMPAT_RULES.categories).map(([id, rule]) => [id, { ...rule, ...rule.budgets }])
) as Record<SandboxAssetCategory, CategoryCompatRule & CategoryCompatRule['budgets']>;

export function validFanExtras(data: THREE.Object3D['userData']) {
  const schema = ASSET_COMPAT_RULES.socketFanExtrasSchema;
  // Datum v2 fan sockets only need their interface; the legacy zone/size metadata is optional
  if (data.mountInterface === ASSET_COMPAT_RULES.mountInterfaces.fan && !('zone' in data)) return true;
  return schema.zones.includes(data.zone) && schema.defaultDirs.includes(data.default_dir)
    && Array.isArray(data.sizes_mm) && data.sizes_mm.length > 0
    && data.sizes_mm.every((size: number) => schema.sizesMm.includes(size))
    && Number.isFinite(data.max_thickness_mm) && data.max_thickness_mm > 0
    && (!('rad_support_mm' in data) || schema.radSupportMm.includes(data.rad_support_mm));
}

export function isStandardMaterialName(name: string): boolean {
  return STANDARD_MAT_PREFIXES.some((prefix) => name.startsWith(prefix));
}
