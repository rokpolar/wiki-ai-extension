<script>
  // 디시인사이드 글을 위키 문서로 불러오기 (운영자 전용)
  import { api } from "../lib/api.js";
  import { catalog } from "../lib/catalog.svelte.js";
  import { DC_BACKUP_FIELDS, dcForm as form, textSnapshot } from "../lib/forms.svelte.js";
  import { saveLocalDraft } from "../lib/localDrafts.js";
  import { runTask, task } from "../lib/task.svelte.js";
  import { blockedTemplateMessage, isBlockedTemplateName } from "../lib/templates.js";

  const FAILURE_MESSAGE = "import에 실패했습니다. 입력 내용은 이 화면에 남아 있습니다.";

  let formError = $state("");

  $effect(() => {
    const snapshot = textSnapshot(form, DC_BACKUP_FIELDS);
    const timer = setTimeout(() => saveLocalDraft("dcimport", snapshot), 400);
    return () => clearTimeout(timer);
  });

  function validate() {
    if (!form.url.trim()) return "디시 글 URL을 입력하세요.";
    if (!form.templateName) return "틀을 선택하세요.";
    if (isBlockedTemplateName(form.templateName)) return blockedTemplateMessage(form.templateName);
    if (!form.pageTitle.trim()) return "위키 문서 제목을 입력하세요.";
    return "";
  }

  async function submit(event) {
    event.preventDefault();
    formError = validate();
    if (formError) return;
    await runTask(
      () =>
        api.post("/dcimport", {
          json: {
            url: form.url.trim(),
            template_name: form.templateName,
            page_title: form.pageTitle.trim(),
            instruction: form.instruction.trim() || null
          }
        }),
      { busyMessage: "URL을 전송하고 있습니다...", failureMessage: FAILURE_MESSAGE }
    );
  }
</script>

<form class="tool-panel form-grid" onsubmit={submit} novalidate>
  {#if formError}
    <div class="notice error" role="alert">{formError}</div>
  {/if}

  <label class="full">
    <span>디시 글 URL *</span>
    <input
      bind:value={form.url}
      type="url"
      required
      placeholder="https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1626743"
    />
    <small>DCinside 게시글의 URL을 지원합니다.</small>
  </label>

  <label>
    <span>틀 *</span>
    <select bind:value={form.templateName} required>
      <option value="" disabled>틀을 선택하세요</option>
      {#each catalog.templates as template (template.name)}
        <option value={template.name}>{template.name}</option>
      {/each}
    </select>
    <small>문서 주제에 맞는 틀을 지정합니다. (예: GPU)</small>
  </label>

  <label>
    <span>위키 문서 제목 *</span>
    <input bind:value={form.pageTitle} type="text" required placeholder="예: ASUS PROART 지포스 RTX5090 OC D7 32GB" />
    <small>커뮤니티 글 제목이 아니라, 만들 위키 문서의 주제를 입력합니다.</small>
  </label>

  <label class="full">
    <span>추가 지시</span>
    <textarea bind:value={form.instruction} rows="4" placeholder="예: 비교 결과를 wikitable로 정리해줘"></textarea>
  </label>

  <button class="primary-action" type="submit" disabled={task.busy}>
    {task.busy ? "처리 중..." : "import 시작"}
  </button>
</form>
