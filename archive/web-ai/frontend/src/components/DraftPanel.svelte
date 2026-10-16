<script>
  // 서버 임시저장 보관함 — 현재 도구(생성/수정) 종류의 초안만 보여 준다
  import { closeDraftPanel, deleteDraft, drafts } from "../lib/drafts.svelte.js";
  import { formatShortTime } from "../lib/format.js";

  let { kindLabel, onLoad } = $props();

  let pendingDelete = $state("");

  function onKeydown(event) {
    if (event.key === "Escape") closeDraftPanel();
  }

  async function confirmDelete(draftId) {
    if (pendingDelete !== draftId) {
      pendingDelete = draftId;
      return;
    }
    pendingDelete = "";
    await deleteDraft(draftId);
  }
</script>

<svelte:window onkeydown={onKeydown} />

<div class="draft-overlay" role="presentation" onclick={closeDraftPanel}></div>

<div class="draft-panel" role="dialog" aria-modal="true" aria-labelledby="draft-panel-title">
  <header class="draft-panel-head">
    <div>
      <h2 id="draft-panel-title">임시저장함 · {kindLabel}</h2>
      <p>
        계정에 저장된 {kindLabel} 초안입니다. 생성과 수정 초안은 따로 관리되며 다른 기기에서도 불러올 수
        있습니다.
      </p>
    </div>
    <button type="button" class="draft-panel-close" onclick={closeDraftPanel} aria-label="닫기">×</button>
  </header>

  {#if drafts.notice}
    <div class="notice info draft-notice" role="status">{drafts.notice}</div>
  {/if}

  {#if drafts.loading}
    <p class="draft-empty">불러오는 중...</p>
  {:else if !drafts.items.length}
    <p class="draft-empty">저장된 임시저장이 없습니다.</p>
  {:else}
    <ul class="draft-list">
      {#each drafts.items as draft (draft.draft_id)}
        <li class="draft-card">
          <div>
            <strong>{draft.label}</strong>
            <span>{draft.image_count}장 · {formatShortTime(draft.updated_at)}</span>
            {#if draft.page_title}
              <small>{draft.page_title}</small>
            {/if}
          </div>
          <div class="draft-card-actions">
            <button type="button" class="secondary-action" onclick={() => onLoad(draft.draft_id)}>
              불러오기
            </button>
            <button type="button" class="danger-action" onclick={() => confirmDelete(draft.draft_id)}>
              {pendingDelete === draft.draft_id ? "한 번 더 눌러 삭제" : "삭제"}
            </button>
          </div>
        </li>
      {/each}
    </ul>
  {/if}
</div>
