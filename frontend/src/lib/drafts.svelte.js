/**
 * 서버 임시저장(보관함) — 생성용/수정용 초안을 종류별로 따로 관리한다.
 *
 * 이미지는 서버에 원본으로 보관되고, 불러올 때 다시 File 객체로 되돌린다.
 */

import { api, errorText } from "./api.js";
import { catalog } from "./catalog.svelte.js";
import {
  DRAFT_APPEND,
  DRAFT_GENERATE,
  appendForm,
  buildFormData,
  formForDraftType,
  generateForm
} from "./forms.svelte.js";
import { resolveSelectedTemplate, templateSelection } from "./templates.js";

export const drafts = $state({
  /** 목록을 불러온 초안 종류 */ type: DRAFT_GENERATE,
  items: [],
  open: false,
  loading: false,
  saving: false,
  notice: ""
});

export async function refreshDrafts(type = drafts.type) {
  drafts.type = type;
  try {
    const items = await api.get("/drafts", { query: { draft_type: type } });
    if (drafts.type === type) drafts.items = items;
  } catch {
    // 목록을 못 받아도 폼 사용은 막지 않는다
  }
}

export async function openDraftPanel(type) {
  drafts.open = true;
  drafts.loading = true;
  await refreshDrafts(type);
  drafts.loading = false;
}

export function closeDraftPanel() {
  drafts.open = false;
}

function draftFields(type) {
  if (type === DRAFT_APPEND) {
    return {
      draft_type: DRAFT_APPEND,
      draft_id: appendForm.draftId || "",
      page_title: appendForm.pageTitle,
      text: appendForm.text,
      instruction: appendForm.instruction,
      label: appendForm.pageTitle.trim()
    };
  }
  return {
    draft_type: DRAFT_GENERATE,
    draft_id: generateForm.draftId || "",
    template_name: resolveSelectedTemplate(generateForm.templateName, generateForm.templateCustom),
    template_custom: generateForm.templateCustom,
    page_title: generateForm.pageTitle,
    text: generateForm.text,
    label: generateForm.pageTitle.trim()
  };
}

/** 현재 종류의 폼을 서버에 임시저장한다. */
export async function saveDraft(type) {
  const form = formForDraftType(type);
  drafts.saving = true;
  drafts.notice = "";
  try {
    const saved = await api.post("/drafts", {
      form: buildFormData(draftFields(type), form)
    });
    form.draftId = saved.draft_id;
    drafts.notice = "임시저장했습니다.";
    await refreshDrafts(type);
    return true;
  } catch (error) {
    drafts.notice = errorText(error, "임시저장에 실패했습니다.");
    return false;
  } finally {
    drafts.saving = false;
  }
}

async function imagesToFiles(draft) {
  const files = await Promise.all(
    (draft.images || []).map(async (image) => {
      const blob = await api.blob(`/drafts/${draft.draft_id}/images/${image.image_id}`);
      const file = new File([blob], image.filename, { type: image.mime || blob.type || "image/jpeg" });
      return { role: image.role, file };
    })
  );
  return {
    images: files.filter((item) => item.role !== "representative").map((item) => item.file),
    representative: files.filter((item) => item.role === "representative").map((item) => item.file).slice(0, 1)
  };
}

/**
 * 임시저장을 불러와 해당 종류의 폼에 채운다.
 * @returns {Promise<string | null>} 불러온 초안 종류 (실패하면 null)
 */
export async function loadDraft(draftId) {
  drafts.loading = true;
  drafts.notice = "";
  try {
    const draft = await api.get(`/drafts/${draftId}`);
    const type = draft.draft_type === DRAFT_APPEND ? DRAFT_APPEND : DRAFT_GENERATE;
    const files = await imagesToFiles(draft);
    if (type === DRAFT_APPEND) {
      Object.assign(appendForm, {
        pageTitle: draft.page_title || "",
        text: draft.text || "",
        instruction: draft.instruction || "",
        draftId: draft.draft_id,
        ...files
      });
    } else {
      Object.assign(generateForm, {
        ...templateSelection(catalog.templates, draft.template_name, draft.template_custom),
        pageTitle: draft.page_title || "",
        text: draft.text || "",
        draftId: draft.draft_id,
        ...files
      });
    }
    drafts.open = false;
    drafts.notice = `"${draft.label}" 임시저장을 불러왔습니다.`;
    return type;
  } catch (error) {
    drafts.notice = errorText(error, "임시저장을 불러오지 못했습니다.");
    return null;
  } finally {
    drafts.loading = false;
  }
}

export async function deleteDraft(draftId) {
  drafts.loading = true;
  drafts.notice = "";
  try {
    await api.delete(`/drafts/${draftId}`);
    for (const form of [generateForm, appendForm]) {
      if (form.draftId === draftId) form.draftId = null;
    }
    await refreshDrafts();
  } catch (error) {
    drafts.notice = errorText(error, "삭제에 실패했습니다.");
  } finally {
    drafts.loading = false;
  }
}

/** 작업이 성공하면 그 작업에 쓰인 서버 임시저장을 지운다. */
export function discardUsedDraft(type) {
  const form = formForDraftType(type);
  const draftId = form.draftId;
  form.draftId = null;
  if (!draftId) return;
  api
    .delete(`/drafts/${draftId}`)
    .catch(() => {})
    .finally(() => refreshDrafts(type));
}
