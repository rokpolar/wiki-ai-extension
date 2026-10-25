<script>
  import { onMount } from "svelte";
  import { api, appUrl } from "../lib/api.js";
  import { registerNavigationGuard } from "../lib/router.svelte.js";
  import { session } from "../lib/session.svelte.js";
  import { createDraftWorkspace } from "../lib/mcpDrafts.svelte.js";
  const workspace = createDraftWorkspace({ api, appUrl,
    getOwner: () => session.user?.username,
    initialDraftId: new URLSearchParams(window.location.search).get("draft_id") || "",
    replaceUrl: (url) => history.replaceState(history.state, "", url) });
  const { loadList, load, nextPage, previousPage, formatDate, command, decide, revalidate, copyText } = workspace;
  let categories = $state([]);
  let categoryError = $state("");
  let leaveChoice = $state(null);
  let leaveBusy = $state(false);
  function focusDialog(node) {
    const previous = document.activeElement;
    node.showModal();
    node.querySelector("button")?.focus();
    const cancel = (event) => { event.preventDefault(); resolveLeave("stay"); };
    node.addEventListener("cancel", cancel);
    return { destroy() { node.removeEventListener("cancel", cancel); node.close(); previous?.focus?.(); } };
  }
  async function loadCategories() {
    try { categories = (await api.get("/mcp-drafts/metadata")).categories; categoryError = ""; }
    catch { categoryError = "부품 목록을 불러오지 못했습니다. 다시 시도하세요."; }
  }
  async function resolveLeave(action) {
    if (leaveBusy || !leaveChoice) return;
    leaveBusy = true;
    if (action === "save") { await workspace.saveEdits(); if (workspace.dirty) { leaveBusy = false; return; } }
    const resolve = leaveChoice;
    leaveChoice = null; leaveBusy = false;
    resolve(action !== "stay");
  }
  onMount(() => {
    const removeGuard = registerNavigationGuard(() => !workspace.dirty || new Promise((resolve) => { leaveChoice = resolve; }));
    loadCategories();
    loadList(); if (workspace.draftId) load();
    const protectEdits = (event) => { if (workspace.dirty) { event.preventDefault(); event.returnValue = ""; } };
    window.addEventListener("beforeunload", protectEdits);
    return () => { removeGuard(); if (leaveChoice) leaveChoice(false); window.removeEventListener("beforeunload", protectEdits); workspace.dispose(); };
  });
</script>

{#if leaveChoice}
  <div class="navigation-scrim">
    <dialog class="navigation-dialog" use:focusDialog aria-labelledby="leave-title">
      <h2 id="leave-title">저장하지 않은 수정 내용이 있습니다</h2>
      <p>초안을 저장한 뒤 이동하거나 변경 내용을 버릴 수 있습니다.</p>
      {#if session.expired}<p>세션이 만료되어 저장할 수 없습니다. 수정 내용을 복사하거나 계속 편집한 뒤 다시 로그인할 수 있습니다.</p><button onclick={() => copyText(workspace.editorText)}>수정 내용 복사</button>{/if}
      {#if workspace.failure}<p role="alert">{workspace.failure}</p>{/if}
      <button disabled={leaveBusy || session.expired} onclick={() => resolveLeave("save")}>초안 저장 후 이동</button>
      <button disabled={leaveBusy} onclick={() => resolveLeave("discard")}>버리고 이동</button>
      <button disabled={leaveBusy} onclick={() => resolveLeave("stay")}>계속 편집</button>
    </dialog>
  </div>
{/if}
<div class="mcp-drafts">
  {#if categoryError}<p role="alert">{categoryError} <button onclick={loadCategories}>다시 시도</button></p>{/if}
  <p>연결 계정: {session.user?.username} · 기존 비공개 초안과 공용 위키 초안의 검증 기록입니다.</p>
  <p>기존 작성 폼의 임시저장과 별개인 MCP 문서 초안입니다. 검토 완료는 공개 게시 완료가 아닙니다.</p>
  <section>
    <h2>내 MCP 초안 목록</h2>
    <form class="filters" onsubmit={(event) => { event.preventDefault(); loadList("", true); }}>
      <label>제목 검색<input bind:value={workspace.filters.title} placeholder="Meshlicious" /></label>
      <label>상태<select bind:value={workspace.filters.status}><option value="">전체</option>{#each ["drafted", "validated", "preview_verified", "approval_required", "awaiting_approval", "approval_unavailable", "approval_rejected", "publishing", "published", "stale", "failed"] as value}<option value={value}>{value}</option>{/each}</select></label>
      <label>카테고리<select bind:value={workspace.filters.category}><option value="">전체</option>{#each categories as category}<option value={category.id}>{category.label}</option>{/each}</select></label>
      <label>문서 유형<select bind:value={workspace.filters.mode}><option value="">전체</option><option value="new">신규</option><option value="edit">수정</option></select></label>
      <label>공개 게시<select bind:value={workspace.filters.completed}><option value="">전체</option><option value="true">게시 완료</option><option value="false">미게시</option></select></label>
      <label>정렬<select bind:value={workspace.filters.sort}><option value="updated_desc">최근 수정</option><option value="updated_asc">오래된 수정</option><option value="created_desc">최근 생성</option><option value="created_asc">오래된 생성</option><option value="title_asc">제목 오름차순</option><option value="title_desc">제목 내림차순</option></select></label>
      <label>생성일 시작 (UTC)<input type="date" bind:value={workspace.filters.created_after} /></label>
      <label>생성일 종료 (UTC)<input type="datetime-local" bind:value={workspace.filters.created_before} /></label>
      <label>수정일 시작 (UTC)<input type="date" bind:value={workspace.filters.updated_after} /></label>
      <label>수정일 종료 (UTC)<input type="datetime-local" bind:value={workspace.filters.updated_before} /></label>
      <button disabled={workspace.listBusy}>조회·새로고침</button>
    </form>
    {#if workspace.listFailure}<p class="notice error" role="alert">{workspace.listFailure}</p>{/if}
    {#if workspace.listBusy}<p role="status">목록 조회 중...</p>{/if}
    {#if workspace.listing}
      <div class="table-wrap"><table>
        <thead><tr><th>문서 / Draft</th><th>상태</th><th>검토·게시</th><th>승인·충돌</th><th>수정 시각</th></tr></thead>
        <tbody>{#each workspace.listing.drafts as item (item.draft_id)}<tr>
          <td><button class="secondary-action" disabled={workspace.busy || workspace.dirty} onclick={() => load(item.draft_id)}>{item.page_title}</button><small>{item.draft_id} · {item.mode} · {item.category || "미분류"}</small></td>
          <td>{item.status}</td><td>{item.completed ? `공개 게시 revision ${item.published_revision_id}` : item.review_completed ? "비공개 검토 완료" : "미게시·검토 중"}</td>
          <td>{item.approval_status}<br />{item.stale === null ? "위키 상태 미확인" : item.stale ? item.stale_reason : "충돌 없음"}</td>
          <td>{formatDate(item.updated_at)}</td>
        </tr>{/each}</tbody>
      </table></div>
      {#if !workspace.listing.drafts.length}<p>조건에 맞는 초안이 없습니다.</p>{/if}
      <div class="actions"><button class="secondary-action" disabled={workspace.listBusy || !workspace.previousCursors.length} onclick={previousPage}>이전</button><span>{workspace.previousCursors.length + 1} 페이지 · 최대 20건</span><button class="secondary-action" disabled={workspace.listBusy || !workspace.listing.next_cursor} onclick={nextPage}>다음</button></div>
    {/if}
  </section>
  <form onsubmit={(event) => { event.preventDefault(); load(); }} class="lookup">
    <label for="mcp-draft-id">Draft ID</label>
    <input id="mcp-draft-id" bind:value={workspace.draftId} required placeholder="drf_…" />
    <button disabled={workspace.busy || workspace.dirty}>초안 불러오기</button>
  </form>
  {#if workspace.failure}<div class="notice error" role="alert">{workspace.failure}</div>{/if}
  {#if workspace.notice}<div class="notice info" role="status">{workspace.notice}</div>{/if}
  {#if workspace.busy}<p role="status">처리 중...</p>{/if}
  {#if workspace.draft}
    <section>
      <h2>{workspace.draft.page_title}</h2>
      {#if workspace.draft.native_draft}
        <p>공개 공용 초안 · <a href={workspace.draft.native_draft.url} target="_blank" rel="noreferrer">위키에서 보기·편집·이력 확인</a> · revision {workspace.draft.native_draft.revision_id}</p>
      {:else}<p>기존 비공개 초안</p>{/if}
      <p>{workspace.draft.mode === "new" ? "신규 문서" : "기존 문서 수정"} · 상태: {workspace.draft.status} · 승인: {workspace.draft.approval.status}</p>
      <p>정책 {workspace.draft.policy_version} · 스키마 {workspace.draft.schema_version} · 기준 revision {workspace.draft.base_revision_id ?? "없음"}</p>
      <p class="hash">Draft {workspace.draft.draft_id}<br />내용 hash {workspace.draft.content_hash}<br />Record hash {workspace.draft.record_hash || "연결 없음"}</p>
      {#if workspace.readiness.error_code}<div class="notice error">{workspace.readiness.error_code}{workspace.readiness.stale_reason ? `: ${workspace.readiness.stale_reason}` : ""}<br />다음 단계: {workspace.readiness.next_action}</div>{/if}
      {#if !workspace.draft.native_draft}
      {#if workspace.readiness.automatic_edit_publication}<p>자동 수정이 허용된 계정의 기존 제품 문서입니다. 검증을 통과하면 개별 승인 없이 게시할 수 있습니다.</p>{:else}<p>‘문서 승인’은 승인 기록만 저장합니다. ‘승인된 초안 게시’를 눌러야 위키에 저장합니다.</p>{/if}
      {/if}
      {#if workspace.recordChoices.length && (!workspace.draft.record_hash || workspace.selectedRecord?.record_hash !== workspace.draft.record_hash)}
        <details><summary>기존 Record 비교·명시적 연결</summary>
          <p>제목 후보만으로 같은 제품이라고 판단하지 않습니다. 원문 인포박스와 제조사·모델·리비전·출처를 직접 비교한 뒤 선택하세요. 승인과는 별개입니다.</p>
          <label>비교할 Record<select bind:value={workspace.selectedRecordId} onchange={() => { workspace.recordCompared = false; }}><option value="">선택하지 않음</option>{#each workspace.recordChoices as candidate}<option value={candidate.product_id}>{candidate.product_id}</option>{/each}</select></label>
          <pre>{JSON.stringify({ infobox: workspace.draft.infobox_original, record: workspace.selectedRecord }, null, 2)}</pre>
          <label><input type="checkbox" bind:checked={workspace.recordCompared} disabled={!workspace.selectedRecord} /> 이 Record의 제품 동일성과 내용을 비교했습니다. 선택한 hash로 새 검증 버전에 연결합니다.</label>
          <p>확인 후 ‘최신 정책으로 재검증’을 누르세요. 내용·Record가 바뀌면 최신 버전과 다시 비교합니다. 별도 검토 설명은 필요하지 않습니다.</p>
        </details>
      {/if}
      {#if workspace.draft.publication_attempt?.error_code}<p>게시 시도: {workspace.draft.publication_attempt.status} · {workspace.draft.publication_attempt.error_code}. ‘게시 확인·재시도’는 먼저 실제 게시 이력을 확인합니다.</p>{/if}
      {#if workspace.draft.publication?.revision_id}<p><a href={workspace.draft.page_url} target="_blank" rel="noreferrer">게시된 문서 보기</a> · revision {workspace.draft.publication.revision_id}</p>{/if}
      {#if !workspace.draft.native_draft}<p><a href={workspace.draft.edit_url} target="_blank" rel="noreferrer">MediaWiki 편집 화면 열기</a> · 원문을 복사해 직접 검토·게시할 수 있습니다.</p>{/if}
    </section>
    {#if !workspace.draft.native_draft}
    <section class="review-workspace" aria-label="초안 미리보기와 수정">
      <div class="review-heading"><div><h2>위키 화면으로 검토·수정</h2>
        <p>실제 SFFWiki의 틀·스타일로 렌더링합니다. 미리보기와 초안 저장은 위키에 게시하지 않습니다.</p></div>
        <a href={workspace.draft.page_url} target="_blank" rel="noreferrer">현재 위키 문서 보기 ↗</a>
      </div>
      <div class="review-toolbar">
        <button class="secondary-action" disabled={workspace.busy || workspace.renderBusy || !workspace.editorText.trim()} onclick={() => workspace.refreshPreview()}>미리보기 갱신</button>
        <button disabled={workspace.busy || !workspace.editable || !workspace.dirty || !workspace.editorText.trim()} onclick={workspace.saveEdits}>수정 내용 새 버전으로 저장</button>
        <button class="secondary-action" disabled={workspace.busy || !workspace.dirty} onclick={workspace.discardEdits}>수정 취소</button>
        <button class="secondary-action" onclick={copyText}>원문 복사</button>
      </div>
      {#if workspace.dirty}<p class="notice info" role="status">저장하지 않은 수정 내용이 있습니다. 새 버전으로 저장한 뒤 승인·게시할 수 있습니다.</p>{/if}
      {#if workspace.renderFailure}<p class="notice error" role="alert">{workspace.renderFailure} 원문은 그대로 유지됩니다. 미리보기를 다시 갱신하세요.</p>{/if}
      <div class="actions review-decisions">
        <button class="secondary-action" disabled={workspace.busy || workspace.dirty || workspace.draft.status === "published"} onclick={revalidate}>최신 정책으로 재검증</button>
        <button disabled={workspace.busy || workspace.dirty || !workspace.readiness.ready || workspace.draft.status === "published"} onclick={() => decide("approve")}>문서 승인</button>
        <button class="secondary-action" disabled={workspace.busy || workspace.dirty || !workspace.readiness.ready || workspace.draft.status === "published"} onclick={() => decide("reject")}>승인 거절</button>
        <button disabled={workspace.busy || workspace.dirty || !workspace.readiness.ready || (workspace.readiness.approval_required && !workspace.draft.publication_attempt) || workspace.draft.status === "published"} onclick={() => command("publish", { content_hash: workspace.draft.content_hash })}>{workspace.draft.publication_attempt ? "게시 확인·재시도" : "승인된 초안 게시"}</button>
      </div>
      <div class="review-grid">
        <div class="source-pane">
          <label for="draft-wikitext">위키텍스트 수정{workspace.editable ? "" : " (읽기 전용)"}</label>
          <textarea id="draft-wikitext" bind:value={workspace.editorText} readonly={!workspace.editable || workspace.busy} rows="28" spellcheck="false" aria-label="비공개 초안 전체 위키텍스트"></textarea>
        </div>
        <div class="preview-pane">
          <div class="preview-status" aria-live="polite">{workspace.renderBusy ? "위키 미리보기 생성 중…" : workspace.previewCurrent ? workspace.dirty ? "수정 내용 미리보기 · 미저장" : "저장된 초안 미리보기" : "미리보기 갱신이 필요합니다"}</div>
          {#if workspace.rendered}
            <iframe title="SFFWiki 비공개 초안 미리보기" srcdoc={workspace.rendered} sandbox="allow-popups allow-popups-to-escape-sandbox" referrerpolicy="no-referrer"></iframe>
          {:else}<div class="preview-empty">{workspace.renderBusy ? "위키의 인포박스·이미지·각주를 불러오고 있습니다." : "미리보기 갱신을 눌러 위키 화면을 확인하세요."}</div>{/if}
          <p class="preview-note">미리보기에서는 위키의 스크립트 기능을 실행하지 않습니다. 링크는 새 탭에서 열립니다.</p>
        </div>
      </div>
    </section>
    {:else}
      <section><h2>공용 초안 검토</h2><p><a href={workspace.draft.native_draft.url} target="_blank" rel="noreferrer">MediaWiki에서 초안과 변경 이력을 확인하세요.</a> 게시 실행은 MCP에서 검증한 revision을 사용합니다.</p><button class="secondary-action" disabled={workspace.busy || workspace.draft.status === "published"} onclick={revalidate}>최신 초안 revision 재검증</button></section>
    {/if}
    <section><h2>검증 기록</h2><p>기존 검증·승인 기록은 보존합니다. 공용 초안의 편집 이력은 위키에서 확인할 수 있습니다.</p>
      <ul>{#each workspace.draft.versions as version (version.draft_id)}<li><button class="secondary-action" disabled={workspace.busy || workspace.dirty || version.draft_id === workspace.draft.draft_id} onclick={() => load(version.draft_id)}>{version.draft_id}</button> · {version.status} · 정책 {version.policy_version} · {formatDate(version.updated_at)}{version.parent_draft_id ? ` · 이전 ${version.parent_draft_id}` : " · 최초 버전"}</li>{/each}</ul>
    </section>
    {#if !workspace.draft.native_draft}<section><h2>현재 위키와 Diff</h2>{#if !workspace.previewCurrent && workspace.dirty}<p>마지막 미리보기 기준입니다. 수정 후 미리보기를 갱신하세요.</p>{/if}<pre>{workspace.preview?.diff || "차이가 없거나 Diff를 조회하지 못했습니다."}</pre></section>{/if}
    <details><summary>검증·Record·출처 정보</summary><pre>{JSON.stringify({ validation: workspace.draft.validation, readiness: workspace.readiness, record: workspace.draft.product_record, sources: workspace.draft.sources, completion: workspace.draft.completion }, null, 2)}</pre></details>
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
  .review-heading { display: flex; justify-content: space-between; gap: 1rem; flex-wrap: wrap; }
  .review-heading p { margin-bottom: .4rem; }
  .review-toolbar { display: flex; flex-wrap: wrap; gap: .6rem; margin: 1rem 0; }
  .review-decisions { position: sticky; top: var(--wiki-header-height, 0px); z-index: 2; background: var(--ws-bg, var(--surface)); padding: .6rem 0; border-bottom: 1px solid var(--ws-line, var(--line)); }
  .review-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.3fr); gap: 1rem; }
  .source-pane, .preview-pane { min-width: 0; }
  .source-pane label, .preview-status { display: block; font-weight: 600; min-height: 1.7rem; }
  .source-pane textarea { margin-top: 0; height: 68vh; min-height: 24rem; resize: vertical; line-height: 1.6; tab-size: 2; }
  iframe { display: block; width: 100%; height: 68vh; min-height: 24rem; border: 1px solid #a2a9b1; border-radius: .35rem; background: white; box-sizing: border-box; }
  .preview-empty { min-height: 24rem; display: grid; place-items: center; border: 1px dashed #8888; padding: 1rem; }
  .preview-note { font-size: .85rem; opacity: .8; }
  @media (max-width: 1000px) { .review-grid { grid-template-columns: minmax(0, 1fr); } .source-pane textarea { height: 22rem; min-height: 12rem; } }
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
