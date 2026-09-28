<script>
  // 새 위키 문서 생성 — 틀 선택, 제목, 텍스트, 이미지
  import ImageFields from "../components/ImageFields.svelte";
  import { api } from "../lib/api.js";
  import { catalog } from "../lib/catalog.svelte.js";
  import { discardUsedDraft } from "../lib/drafts.svelte.js";
  import {
    DRAFT_GENERATE,
    GENERATE_BACKUP_FIELDS,
    buildFormData,
    generateForm as form,
    resetGenerateForm,
    textSnapshot
  } from "../lib/forms.svelte.js";
  import { saveLocalDraft } from "../lib/localDrafts.js";
  import { runTask, task } from "../lib/task.svelte.js";
  import {
    CUSTOM_TEMPLATE_VALUE,
    blockedTemplateMessage,
    isBlockedTemplateName,
    resolveSelectedTemplate,
    templateHint
  } from "../lib/templates.js";

  const FAILURE_MESSAGE = "문서 생성에 실패했습니다. 임시저장 버튼을 눌러 입력 내용을 보관하세요.";

  let formError = $state("");

  const templateNote = $derived(
    form.templateName === CUSTOM_TEMPLATE_VALUE
      ? "위키에 없는 틀 이름을 직접 입력할 수 있습니다."
      : templateHint(catalog.templates, form.templateName)
  );
  const overLimit = $derived(form.text.length > catalog.maxText);

  // 입력 텍스트는 브라우저에도 백업한다 (새로고침·전송 실패 대비)
  $effect(() => {
    const snapshot = textSnapshot(form, GENERATE_BACKUP_FIELDS);
    const timer = setTimeout(() => saveLocalDraft(DRAFT_GENERATE, snapshot), 400);
    return () => clearTimeout(timer);
  });

  function validate() {
    const template = resolveSelectedTemplate(form.templateName, form.templateCustom);
    if (!template) return form.templateName === CUSTOM_TEMPLATE_VALUE ? "틀 이름을 입력하세요." : "틀을 선택하세요.";
    if (isBlockedTemplateName(template)) return blockedTemplateMessage(template);
    if (!form.pageTitle.trim()) return "위키 문서 제목을 입력하세요.";
    if (!form.text.trim() && form.images.length === 0) {
      return "텍스트 정보 또는 AI 전송 이미지 중 하나 이상을 입력해 주세요.";
    }
    if (overLimit) return `텍스트는 최대 ${catalog.maxText.toLocaleString()}자까지 입력할 수 있습니다.`;
    if (form.images.length > catalog.maxImages) return `이미지는 최대 ${catalog.maxImages}장까지 업로드할 수 있습니다.`;
    return "";
  }

  async function submit(event) {
    event.preventDefault();
    formError = validate();
    if (formError) return;

    const body = buildFormData(
      {
        template_name: resolveSelectedTemplate(form.templateName, form.templateCustom),
        page_title: form.pageTitle.trim(),
        text: form.text
      },
      form
    );
    await runTask(() => api.post("/generate", { form: body }), {
      busyMessage: "데이터를 전송하고 있습니다...",
      failureMessage: FAILURE_MESSAGE,
      onSuccess: () => {
        discardUsedDraft(DRAFT_GENERATE);
        resetGenerateForm();
      }
    });
  }
</script>

<form class="tool-panel form-grid" onsubmit={submit} novalidate>
  {#if formError}
    <div class="notice error" role="alert">{formError}</div>
  {/if}

  <div class="form-row-pair">
    <label class="form-field-template">
      <div class="form-field-label-head form-field-template-head">
        <span>적용할 틀 *</span>
        <small>{templateNote}</small>
      </div>
      <select bind:value={form.templateName} class:placeholder-value={!form.templateName} required>
        <option value="">{catalog.templatesLoaded ? "틀을 선택하세요" : "틀 목록을 불러오는 중..."}</option>
        {#if catalog.templates.length}
          <optgroup label="미디어위키 틀">
            {#each catalog.templates as template (template.name)}
              <option value={template.name}>{template.name}</option>
            {/each}
          </optgroup>
        {/if}
        <option value={CUSTOM_TEMPLATE_VALUE}>직접 입력...</option>
      </select>
    </label>

    <label class="form-field-title">
      <div class="form-field-label-head">
        <span>위키 문서 제목 *</span>
        <small>이 제목으로 위키 페이지가 생성됩니다.</small>
      </div>
      <input bind:value={form.pageTitle} type="text" required placeholder="저장할 미디어위키 문서의 제목" />
    </label>
  </div>

  {#if form.templateName === CUSTOM_TEMPLATE_VALUE}
    <label class="full">
      <span>틀 이름 직접 입력 *</span>
      <input bind:value={form.templateCustom} type="text" placeholder="틀 이름" required />
    </label>
  {/if}

  <label class="full form-field-source-text">
    <div class="form-field-label-head">
      <span>텍스트 정보</span>
      <small class:over={overLimit}>
        {form.text.length.toLocaleString()} / {catalog.maxText.toLocaleString()}자
      </small>
    </div>
    <textarea
      bind:value={form.text}
      rows="8"
      placeholder="제품·인물·대상에 대한 설명을 적어주세요. AI 전송 이미지와 함께 분석됩니다."
    ></textarea>
  </label>

  <ImageFields
    aiLabel="AI에 전송할 이미지"
    max={catalog.maxImages}
    bind:images={form.images}
    bind:representative={form.representative}
  />

  <button class="primary-action" type="submit" disabled={task.busy}>
    {task.busy ? "처리 중..." : "문서 생성 시작"}
  </button>
</form>
