/**
 * 이미지 파일 선택 목록 관리.
 *
 * 파일 선택창과 드래그앤드롭 모두 기존 목록에 "누적"된다.
 * 이름+크기가 같은 파일은 중복으로 보고 걸러내며, 최대 장수까지만 남긴다.
 */

function fileKey(file) {
  return `${file.name}_${file.size}_${file.lastModified}`;
}

/** 이미지 타입만 남긴다 (드롭된 파일에 문서·폴더가 섞일 수 있음). */
export function imagesOnly(files) {
  return Array.from(files || []).filter((file) => file.type.startsWith("image/"));
}

/**
 * 새 파일을 기존 목록에 더한다. max가 1이면 새 파일로 바꾼다 (대표 사진).
 * @param {File[]} existing
 * @param {Iterable<File>} incoming
 * @param {number} max
 */
export function addFiles(existing, incoming, max) {
  const added = imagesOnly(incoming);
  if (!added.length) return existing;
  if (max === 1) return [added[0]];
  const seen = new Set(existing.map(fileKey));
  const unique = added.filter((file) => !seen.has(fileKey(file)));
  return [...existing, ...unique].slice(0, max);
}
