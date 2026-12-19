export function fmtBytes(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
  return `${Math.round(bytes / 1024)} KB`;
}

export function sanitizeMdToken(raw: string): string {
  return raw.replace(/[`\r\n|<>\[\]]/g, '_').slice(0, 80);
}
