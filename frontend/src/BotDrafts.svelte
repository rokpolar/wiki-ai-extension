<script>
  import { onMount, tick } from "svelte";
  import FileDropzone from "./FileDropzone.svelte";

  export let aiExtensionUrl = (path) => path;

  let loading = false;
  let error = "";
  let status = null;
  let drafts = [];
  let selectedId = "";
  let detail = null;
  let actionLoading = "";
  let repImageInput;
  let representativeFiles = [];
  let repDragActive = false;
  let botCtrlLoading = false;
  let statusPollTimer = null;

  async function fetchJson(path, options = {}) {
    const response = await fetch(aiExtensionUrl(path), {
      credentials: "include",
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {})
      }
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || data.error || data.message || "요청에 실패했습니다.");
    }
    return data;
  }

  function formatTime(ts) {
    if (!ts) return "-";
    return new Date(ts * 1000).toLocaleString("ko-KR");
  }

  function resetRepresentativeImage() {
    representativeFiles = [];
    repDragActive = false;
    if (repImageInput) {
      repImageInput.value = "";
    }
  }

  function syncRepresentativeFiles() {
    const incoming = Array.from(repImageInput?.files || []);
    if (incoming.length > 0) {
      representativeFiles = [incoming[0]];
    }
  }

  function setDroppedRepresentativeFiles(files) {
    const incoming = Array.from(files).filter((f) => f.type.startsWith("image/"));
    if (incoming.length > 0) {
      representativeFiles = [incoming[0]];
    }
  }

  function removeRepresentativeFile(index) {
    representativeFiles = representativeFiles.filter((_, i) => i !== index);
  }

  async function loadStatus() {
    status = await fetchJson("/admin/bot-drafts/status");
  }

  async function loadDrafts() {
    drafts = await fetchJson("/admin/bot-drafts/items?status=pending_review");
    await ensureDraftSelection();
  }

  async function ensureDraftSelection() {
    if (!drafts.length) {
      selectedId = "";
      detail = null;
      resetRepresentativeImage();
      return;
    }
    const stillExists = drafts.some((draft) => draft.draft_id === selectedId);
    if (!selectedId || !stillExists) {
      await selectDraft(drafts[0].draft_id);
    }
  }

  async function loadDetail(draftId) {
    if (!draftId) {
      detail = null;
      return;
    }
    detail = await fetchJson(`/admin/bot-drafts/${draftId}`);
  }

  async function loadAll() {
    loading = true;
    error = "";
    try {
      await Promise.all([loadStatus(), loadDrafts()]);
    } catch (err) {
      error = err.message;
    } finally {
      loading = false;
    }
  }

  async function selectDraft(draftId, { focus = true } = {}) {
    selectedId = draftId;
    resetRepresentativeImage();
    await loadDetail(draftId);
    if (focus) {
      await tick();
      document.querySelector(".bot-draft-item.active")?.focus();
    }
  }

  async function approveDraft() {
    if (!selectedId || actionLoading) return;
    actionLoading = "approve";
    error = "";
    try {
      syncRepresentativeFiles();
      const formData = new FormData();
      if (representativeFiles[0]) {
        formData.append("representative_image", representativeFiles[0]);
      }
      const response = await fetch(aiExtensionUrl(`/admin/bot-drafts/${selectedId}/approve`), {
        method: "POST",
        credentials: "include",
        body: formData
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.detail || data.error || data.message || "승인에 실패했습니다.");
      }
      selectedId = "";
      detail = null;
      resetRepresentativeImage();
      await loadAll();
    } catch (err) {
      error = err.message;
    } finally {
      actionLoading = "";
    }
  }

  function isEditableTarget(target) {
    if (!target || !(target instanceof HTMLElement)) return false;
    const tag = target.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
    return target.isContentEditable;
  }

  function handleDraftListKeydown(event) {
    if (event.key !== "Delete" && event.key !== "Backspace") return;
    if (!selectedId || actionLoading) return;
    if (isEditableTarget(event.target)) return;

    event.preventDefault();
    rejectDraft("키보드 삭제");
  }

  async function rejectDraft(reason = "운영자 거절") {
    if (!selectedId || actionLoading) return;
    actionLoading = "reject";
    error = "";
    try {
      await fetchJson(`/admin/bot-drafts/${selectedId}/reject`, {
        method: "POST",
        body: JSON.stringify({ reason })
      });
      selectedId = "";
      detail = null;
      resetRepresentativeImage();
      await loadAll();
    } catch (err) {
      error = err.message;
    } finally {
      actionLoading = "";
    }
  }

  async function rejectAllDrafts() {
    if (!drafts.length || actionLoading) return;
    const count = drafts.length;
    if (!window.confirm(`검토 대기 중인 초안 ${count}건을 모두 거절·삭제할까요?`)) {
      return;
    }
    actionLoading = "reject-all";
    error = "";
    try {
      const result = await fetchJson("/admin/bot-drafts/reject-all", {
        method: "POST",
        body: JSON.stringify({ reason: "전체 삭제" })
      });
      selectedId = "";
      detail = null;
      resetRepresentativeImage();
      await loadAll();
      if (result.rejected === 0) {
        error = "삭제할 초안이 없습니다.";
      }
    } catch (err) {
      error = err.message;
    } finally {
      actionLoading = "";
    }
  }

  async function recollectDraft() {
    if (!selectedId || actionLoading) return;
    actionLoading = "recollect";
    error = "";
    try {
      await fetchJson(`/admin/bot-drafts/${selectedId}/recollect`, { method: "POST" });
      selectedId = "";
      detail = null;
      resetRepresentativeImage();
      await loadAll();
    } catch (err) {
      error = err.message;
    } finally {
      actionLoading = "";
    }
  }

  async function startBot() {
    if (botCtrlLoading) return;
    botCtrlLoading = true;
    error = "";
    try {
      await fetchJson("/admin/bot/start", { method: "POST" });
      await loadStatus();
    } catch (err) {
      error = err.message;
    } finally {
      botCtrlLoading = false;
    }
  }

  async function stopBot() {
    if (botCtrlLoading) return;
    botCtrlLoading = true;
    error = "";
    try {
      await fetchJson("/admin/bot/stop", { method: "POST" });
      await loadStatus();
    } catch (err) {
      error = err.message;
    } finally {
      botCtrlLoading = false;
    }
  }

  onMount(() => {
    loadAll();
    statusPollTimer = setInterval(() => {
      loadStatus().catch(() => {});
      loadDrafts().catch(() => {});
    }, 30000);
    window.addEventListener("keydown", handleDraftListKeydown);
    return () => {
      if (statusPollTimer) clearInterval(statusPollTimer);
      window.removeEventListener("keydown", handleDraftListKeydown);
    };
  });
</script>

<section class="bot-drafts">
  <div class="bot-drafts-head">
    <p class="lede">봇이 수집한 부품 초안입니다. 승인 전에는 위키에 공개되지 않습니다.</p>
    <div class="bot-run-controls">
      <span class="bot-run-badge" class:running={status?.bulk_mode}>
        {status?.bulk_mode ? "수집 중" : "대기"}
      </span>
      {#if status?.bulk_mode}
        <button class="danger-action" type="button" on:click={stopBot} disabled={botCtrlLoading}>
          {botCtrlLoading ? "중지 중..." : "수집 중지"}
        </button>
      {:else}
        <button class="primary-action" type="button" on:click={startBot} disabled={botCtrlLoading}>
          {botCtrlLoading ? "시작 중..." : "수집 시작"}
        </button>
      {/if}
      <button class="secondary-action" type="button" on:click={loadAll} disabled={loading}>
        {loading ? "불러오는 중..." : "새로고침"}
      </button>
    </div>
  </div>

  {#if error}
    <div class="notice error">{error}</div>
  {/if}

  {#if status}
    <div class="bot-status-grid">
      <article class="stat-card">
        <span class="stat-label">오늘 API</span>
        <strong class="stat-value">{status.calls_today} / {status.daily_limit}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">남은 한도</span>
        <strong class="stat-value">{status.remaining}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">검토 대기</span>
        <strong class="stat-value">{status.drafts?.pending_review ?? 0}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">제품 후보</span>
        <strong class="stat-value">{status.products?.pending_queue_depth ?? 0}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">서킷</span>
        <strong class="stat-value">
          {status.circuits?.fetch_open ? "fetch OPEN" : status.circuits?.llm_open ? "LLM OPEN" : "정상"}
        </strong>
      </article>
    </div>
  {/if}

  <div class="bot-drafts-layout">
    <div class="bot-draft-list">
      <div class="bot-draft-list-head">
        <h2>초안 목록</h2>
        <button
          class="danger-action"
          type="button"
          on:click={rejectAllDrafts}
          disabled={!drafts.length || !!actionLoading}
        >
          {actionLoading === "reject-all" ? "삭제 중..." : "전체 삭제"}
        </button>
      </div>
      {#if !drafts.length}
        <p>검토 대기 중인 봇 초안이 없습니다.</p>
      {:else}
        {#each drafts as draft}
          <button
            type="button"
            class="bot-draft-item"
            class:active={draft.draft_id === selectedId}
            on:click={() => selectDraft(draft.draft_id)}
          >
            <strong>{draft.page_title}</strong>
            <span>{draft.template_name} · {draft.coverage_pct}%</span>
            <time>{formatTime(draft.created_at)}</time>
          </button>
        {/each}
      {/if}
    </div>

    <div class="bot-draft-detail">
      <h2>미리보기</h2>
      {#if !detail}
        <p>왼쪽에서 초안을 선택하세요.</p>
      {:else}
        <dl class="bot-meta">
          <div><dt>틀</dt><dd>{detail.template_name}</dd></div>
          <div><dt>출처</dt><dd><a href={detail.source_url} target="_blank" rel="noopener">{detail.source_url}</a></dd></div>
          <div><dt>필드 채움</dt><dd>{detail.coverage_pct}%</dd></div>
        </dl>

        <h3>필드</h3>
        <pre class="bot-json">{JSON.stringify(detail.fields, null, 2)}</pre>

        <h3>본문 wikitext</h3>
        <pre class="bot-preview">{detail.body_wikitext || "(본문 없음)"}</pre>

        <FileDropzone
          bind:imageInput={repImageInput}
          bind:selectedFiles={representativeFiles}
          bind:dragActive={repDragActive}
          maxImages={1}
          label="대표 사진 넣기"
          addLabel="대표 사진"
          syncFiles={syncRepresentativeFiles}
          setDroppedFiles={setDroppedRepresentativeFiles}
          removeFile={removeRepresentativeFile}
        />
        <p class="bot-rep-hint">선택 사항입니다. 승인 시 틀의 사진 필드에 업로드됩니다.</p>

        <div class="bot-draft-actions">
          <button class="primary-action" type="button" on:click={approveDraft} disabled={!!actionLoading}>
            {actionLoading === "approve" ? "승인 중..." : "승인 · 위키 등록"}
          </button>
          <button class="secondary-action" type="button" on:click={recollectDraft} disabled={!!actionLoading}>
            {actionLoading === "recollect" ? "요청 중..." : "재수집"}
          </button>
          <button class="danger-action" type="button" on:click={rejectDraft} disabled={!!actionLoading}>
            {actionLoading === "reject" ? "거절 중..." : "거절"}
          </button>
        </div>
      {/if}
    </div>
  </div>
</section>

<style>
  .bot-drafts-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 16px;
    margin-bottom: 16px;
    flex-wrap: wrap;
  }

  .bot-run-controls {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }

  .bot-run-badge {
    padding: 4px 10px;
    border-radius: 999px;
    font-size: 0.8rem;
    font-weight: 600;
    background: var(--bg);
    border: 1px solid var(--line);
    color: var(--muted);
  }

  .bot-run-badge.running {
    background: color-mix(in srgb, #16a34a 15%, transparent);
    border-color: #16a34a;
    color: #16a34a;
  }

  .bot-status-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
    gap: 12px;
    margin-bottom: 20px;
  }

  .bot-drafts-layout {
    display: grid;
    grid-template-columns: minmax(220px, 320px) 1fr;
    gap: 20px;
  }

  .bot-draft-list,
  .bot-draft-detail {
    border: 1px solid var(--line);
    border-radius: 12px;
    padding: 16px;
    background: var(--panel);
  }

  .bot-draft-list-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 12px;
  }

  .bot-draft-list-head h2 {
    margin: 0;
  }

  .bot-draft-item {
    display: grid;
    gap: 4px;
    width: 100%;
    text-align: left;
    padding: 12px;
    margin-bottom: 8px;
    border: 1px solid var(--line);
    border-radius: 10px;
    background: transparent;
    cursor: pointer;
  }

  .bot-draft-item.active {
    border-color: var(--accent);
    background: color-mix(in srgb, var(--accent) 8%, transparent);
  }

  .bot-meta {
    display: grid;
    gap: 8px;
    margin-bottom: 16px;
  }

  .bot-meta div {
    display: grid;
    grid-template-columns: 88px 1fr;
    gap: 8px;
  }

  .bot-json,
  .bot-preview {
    white-space: pre-wrap;
    word-break: break-word;
    background: var(--bg);
    border: 1px solid var(--line);
    border-radius: 8px;
    padding: 12px;
    max-height: 240px;
    overflow: auto;
    font-size: 0.85rem;
  }

  .bot-rep-hint {
    margin: 8px 0 0;
    color: var(--muted);
    font-size: 0.85rem;
  }

  .bot-draft-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-top: 16px;
  }

  @media (max-width: 900px) {
    .bot-drafts-layout {
      grid-template-columns: 1fr;
    }
  }
</style>
