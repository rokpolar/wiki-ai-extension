/**
 * 폼 입력 상태 — 화면을 오가도 입력이 남도록 화면 밖(모듈)에 둔다.
 *
 * 텍스트 입력은 브라우저(localStorage)에도 백업해 새로고침·전송 실패에 대비한다.
 * 이미지는 백업하지 않는다 (서버 임시저장으로 보관).
 */

import { clearLocalDraft, loadLocalDraft, saveLocalDraft } from "./localDrafts.js";

export const DRAFT_GENERATE = "generate";
export const DRAFT_APPEND = "append";
export const DRAFT_DCIMPORT = "dcimport";

const AUTOSAVE_DELAY_MS = 400;

function emptyGenerate() {
  return {
    templateName: "",
    templateCustom: "",
    pageTitle: "",
    text: "",
    /** @type {File[]} */ images: [],
    /** @type {File[]} */ representative: [],
    /** 불러오거나 저장한 서버 임시저장 ID */ draftId: null
  };
}

function emptyAppend() {
  return {
    pageTitle: "",
    text: "",
    instruction: "",
    /** @type {File[]} */ images: [],
    /** @type {File[]} */ representative: [],
    draftId: null
  };
}

function emptyDcImport() {
  return { url: "", templateName: "", pageTitle: "", instruction: "" };
}

const restoredGenerate = loadLocalDraft(DRAFT_GENERATE) || {};
const restoredAppend = loadLocalDraft(DRAFT_APPEND) || {};
const restoredDc = loadLocalDraft(DRAFT_DCIMPORT) || {};

export const generateForm = $state({
  ...emptyGenerate(),
  templateName: restoredGenerate.templateName || "",
  templateCustom: restoredGenerate.templateCustom || "",
  pageTitle: restoredGenerate.pageTitle || "",
  text: restoredGenerate.text || ""
});

export const appendForm = $state({
  ...emptyAppend(),
  pageTitle: restoredAppend.pageTitle || "",
  text: restoredAppend.text || "",
  instruction: restoredAppend.instruction || ""
});

export const dcForm = $state({ ...emptyDcImport(), ...restoredDc });

/** 백업할 텍스트 필드만 뽑는다 (이미지·임시저장 ID 제외). */
export function textSnapshot(form, fields) {
  return Object.fromEntries(fields.map((field) => [field, form[field]]));
}

export const GENERATE_BACKUP_FIELDS = ["templateName", "templateCustom", "pageTitle", "text"];
export const APPEND_BACKUP_FIELDS = ["pageTitle", "text", "instruction"];
export const DC_BACKUP_FIELDS = ["url", "templateName", "pageTitle", "instruction"];

/**
 * 입력이 바뀔 때마다 텍스트 필드를 잠시 뒤 브라우저에 백업한다.
 * 컴포넌트 초기화 중에 호출해야 한다 ($effect).
 */
export function autosaveLocalDraft(draftKey, form, fields) {
  $effect(() => {
    const snapshot = textSnapshot(form, fields);
    const timer = setTimeout(() => saveLocalDraft(draftKey, snapshot), AUTOSAVE_DELAY_MS);
    return () => clearTimeout(timer);
  });
}

/** 텍스트 길이·이미지 장수가 한도를 넘으면 안내 문구를, 아니면 빈 문자열을 반환한다. */
export function inputLimitError({ textLength, maxText, imageCount, maxImages }) {
  if (textLength > maxText) return `텍스트는 최대 ${maxText.toLocaleString()}자까지 입력할 수 있습니다.`;
  if (imageCount > maxImages) return `이미지는 최대 ${maxImages}장까지 업로드할 수 있습니다.`;
  return "";
}

export function resetGenerateForm() {
  Object.assign(generateForm, emptyGenerate());
  clearLocalDraft(DRAFT_GENERATE);
}

export function resetAppendForm() {
  Object.assign(appendForm, emptyAppend());
  clearLocalDraft(DRAFT_APPEND);
}

export function formForDraftType(draftType) {
  return draftType === DRAFT_APPEND ? appendForm : generateForm;
}

/** 이미지·대표사진을 담은 multipart 본문을 만든다. */
export function buildFormData(fields, { images = [], representative = [] } = {}) {
  const formData = new FormData();
  for (const [key, value] of Object.entries(fields)) {
    if (value !== null && value !== undefined) formData.set(key, value);
  }
  for (const file of images) formData.append("images", file);
  if (representative[0]) formData.append("representative_image", representative[0]);
  return formData;
}
