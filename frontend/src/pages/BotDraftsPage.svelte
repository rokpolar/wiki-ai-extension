<script>
  // 봇 수집 초안 검토 — 수집 상태, 초안 목록·미리보기, 승인(위키 게시)·거절·재수집
  import { tick } from "svelte";

  import FileDropzone from "../components/FileDropzone.svelte";
  import { api, errorText } from "../lib/api.js";
  import { formatTime } from "../lib/format.js";

  const REFRESH_INTERVAL_MS = 30_000;

  let status = $state(null);
  let drafts = $state([]);
  let selectedId = $state("");
  let detail = $state(null);
  let representative = $state([]);
  let loading = $state(false);
  let action = $state("");
  let error = $state("");
  let notice = $state("");
  let confirmRejectAll = $state(false);

  async function loadStatus() {
    status = await api.get("/admin/bot/status");
  }

  async function selectDraft(draftId, { focus = true } = {}) {
    selectedId = draftId;
    representative = [];
    detail = draftId ? await api.get(`/admin/bot/drafts/${draftId}`) : null;
    if (focus) {
      await tick();
      document.querySelector(".bot-draft-item.active")?.focus();
    }
  }

  async function loadDrafts() {
    drafts = await api.get("/admin/bot/drafts", { query: { status: "pending_review" } });
    if (!drafts.some((draft) => draft.draft_id === selectedId)) {
      await selectDraft(drafts[0]?.draft_id || "", { focus: false });
    }
  }

  async function loadAll() {
    loading = true;
    error = "";
    try {
      await Promise.all([loadStatus(), loadDrafts()]);
    } catch (err) {
      error = errorText(err);
    } finally {
      loading = false;
    }
  }

  /** 버튼 하나의 작업을 실행한다 — 진행 표시·오류 표시·목록 새로고침을 한곳에서 처리한다. */
  async function run(name, fn, { reload = true } = {}) {
    if (action) return;
    action = name;
    error = "";
    notice = "";
    try {
      await fn();
      if (reload) await loadAll();
    } catch (err) {
      error = errorText(err);
    } finally {
      action = "";
    }
  }

  const approve = () =>
    run("approve", async () => {
      const form = new FormData();
      if (representative[0]) form.append("representative_image", representative[0]);
      const result = await api.post(`/admin/bot/drafts/${selectedId}/approve`, { form });
      notice = result.saved
        ? `"${result.page_title}" 문서를 위키에 등록했습니다.`
        : "위키 로그인 세션이 없어 저장하지 못했습니다. 위키에 로그인한 뒤 다시 승인하세요.";
    });

  const reject = (reason = "운영자 거절") =>
    run("reject", () => api.post(`/admin/bot/drafts/${selectedId}/reject`, { json: { reason } }));

  const recollect = () => run("recollect", () => api.post(`/admin/bot/drafts/${selectedId}/recollect`));

  function rejectAll() {
    if (!confirmRejectAll) {
      confirmRejectAll = true;
      return;
    }
    confirmRejectAll = false;
    run("reject-all", async () => {
      const result = await api.post("/admin/bot/drafts/reject-all", { json: { reason: "전체 삭제" } });
      notice = `초안 ${result.rejected}건을 거절했습니다.`;
    });
  }

  const setBulkMode = (enabled) =>
    run(enabled ? "start" : "stop", async () => {
      await api.post(enabled ? "/admin/bot/start" : "/admin/bot/stop");
      await loadStatus();
    }, { reload: false });

  function isEditable(target) {
    return (
      target instanceof HTMLElement &&
      (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) || target.isContentEditable)
    );
  }

  // 선택한 초안을 Delete/Backspace로 바로 거절할 수 있다
  function onKeydown(event) {
    if (event.key !== "Delete" && event.key !== "Backspace") return;
    if (!selectedId || action || isEditable(event.target)) return;
    event.preventDefault();
    reject("키보드 삭제");
  }

  $effect(() => {
    loadAll();
    // 탭이 보일 때만 주기적으로 새로고침한다
    const timer = setInterval(() => {
      if (document.visibilityState === "visible" && !action) {
        loadStatus().catch(() => {});
        loadDrafts().catch(() => {});
      }
    }, REFRESH_INTERVAL_MS);
    return () => clearInterval(timer);
  });
</script>

<svelte:window onkeydown={onKeydown} />

<section class="bot-drafts">
  <div class="bot-drafts-head">
    <p class="lede">봇이 수집한 부품 초안입니다. 승인 전에는 위키에 공개되지 않습니다.</p>
    <div class="bot-run-controls">
      <span class="bot-run-badge" class:running={status?.bulk_mode}>
        {status?.bulk_mode ? "수집 중" : "대기"}
      </span>
      {#if status?.bulk_mode}
        <button class="danger-action" type="button" onclick={() => setBulkMode(false)} disabled={!!action}>
          {action === "stop" ? "중지 중..." : "수집 중지"}
        </button>
      {:else}
        <button class="primary-action" type="button" onclick={() => setBulkMode(true)} disabled={!!action}>
          {action === "start" ? "시작 중..." : "수집 시작"}
        </button>
      {/if}
      <button class="secondary-action" type="button" onclick={loadAll} disabled={loading}>
        {loading ? "불러오는 중..." : "새로고침"}
      </button>
    </div>
  </div>

  {#if error}
    <div class="notice error" role="alert">{error}</div>
  {/if}
  {#if notice}
    <div class="notice info" role="status">{notice}</div>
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
        <button class="danger-action" type="button" onclick={rejectAll} disabled={!drafts.length || !!action}>
          {action === "reject-all" ? "삭제 중..." : confirmRejectAll ? `${drafts.length}건 모두 거절` : "전체 삭제"}
        </button>
      </div>
      {#if !drafts.length}
        <p>검토 대기 중인 봇 초안이 없습니다.</p>
      {:else}
        {#each drafts as draft (draft.draft_id)}
          <button
            type="button"
            class="bot-draft-item"
            class:active={draft.draft_id === selectedId}
            aria-pressed={draft.draft_id === selectedId}
            onclick={() => selectDraft(draft.draft_id)}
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
          <div>
            <dt>출처</dt>
            <dd><a href={detail.source_url} target="_blank" rel="noopener noreferrer">{detail.source_url}</a></dd>
          </div>
          <div><dt>필드 채움</dt><dd>{detail.coverage_pct}%</dd></div>
        </dl>

        <h3>필드</h3>
        <pre class="bot-json">{JSON.stringify(detail.fields, null, 2)}</pre>

        <h3>본문 wikitext</h3>
        <pre class="bot-preview">{detail.body_wikitext || "(본문 없음)"}</pre>

        <FileDropzone bind:files={representative} max={1} label="대표 사진 넣기" addLabel="대표 사진" />
        <p class="bot-rep-hint">선택 사항입니다. 승인 시 틀의 사진 필드에 업로드됩니다.</p>

        <div class="bot-draft-actions">
          <button class="primary-action" type="button" onclick={approve} disabled={!!action}>
            {action === "approve" ? "승인 중..." : "승인 · 위키 등록"}
          </button>
          <button class="secondary-action" type="button" onclick={recollect} disabled={!!action}>
            {action === "recollect" ? "요청 중..." : "재수집"}
          </button>
          <button class="danger-action" type="button" onclick={() => reject()} disabled={!!action}>
            {action === "reject" ? "거절 중..." : "거절"}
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
    border-radius: 0;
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
    border-radius: 0;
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
    border-radius: 0;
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
    border-radius: 0;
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
