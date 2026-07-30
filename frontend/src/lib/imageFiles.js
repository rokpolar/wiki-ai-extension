/**
 * 이미지 파일 선택 목록 관리.
 *
 * 파일 선택창과 드래그앤드롭 모두 기존 목록에 "누적"되므로,
 * 이름+크기가 같은 파일은 중복으로 보고 걸러내고 최대 장수까지만 남긴다.
 */

function fileKey(file) {
  return `${file.name}_${file.size}`;
}

// 이미지 타입만 남깁니다 (드롭된 파일에 문서·폴더가 섞일 수 있음)
export function imagesOnly(files) {
  return Array.from(files).filter((file) => file.type.startsWith("image/"));
}

// 기존 목록에 새 파일을 중복 없이 덧붙이고 최대 장수까지만 남깁니다
export function mergeFiles(existing, incoming, maxFiles) {
  const existingKeys = new Set(existing.map(fileKey));
  const added = Array.from(incoming).filter((file) => !existingKeys.has(fileKey(file)));
  return [...existing, ...added].slice(0, maxFiles);
}

// 대표 사진은 1장만 쓰므로 첫 파일만 남깁니다 (없으면 기존 값 유지)
export function firstFileOrKeep(current, incoming) {
  const files = Array.from(incoming);
  return files.length > 0 ? [files[0]] : current;
}
