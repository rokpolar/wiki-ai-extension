<script>
  // 작업 진행 상태와 결과 링크를 보여 주는 패널
  import { task } from "../lib/task.svelte.js";
</script>

<aside class:visible={task.visible} class="status-panel" aria-live="polite">
  <div class="status-head">
    <div class="status-head-main">
      <p class="eyebrow">작업 상태</p>
      <h2>{task.visible ? task.text : "아직 등록된 작업이 없습니다"}</h2>
    </div>
    <span class={`status-badge ${task.level}`}>{task.badge}</span>
  </div>
  <div
    class="progress-track"
    role="progressbar"
    aria-valuemin="0"
    aria-valuemax="100"
    aria-valuenow={task.progress}
    aria-label="작업 진행률"
  >
    <span style:width={`${task.progress}%`}></span>
  </div>

  {#if task.failure}
    <div class="notice error">{task.failure}</div>
  {/if}

  {#if task.wikiUrl || task.sourceUrl}
    <div class="result-links">
      {#if task.wikiUrl}
        <a class="primary-link" href={task.wikiUrl} target="_blank" rel="noreferrer">{task.wikiLabel}</a>
      {/if}
      {#if task.sourceUrl}
        <a class="secondary-link" href={task.sourceUrl} target="_blank" rel="noreferrer">디시 원문 보기</a>
      {/if}
    </div>
  {/if}
</aside>
