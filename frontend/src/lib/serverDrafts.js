/**
 * 서버 임시저장(보관함) API.
 *
 * 생성용/수정용 초안은 종류(draft_type)별로 따로 관리된다.
 * 이미지는 서버에 보관되며, 불러올 때 다시 File 객체로 되돌린다.
 */

import { aiExtensionUrl, fetchJsonOrEmpty } from "./api.js";

const WITH_SESSION = { credentials: "include" };

// 현재 종류의 임시저장 목록을 불러옵니다. 실패하면 null.
export async function fetchDraftList(draftType) {
  try {
    const response = await fetch(
      aiExtensionUrl(`/drafts?draft_type=${draftType}`),
      WITH_SESSION
    );
    if (!response.ok) return null;
    return await response.json();
  } catch (_) {
    return null;
  }
}

export function saveDraft(formData) {
  return fetchJsonOrEmpty("/drafts", {
    method: "POST",
    body: formData,
    credentials: "include"
  });
}

export function loadDraft(draftId) {
  return fetchJsonOrEmpty(`/drafts/${draftId}`, WITH_SESSION);
}

export function deleteDraft(draftId) {
  return fetch(aiExtensionUrl(`/drafts/${draftId}`), {
    method: "DELETE",
    credentials: "include"
  });
}

// 임시저장 이미지 한 장을 File 객체로 변환합니다
async function draftImageToFile(draftId, image) {
  const response = await fetch(
    aiExtensionUrl(`/drafts/${draftId}/images/${image.image_id}`),
    WITH_SESSION
  );
  if (!response.ok) throw new Error("이미지를 불러오지 못했습니다.");
  const blob = await response.blob();
  return new File([blob], image.filename, { type: image.mime || blob.type || "image/jpeg" });
}

// 임시저장 이미지를 폼 파일 입력으로 변환합니다 (AI 이미지 / 대표 이미지 분리)
export async function draftImagesToFiles(draft) {
  const aiFiles = [];
  let representative = [];
  for (const image of draft.images || []) {
    const file = await draftImageToFile(draft.draft_id, image);
    if (image.role === "representative") representative = [file];
    else aiFiles.push(file);
  }
  return { aiFiles, representative };
}
