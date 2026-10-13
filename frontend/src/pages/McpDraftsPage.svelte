<script>
  import { onMount } from "svelte";
  import { api, errorText, appUrl } from "../lib/api.js";
  import { session } from "../lib/session.svelte.js";

  let draftId = $state(new URLSearchParams(window.location.search).get("draft_id") || "");
  let draft = $state(null);
  let preview = $state(null);
  let busy = $state(false);
  let notice = $state("");
  let failure = $state("");
  const readiness = $derived(draft?.publish_readiness);

  async function load(id = draftId) {
    busy = true;
    failure = "";
    draft = null;
    preview = null;
    try {
      draft = await api.get(`/mcp-drafts/${encodeURIComponent(id.trim())}`);
      draftId = draft.draft_id;
      history.replaceState(null, "", appUrl(`/mcp-drafts?draft_id=${encodeURIComponent(draftId)}`));
      preview = await api.get(`/mcp-drafts/${encodeURIComponent(draftId)}/preview`);
    } catch (error) {
      failure = errorText(error);
    } finally { busy = false; }
  }

  async function command(action, body) {
    busy = true;
    failure = "";
    notice = "";
    try {
      const { csrf_token } = await api.get("/mcp-drafts/csrf");
      const result = await api.post(`/mcp-drafts/${encodeURIComponent(draft.draft_id)}/${action}`, {
        json: body, headers: { "X-CSRF-Token": csrf_token }
      });
      if (action === "revalidate") {
        notice = result.already ? "현재 초안을 재사용했습니다." : "원문을 보존한 새 검증 버전을 저장했습니다.";
        await load(result.draft_id);
      } else {
        notice = action === "approval"
          ? result.approval_status === "approved" ? "문서 승인을 기록했습니다. 아직 게시하지 않았습니다." : "승인을 거절했습니다. 게시하지 않았습니다."
          : result.published ? `게시를 확인했습니다. revision ${result.revision_id}` : `${result.outcome}: ${result.error_code || result.next_action || "승인이 필요합니다."}`;
        await load(draft.draft_id);
      }
    } catch (error) { failure = errorText(error); }
    finally { busy = false; }
  }

  function decide(decision) {
    return command("approval", { content_hash: draft.content_hash, decision,
      approval_request_id: draft.approval_request_id || "" });
  }

  async function copyText() {
    try { await navigator.clipboard.writeText(draft.wikitext); notice = "전체 위키텍스트를 복사했습니다."; }
    catch { failure = "복사하지 못했습니다. 원문을 직접 선택해 복사하세요."; }
  }

  onMount(() => { if (draftId) load(); });
</script>

<div class="mcp-drafts">
  <p>연결 계정: {session.user?.username} · 이 화면의 초안은 비공개입니다.</p>
  <form onsubmit={(event) => { event.preventDefault(); load(); }} class="lookup">
    <label for="mcp-draft-id">Draft ID</label>
    <input id="mcp-draft-id" bind:value={draftId} required placeholder="drf_…" />
    <button disabled={busy}>초안 불러오기</button>
  </form>
  {#if failure}<div class="notice error" role="alert">{failure}</div>{/if}
  {#if notice}<div class="notice info" role="status">{notice}</div>{/if}
  {#if busy}<p role="status">처리 중...</p>{/if}
  {#if draft}
    <section>
      <h2>{draft.page_title}</h2>
      <p>{draft.mode === "new" ? "신규 문서" : "기존 문서 수정"} · 상태: {draft.status} · 승인: {draft.approval.status}</p>
      <p>정책 {draft.policy_version} · 스키마 {draft.schema_version} · 기준 revision {draft.base_revision_id ?? "없음"}</p>
      <p class="hash">Draft {draft.draft_id}<br />내용 hash {draft.content_hash}<br />Record hash {draft.record_hash || "연결 없음"}</p>
      {#if readiness.error_code}<div class="notice error">{readiness.error_code}{readiness.stale_reason ? `: ${readiness.stale_reason}` : ""}<br />다음 단계: {readiness.next_action}</div>{/if}
      <div class="actions">
        <button class="secondary-action" disabled={busy || draft.status === "published"} onclick={() => command("revalidate", {
          expected_content_hash: draft.content_hash,
          idempotency_key: `web:${draftId}:${draft.content_hash}:${readiness.current_policy_version || "current"}`
        })}>최신 정책으로 재검증</button>
        <button disabled={busy || !readiness.ready || draft.status === "published"} onclick={() => decide("approve")}>문서 승인</button>
        <button class="secondary-action" disabled={busy || !readiness.ready || draft.status === "published"} onclick={() => decide("reject")}>승인 거절</button>
        <button disabled={busy || !readiness.ready || (readiness.approval_required && !draft.publication_attempt) || draft.status === "published"} onclick={() => command("publish", { content_hash: draft.content_hash })}>{draft.publication_attempt ? "게시 확인·재시도" : "승인된 초안 게시"}</button>
      </div>
      <p>‘문서 승인’은 승인 기록만 저장합니다. ‘승인된 초안 게시’를 눌러야 위키에 저장합니다.</p>
      {#if draft.publication?.revision_id}<p><a href={draft.page_url} target="_blank" rel="noreferrer">게시된 문서 보기</a> · revision {draft.publication.revision_id}</p>{/if}
      <p><a href={draft.edit_url} target="_blank" rel="noreferrer">MediaWiki 편집 화면 열기</a> · 원문을 복사해 직접 검토·게시할 수 있습니다.</p>
    </section>
    <section>
      <h2>전체 위키텍스트</h2>
      <button class="secondary-action" onclick={copyText}>원문 복사</button>
      <textarea readonly value={draft.wikitext} rows="18" aria-label="비공개 초안 전체 위키텍스트"></textarea>
    </section>
    <section><h2>현재 위키와 Diff</h2><pre>{preview?.diff || "차이가 없거나 Diff를 조회하지 못했습니다."}</pre></section>
    <details><summary>검증·Record·출처 정보</summary><pre>{JSON.stringify({ validation: draft.validation, readiness, record: draft.product_record, sources: draft.sources, completion: draft.completion }, null, 2)}</pre></details>
  {/if}
</div>

<style>
  .mcp-drafts { display: grid; gap: 1rem; width: 100%; }
  .lookup { display: flex; gap: .6rem; flex-wrap: wrap; align-items: center; }
  .lookup input { flex: 1; min-width: 14rem; }
  section { padding: 1rem; border: 1px solid #8885; border-radius: .7rem; }
  h2 { margin-top: 0; }
  .actions { display: flex; gap: .6rem; flex-wrap: wrap; margin: 1rem 0; }
  .hash { overflow-wrap: anywhere; font: .85rem monospace; }
  textarea { width: 100%; box-sizing: border-box; margin-top: .7rem; font: .85rem monospace; }
  pre { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 40rem; overflow: auto; font-size: .85rem; }
</style>
