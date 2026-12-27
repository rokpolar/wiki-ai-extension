import assetCompatRules from '../../../../backend/data/asset_compat_rules.json';
import type * as THREE from 'three';
import type { AssetCompatRules, CategoryCompatRule, SandboxAssetCategory } from './types';

export const ASSET_COMPAT_RULES = assetCompatRules as unknown as AssetCompatRules;
export const STANDARD_MAT_PREFIXES = ASSET_COMPAT_RULES.standardMaterialPrefixes;
export const getCategoryCompatRule = (category: SandboxAssetCategory) => ASSET_COMPAT_RULES.categories[category];
export const SANDBOX_CATEGORY_BUDGETS = Object.fromEntries(
  Object.entries(ASSET_COMPAT_RULES.categories).map(([id, rule]) => [id, { ...rule, ...rule.budgets }])
) as Record<SandboxAssetCategory, CategoryCompatRule & CategoryCompatRule['budgets']>;

const FAN_SOCKET_INTERFACES = new Set<string>(
  ASSET_COMPAT_RULES.socketFanExtrasSchema.sizesMm.map((mm) => `fan.${mm}.v1`),
);
const RAD_SOCKET_INTERFACES = new Set<string>(
  ASSET_COMPAT_RULES.socketFanExtrasSchema.radSupportMm.map((mm) => `rad.${mm}.v1`),
);

export const KNOWN_SOCKET_INTERFACES = new Set<string>([
  ...Object.values(ASSET_COMPAT_RULES.mountInterfaces),
  ...ASSET_COMPAT_RULES.datumNodes.extraSocketInterfaces,
  ...FAN_SOCKET_INTERFACES,
  ...RAD_SOCKET_INTERFACES,
]);

/** The current name of a mount that models may still declare under an older one. */
export function canonicalMountInterface(mountInterface: string): string {
  const aliases = ASSET_COMPAT_RULES.mountInterfaceAliases;
  return Object.hasOwn(aliases, mountInterface) ? aliases[mountInterface] : mountInterface;
}

/** Interfaces the `mate_primary` of a category may declare. */
export function acceptedMountInterfaces(category: SandboxAssetCategory): string[] {
  const { mountInterfaces, mountInterface } = ASSET_COMPAT_RULES.categories[category];
  return mountInterfaces ?? (mountInterface ? [mountInterface] : []);
}

export const MOBO_SOCKET_INTERFACES = new Set<string>(ASSET_COMPAT_RULES.datumNodes.moboSocketInterfaces);
export const GPU_SOCKET_INTERFACES = new Set<string>(ASSET_COMPAT_RULES.datumNodes.gpuSocketInterfaces);

/** Fan socket extras: mountInterface fan.<size>.v1 (or sizes_mm) is enough; optional fields are checked only if present. */
export function validFanExtras(data: THREE.Object3D['userData'], socketName = '') {
  const schema = ASSET_COMPAT_RULES.socketFanExtrasSchema;
  const hasIface = FAN_SOCKET_INTERFACES.has(data.mountInterface);
  const hasSizes = 'sizes_mm' in data;
  if (!hasIface && !hasSizes) return false;
  if ('zone' in data) {
    if (!schema.zones.includes(data.zone)) return false;
    if (socketName.startsWith('socket_fan_')) {
      const zoneToken = socketName.split('_')[2];
      if (schema.zones.includes(zoneToken) && data.zone !== zoneToken) return false;
    }
  }
  if (hasSizes) {
    if (!Array.isArray(data.sizes_mm) || data.sizes_mm.length === 0
      || !data.sizes_mm.every((size: number) => schema.sizesMm.includes(size))) return false;
  }
  if ('default_dir' in data && !schema.defaultDirs.includes(data.default_dir)) return false;
  if ('max_thickness_mm' in data && !(Number.isFinite(data.max_thickness_mm) && data.max_thickness_mm > 0)) return false;
  if ('rad_support_mm' in data && !schema.radSupportMm.includes(data.rad_support_mm)) return false;
  return true;
}

export function isStandardMaterialName(name: string): boolean {
  return STANDARD_MAT_PREFIXES.some((prefix) => name.startsWith(prefix));
}
