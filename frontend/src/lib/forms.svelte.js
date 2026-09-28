/**
 * 폼 입력 상태 — 화면을 오가도 입력이 남도록 화면 밖(모듈)에 둔다.
 *
 * 텍스트 입력은 브라우저(localStorage)에도 백업해 새로고침·전송 실패에 대비한다.
 * 이미지는 백업하지 않는다 (서버 임시저장으로 보관).
 */

import { clearLocalDraft, loadLocalDraft } from "./localDrafts.js";

export const DRAFT_GENERATE = "generate";
export const DRAFT_APPEND = "append";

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
const restoredDc = loadLocalDraft("dcimport") || {};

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
