<script>
  // 기존 위키 문서 수정 — 대상 문서 자동완성, 추가 내용, 지시사항, 이미지
  import ImageFields from "../components/ImageFields.svelte";
  import PageTitleInput from "../components/PageTitleInput.svelte";
  import { api } from "../lib/api.js";
  import { catalog } from "../lib/catalog.svelte.js";
  import { discardUsedDraft } from "../lib/drafts.svelte.js";
  import {
    APPEND_BACKUP_FIELDS,
    DRAFT_APPEND,
    appendForm as form,
    autosaveLocalDraft,
    buildFormData,
    inputLimitError,
    resetAppendForm
  } from "../lib/forms.svelte.js";
  import { runTask, task } from "../lib/task.svelte.js";

  const FAILURE_MESSAGE = "문서 수정에 실패했습니다. 임시저장 버튼을 눌러 입력 내용을 보관하세요.";

  let formError = $state("");

  const overLimit = $derived(form.text.length > catalog.maxAppendText);

  autosaveLocalDraft(DRAFT_APPEND, form, APPEND_BACKUP_FIELDS);

  function validate() {
    if (!form.pageTitle.trim()) return "대상 위키 문서를 입력하세요.";
    const hasInput =
      form.text.trim() || form.images.length || form.representative.length || form.instruction.trim();
    if (!hasInput) return "추가할 내용, 이미지, 지시사항 중 하나 이상이 필요합니다.";
    return inputLimitError({
      textLength: form.text.length,
      maxText: catalog.maxAppendText,
      imageCount: form.images.length,
      maxImages: catalog.maxImages
    });
  }

  async function submit(event) {
    event.preventDefault();
    formError = validate();
    if (formError) return;

    const body = buildFormData(
      { page_title: form.pageTitle.trim(), text: form.text, instruction: form.instruction },
      form
    );
    await runTask(() => api.post("/append", { form: body }), {
      busyMessage: "데이터를 전송하고 있습니다...",
      failureMessage: FAILURE_MESSAGE,
      onSuccess: () => {
        discardUsedDraft(DRAFT_APPEND);
        resetAppendForm();
      }
    });
  }
</script>

<form class="tool-panel form-grid" onsubmit={submit} novalidate>
  {#if formError}
    <div class="notice error" role="alert">{formError}</div>
  {/if}

  <PageTitleInput bind:value={form.pageTitle} />

  <label class="full">
    <span>추가·반영할 내용 <small class="optional-label">(선택)</small></span>
    <textarea
      bind:value={form.text}
      rows="7"
      placeholder="문서에 반영할 새 정보를 적어주세요. 비워 두고 지시사항만으로 기존 문서를 고칠 수도 있습니다."
    ></textarea>
    <small class:over={overLimit}>
      {form.text.length.toLocaleString()} / {catalog.maxAppendText.toLocaleString()}자
    </small>
  </label>

  <label class="full">
    <span>지시사항 <small class="optional-label">(선택)</small></span>
    <textarea
      bind:value={form.instruction}
      rows="4"
      placeholder="예: 성능 비교 섹션을 새로 써줘 / 오래된 스펙 문단을 최신 정보로 바꿔줘 / 빈 정보칸을 본문 내용으로 채워줘"
    ></textarea>
  </label>

  <ImageFields
    aiLabel="추가할 이미지"
    max={catalog.maxImages}
    bind:images={form.images}
    bind:representative={form.representative}
  />

  <p class="full append-note">
    AI가 기존 문서 전체(본문·인포박스·섹션)를 지시에 맞게 수정합니다. 추가 내용·이미지·지시사항 중 하나만
    있어도 됩니다. 업로드한 대표 사진은 인포박스 사진 필드에 반영되고, 추가 이미지는 갤러리 섹션으로 붙습니다.
  </p>

  <button class="primary-action" type="submit" disabled={task.busy}>
    {task.busy ? "처리 중..." : "문서 수정 시작"}
  </button>
</form>
