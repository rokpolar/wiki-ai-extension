const appBase = (import.meta.env.BASE_URL || '/').replace(/\/+$/, '');
const modelBase = import.meta.env.VITE_MODEL_BASE_URL?.trim().replace(/\/+$/, '');

/** Keep API calls on the app origin and preserve the Basis directory's trailing slash. */
export function assetUrl(path: string): string {
  if (/^(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(path)) return path;
  const suffix = path.startsWith('/') ? path : '/' + path;
  const external = modelBase && /^\/(models|basis)\//.test(suffix);
  return (external ? modelBase : appBase) + suffix;
}
