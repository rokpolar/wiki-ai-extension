import type { SandboxAssetCategory } from '../../engine/domain/glbValidator';
export const MAX_CONVERT_BYTES = 30 * 1024 * 1024;
export const CATEGORIES: SandboxAssetCategory[] = [
  'gpu',
  'cooler',
  'aio',
  'aio_rad',
  'psu',
  'mobo',
  'ram',
  'fan_top',
  'fan_rear',
  'case',
];

export function fmtBytes(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
  return `${Math.round(bytes / 1024)} KB`;
}

export function wikiLink(title: string) {
  return 'https://sffwiki.org/index.php/' + encodeURIComponent(title.replaceAll(' ', '_'));
}

/** `?admin=1` reveals the admin-token form for reviewing without a wiki administrator session. */
export function isAdminUrl(): boolean {
  return typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('admin') === '1';
}
