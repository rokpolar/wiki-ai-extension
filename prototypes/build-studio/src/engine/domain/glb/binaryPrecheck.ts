import { fmtBytes } from './format';

export const MAX_SANDBOX_GLB_BYTES = 50 * 1024 * 1024; // 50 MB hard browser safety limit
const MAX_INLINE_IMAGE_BYTES = 16 * 1024 * 1024;
const INLINE_IMAGE_MIME_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp', 'image/ktx2', 'image/avif']);
const INLINE_BUFFER_MIME_TYPES = new Set(['application/octet-stream', 'application/gltf-buffer']);
const MAX_ACCESSOR_ELEMENTS = 5_000_000;

const GLB_MAGIC_LE = 0x46546c67; // 'glTF'
const GLB_JSON_CHUNK_TYPE = 0x4e4f534a; // 'JSON'

/** Rejects buffers that are too small, too large, or lack the GLB magic header. */
export function precheckGlbHeader(buffer: ArrayBuffer): void {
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
export function precheckGlbJsonChunk(buffer: ArrayBuffer): void {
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
            '외부 URI를 참조하는 GLB는 보안 및 로컬 검수 정책상 허용되지 않습니다. 모든 버퍼, 텍스처를 GLB 내부에 내장해 주세요.'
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
