<script>
  // 서버 임시저장 보관함 — 현재 도구(생성/수정) 종류의 초안만 보여 준다
  import { formatDraftTime } from "./lib/format.js";

  export let kindLabel;
  export let drafts = [];
  export let notice = "";
  export let loading = false;
  export let onClose;
  export let onLoad;
  export let onDelete;
</script>

<div class="draft-overlay" role="presentation" on:click={onClose}></div>

<section class="draft-panel" aria-label="임시저장함">
  <header class="draft-panel-head">
    <div>
      <h2>임시저장함 · {kindLabel}</h2>
      <p>
        계정에 저장된 {kindLabel} 초안입니다. 생성과 수정 초안은 별개로 관리되며 다른 기기에서도
        불러올 수 있습니다.
      </p>
    </div>
    <button type="button" class="draft-panel-close" on:click={onClose} aria-label="닫기">×</button>
  </header>

  {#if notice}
    <div class="notice info draft-notice">{notice}</div>
  {/if}

  {#if loading}
    <p class="draft-empty">불러오는 중...</p>
  {:else if !drafts.length}
    <p class="draft-empty">저장된 임시저장이 없습니다.</p>
  {:else}
    <ul class="draft-list">
      {#each drafts as draft}
        <li class="draft-card">
          <div>
            <strong>{draft.label}</strong>
            <span>{draft.image_count}장 · {formatDraftTime(draft.updated_at)}</span>
            {#if draft.page_title}
              <small>{draft.page_title}</small>
            {/if}
          </div>
          <div class="draft-card-actions">
            <button type="button" class="secondary-action" on:click={() => onLoad(draft.draft_id)}>
              불러오기
            </button>
            <button type="button" class="danger-action" on:click={() => onDelete(draft.draft_id)}>
              삭제
            </button>
          </div>
        </li>
      {/each}
    </ul>
  {/if}
</section>
