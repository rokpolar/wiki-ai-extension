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
  let listing = $state(null);
  let listBusy = $state(false);
  let listFailure = $state("");
  let filters = $state({ status: "", category: "", title: "", mode: "", completed: "", sort: "updated_desc",
    created_after: "", created_before: "", updated_after: "", updated_before: "" });
  let cursor = $state("");
  let appliedFilters = $state(null);
  let previousCursors = $state([]);
  let selectedRecordId = $state("");
  let recordCompared = $state(false);
  const readiness = $derived(draft?.publish_readiness);
  const recordChoices = $derived(draft?.product_record ? [draft.product_record] : draft?.record_candidates || []);
  const selectedRecord = $derived(recordChoices.find((item) => item.product_id === selectedRecordId));

  async function loadList(next = "", reset = false) {
    listBusy = true;
    listFailure = "";
    if (reset) previousCursors = [];
    if (reset || !appliedFilters) appliedFilters = { ...filters };
    try {
      listing = await api.get("/mcp-drafts", { query: { ...appliedFilters, cursor: next, limit: 20 } });
      cursor = next;
    } catch (error) { listFailure = errorText(error); }
    finally { listBusy = false; }
  }

  function nextPage() {
    previousCursors = [...previousCursors, cursor];
    return loadList(listing.next_cursor);
  }

  function previousPage() {
    const prev = previousCursors.at(-1) || "";
    previousCursors = previousCursors.slice(0, -1);
    return loadList(prev);
  }

  function formatDate(stamp) { return new Date(stamp * 1000).toLocaleString("ko-KR"); }

  async function load(id = draftId) {
    busy = true;
    failure = "";
    draft = null;
    preview = null;
    selectedRecordId = "";
    recordCompared = false;
    try {
      draft = await api.get(`/mcp-drafts/${encodeURIComponent(id.trim())}`);
      draftId = draft.draft_id;
      selectedRecordId = draft.product_record?.product_id || "";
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
      await loadList("", true);
    } catch (error) { failure = errorText(error); }
    finally { busy = false; }
  }

  function decide(decision) {
    return command("approval", { content_hash: draft.content_hash, decision,
      approval_request_id: draft.approval_request_id || "" });
  }

  function revalidate() {
    return command("revalidate", {
      expected_content_hash: draft.content_hash,
      idempotency_key: `web:${draft.draft_id}:${draft.content_hash}:${readiness.current_policy_version}:${recordCompared ? selectedRecord?.record_hash || "" : draft.record_hash || ""}`,
      ...(recordCompared && selectedRecord ? { product_id: selectedRecord.product_id, record_hash: selectedRecord.record_hash } : {})
    });
  }

  async function copyText() {
    try { await navigator.clipboard.writeText(draft.wikitext); notice = "전체 위키텍스트를 복사했습니다."; }
    catch { failure = "복사하지 못했습니다. 원문을 직접 선택해 복사하세요."; }
  }

  onMount(() => { loadList(); if (draftId) load(); });
</script>

<div class="mcp-drafts">
  <p>연결 계정: {session.user?.username} · 이 화면의 초안은 비공개입니다.</p>
  <p>기존 작성 폼의 임시저장과 별개인 MCP 문서 초안입니다. 검토 완료는 공개 게시 완료가 아닙니다.</p>
  <section>
    <h2>내 MCP 초안 목록</h2>
    <form class="filters" onsubmit={(event) => { event.preventDefault(); loadList("", true); }}>
      <label>제목 검색<input bind:value={filters.title} placeholder="Meshlicious" /></label>
      <label>상태<select bind:value={filters.status}><option value="">전체</option>{#each ["drafted", "validated", "preview_verified", "approval_required", "awaiting_approval", "approval_unavailable", "approval_rejected", "publishing", "published", "stale", "failed"] as value}<option value={value}>{value}</option>{/each}</select></label>
      <label>카테고리<select bind:value={filters.category}><option value="">전체</option>{#each ["case", "motherboard", "cpu_cooler", "gpu", "fan", "psu"] as value}<option value={value}>{value}</option>{/each}</select></label>
      <label>문서 유형<select bind:value={filters.mode}><option value="">전체</option><option value="new">신규</option><option value="edit">수정</option></select></label>
      <label>공개 게시<select bind:value={filters.completed}><option value="">전체</option><option value="true">게시 완료</option><option value="false">미게시</option></select></label>
      <label>정렬<select bind:value={filters.sort}><option value="updated_desc">최근 수정</option><option value="updated_asc">오래된 수정</option><option value="created_desc">최근 생성</option><option value="created_asc">오래된 생성</option><option value="title_asc">제목 오름차순</option><option value="title_desc">제목 내림차순</option></select></label>
      <label>생성일 시작 (UTC)<input type="date" bind:value={filters.created_after} /></label>
      <label>생성일 종료 (UTC)<input type="datetime-local" bind:value={filters.created_before} /></label>
      <label>수정일 시작 (UTC)<input type="date" bind:value={filters.updated_after} /></label>
      <label>수정일 종료 (UTC)<input type="datetime-local" bind:value={filters.updated_before} /></label>
      <button disabled={listBusy}>조회·새로고침</button>
    </form>
    {#if listFailure}<p class="notice error" role="alert">{listFailure}</p>{/if}
    {#if listBusy}<p role="status">목록 조회 중...</p>{/if}
    {#if listing}
      <div class="table-wrap"><table>
        <thead><tr><th>문서 / Draft</th><th>상태</th><th>검토·게시</th><th>승인·충돌</th><th>수정 시각</th></tr></thead>
        <tbody>{#each listing.drafts as item (item.draft_id)}<tr>
          <td><button class="secondary-action" disabled={busy} onclick={() => load(item.draft_id)}>{item.page_title}</button><small>{item.draft_id} · {item.mode} · {item.category || "미분류"}</small></td>
          <td>{item.status}</td><td>{item.completed ? `공개 게시 revision ${item.published_revision_id}` : item.review_completed ? "비공개 검토 완료" : "미게시·검토 중"}</td>
          <td>{item.approval_status}<br />{item.stale === null ? "위키 상태 미확인" : item.stale ? item.stale_reason : "충돌 없음"}</td>
          <td>{formatDate(item.updated_at)}</td>
        </tr>{/each}</tbody>
      </table></div>
      {#if !listing.drafts.length}<p>조건에 맞는 초안이 없습니다.</p>{/if}
      <div class="actions"><button class="secondary-action" disabled={listBusy || !previousCursors.length} onclick={previousPage}>이전</button><span>{previousCursors.length + 1} 페이지 · 최대 20건</span><button class="secondary-action" disabled={listBusy || !listing.next_cursor} onclick={nextPage}>다음</button></div>
    {/if}
  </section>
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
        <button class="secondary-action" disabled={busy || draft.status === "published"} onclick={revalidate}>최신 정책으로 재검증</button>
        <button disabled={busy || !readiness.ready || draft.status === "published"} onclick={() => decide("approve")}>문서 승인</button>
        <button class="secondary-action" disabled={busy || !readiness.ready || draft.status === "published"} onclick={() => decide("reject")}>승인 거절</button>
        <button disabled={busy || !readiness.ready || (readiness.approval_required && !draft.publication_attempt) || draft.status === "published"} onclick={() => command("publish", { content_hash: draft.content_hash })}>{draft.publication_attempt ? "게시 확인·재시도" : "승인된 초안 게시"}</button>
      </div>
      <p>‘문서 승인’은 승인 기록만 저장합니다. ‘승인된 초안 게시’를 눌러야 위키에 저장합니다.</p>
      {#if recordChoices.length && (!draft.record_hash || selectedRecord?.record_hash !== draft.record_hash)}
        <details><summary>기존 Record 비교·명시적 연결</summary>
          <p>제목 후보만으로 같은 제품이라고 판단하지 않습니다. 원문 인포박스와 제조사·모델·리비전·출처를 직접 비교한 뒤 선택하세요. 승인과는 별개입니다.</p>
          <label>비교할 Record<select bind:value={selectedRecordId} onchange={() => { recordCompared = false; }}><option value="">선택하지 않음</option>{#each recordChoices as candidate}<option value={candidate.product_id}>{candidate.product_id}</option>{/each}</select></label>
          <pre>{JSON.stringify({ infobox: draft.infobox_original, record: selectedRecord }, null, 2)}</pre>
          <label><input type="checkbox" bind:checked={recordCompared} disabled={!selectedRecord} /> 이 Record의 제품 동일성과 내용을 비교했습니다. 선택한 hash로 새 검증 버전에 연결합니다.</label>
          <p>확인 후 ‘최신 정책으로 재검증’을 누르세요. 내용·Record가 바뀌면 새 검토 증거가 필요할 수 있습니다.</p>
        </details>
      {/if}
      {#if draft.publication_attempt?.error_code}<p>게시 시도: {draft.publication_attempt.status} · {draft.publication_attempt.error_code}. ‘게시 확인·재시도’는 먼저 실제 게시 이력을 확인합니다.</p>{/if}
      {#if draft.publication?.revision_id}<p><a href={draft.page_url} target="_blank" rel="noreferrer">게시된 문서 보기</a> · revision {draft.publication.revision_id}</p>{/if}
      <p><a href={draft.edit_url} target="_blank" rel="noreferrer">MediaWiki 편집 화면 열기</a> · 원문을 복사해 직접 검토·게시할 수 있습니다.</p>
    </section>
    <section><h2>버전 이력</h2><p>이전 초안은 삭제하거나 병합하지 않습니다. 각 버전의 승인은 별개입니다.</p>
      <ul>{#each draft.versions as version (version.draft_id)}<li><button class="secondary-action" disabled={busy || version.draft_id === draft.draft_id} onclick={() => load(version.draft_id)}>{version.draft_id}</button> · {version.status} · 정책 {version.policy_version} · {formatDate(version.updated_at)}{version.parent_draft_id ? ` · 이전 ${version.parent_draft_id}` : " · 최초 버전"}</li>{/each}</ul>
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
  .mcp-drafts { display: grid; grid-template-columns: minmax(0, 1fr); gap: 1rem; width: 100%; min-width: 0; color: var(--ws-fg, var(--text)); }
  .mcp-drafts p { overflow-wrap: anywhere; }
  .lookup { display: flex; gap: .6rem; flex-wrap: wrap; align-items: center; }
  .lookup input { flex: 1; min-width: 14rem; }
  section { min-width: 0; padding: 1rem; border: 1px solid var(--ws-line, var(--line)); border-radius: .7rem; }
  h2 { margin-top: 0; color: inherit; }
  .actions { display: flex; gap: .6rem; flex-wrap: wrap; margin: 1rem 0; }
  .hash { overflow-wrap: anywhere; font: .85rem monospace; }
  .filters { display: flex; gap: .7rem; flex-wrap: wrap; align-items: end; }
  .filters label { display: grid; gap: .3rem; flex: 1 1 12rem; min-width: 0; max-width: 100%; }
  .filters input, .filters select { min-width: 0; box-sizing: border-box; }
  .table-wrap { overflow: auto; width: 100%; min-width: 0; }
  table { width: 100%; border-collapse: collapse; text-align: left; }
  th, td { padding: .65rem; border-bottom: 1px solid #8885; }
  td small { display: block; overflow-wrap: anywhere; margin-top: .4rem; }
  ul { padding-left: 1.4rem; }
  li { margin: .5rem 0; overflow-wrap: anywhere; }
  input[type="checkbox"] { width: auto; min-height: 0; }
  textarea { width: 100%; box-sizing: border-box; margin-top: .7rem; font: .85rem monospace; }
  pre { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 40rem; overflow: auto; font-size: .85rem; }
</style>
