import { assetUrl } from '../../engine/core/assetUrl';

export const MOBILE_SIZE_GUARD_BYTES = 2.5 * 1024 * 1024; // 2.5 MB

export function formatBytes(bytes?: number | null): string | null {
  if (!bytes || bytes <= 0) return null;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDimensions(dims?: number[] | null): string | null {
  if (!dims || dims.length < 3) return null;
  const [a, b, c] = dims.map((v) => Math.round(v));
  if (!a && !b && !c) return null;
  // Motherboard specs supply the two PCB dimensions without a length field.
  if (!a && b && c) return `${b} × ${c} mm`;
  return `${a} × ${b} × ${c} mm`;
}

export function isDataSaverOrLargeMobile(fileSizeBytes?: number | null): {
  gated: boolean;
  reason: 'save-data' | 'mobile-large' | null;
} {
  const nav = navigator as Navigator & {
    connection?: { saveData?: boolean; effectiveType?: string };
  };
  if (nav.connection?.saveData) {
    return { gated: true, reason: 'save-data' };
  }
  const isMobile =
    window.matchMedia?.('(max-width: 768px)').matches ||
    window.matchMedia?.('(pointer: coarse)').matches;
  if (isMobile && fileSizeBytes && fileSizeBytes > MOBILE_SIZE_GUARD_BYTES) {
    return { gated: true, reason: 'mobile-large' };
  }
  return { gated: false, reason: null };
}

export function getReferrerOrigin(): string | undefined {
  try {
    return new URL(document.referrer).origin;
  } catch {
    return undefined;
  }
}

export function isAllowedParentOrigin(
  origin: string,
  referrerOrigin?: string,
  viewerOrigin = window.location.origin
): boolean {
  try {
    const { protocol, hostname, origin: canonicalOrigin } = new URL(origin);
    if (origin !== canonicalOrigin || (protocol !== 'https:' && protocol !== 'http:')) return false;
    return origin === viewerOrigin ||
      origin === referrerOrigin ||
      hostname === 'sffwiki.org' ||
      hostname.endsWith('.sffwiki.org') ||
      hostname === 'localhost' ||
      hostname === '127.0.0.1';
  } catch {
    return false;
  }
}

export function getPreviewUrl(path?: string | null): string | null {
  if (!path) return null;
  try {
    return assetUrl(path);
  } catch {
    return null;
  }
}
