const appBase = (import.meta.env.BASE_URL || '/').replace(/\/+$/, '');
const modelBase = import.meta.env.VITE_MODEL_BASE_URL?.trim().replace(/\/+$/, '');
const unsafeUrlCharacters = /[\u0000-\u0020\u007f\\]/;
const traversal = /(?:^|\/)\.{1,2}(?:\/|$)/;

function hasSafePath(path: string): boolean {
  try {
    const decoded = decodeURIComponent(path);
    return !traversal.test(decoded) && !/[\u0000-\u001f\u007f\\]/.test(decoded) &&
      !decoded.startsWith('//') && !/%[\da-f]{2}/i.test(decoded);
  } catch {
    return false;
  }
}

function isLoopback(host: string): boolean {
  return host === 'localhost' || host === '127.0.0.1';
}

function configuredModelOrigin(): string | undefined {
  if (!modelBase || unsafeUrlCharacters.test(modelBase) || !/^https?:\/\//i.test(modelBase)) return undefined;
  try {
    const url = new URL(modelBase);
    if (url.username || url.password || url.search || url.hash) return undefined;
    if (url.protocol === 'https:' || (url.protocol === 'http:' && isLoopback(url.hostname))) {
      return url.origin;
    }
  } catch {
    return undefined;
  }
  return undefined;
}

/** Keeps API paths on the app base and routes models and Basis files to the configured CDN. */
export function assetUrl(path: string): string {
  if (!path || unsafeUrlCharacters.test(path) || path.startsWith('//')) {
    throw new Error('Invalid Studio asset URL');
  }

  if (/^[a-z][a-z0-9+.-]*:/i.test(path)) {
    const match = /^https?:\/\/[^/?#]+([^?#]*)/i.exec(path);
    if (!match || !hasSafePath(match[1])) throw new Error('Invalid Studio asset URL');
    const url = new URL(path);
    const wikiHost = url.hostname === 'sffwiki.org' || url.hostname.endsWith('.sffwiki.org');
    const allowed =
      (url.protocol === 'https:' && (wikiHost || url.origin === configuredModelOrigin())) ||
      (url.protocol === 'http:' && isLoopback(url.hostname));
    if (!allowed || url.username || url.password) throw new Error('Untrusted Studio asset URL');
    return url.href;
  }

  const suffix = path.startsWith('/') ? path : '/' + path;
  if (!hasSafePath(suffix.split(/[?#]/, 1)[0])) throw new Error('Invalid Studio asset URL');
  if (modelBase && /^\/(models|basis)\//.test(suffix)) {
    if (!configuredModelOrigin()) throw new Error('Invalid Studio model base URL');
    // Validate the base path together with the asset path before using it.
    return assetUrl(modelBase + suffix);
  }
  return appBase + suffix;
}
