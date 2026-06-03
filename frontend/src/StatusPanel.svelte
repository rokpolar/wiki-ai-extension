<script>
  // 작업 진행 상태·로그·실패 시 재시도 버튼을 표시하는 사이드 패널 컴포넌트
  export let status;
  export let onRetry = null;
</script>

<aside class:visible={status.visible} class="status-panel">
  <div class="status-head">
    <div>
      <p class="eyebrow">작업 상태</p>
      <h2>{status.visible ? status.text : "아직 등록된 작업이 없습니다"}</h2>
    </div>
    <span class={`status-badge ${status.level}`}>{status.badge}</span>
  </div>
  <div class="progress-track"><span style={`width: ${status.progress}%`}></span></div>

  {#if status.failure}
    <div class="notice error">{status.failure}</div>
    {#if status.queueId && onRetry}
      <button class="primary-action" type="button" on:click={onRetry}>저장된 입력으로 다시 시도</button>
    {/if}
  {/if}

  <div class="log-list">
    {#if status.logs.length}
      {#each status.logs as entry}
        <article class={`log-entry ${entry.level || "info"}`}>
          <strong>{(entry.level || "info").toUpperCase()}{entry.step ? ` · ${entry.step}` : ""}</strong>
          <span>{entry.message || ""}</span>
        </article>
      {/each}
    {:else}
      <article class="log-entry">
        <strong>READY</strong>
        <span>작업을 시작하면 로그가 여기에 표시됩니다.</span>
      </article>
    {/if}
  </div>

  {#if status.result}
    <pre class="result-json">{JSON.stringify(status.result, null, 2)}</pre>
  {/if}

  <div class="result-links">
    {#if status.wikiUrl}
      <a class="primary-link" href={status.wikiUrl} target="_blank" rel="noreferrer">{status.wikiLabel}</a>
    {/if}
    {#if status.sourceUrl}
      <a class="secondary-link" href={status.sourceUrl} target="_blank" rel="noreferrer">디시 원문 보기</a>
    {/if}
  </div>
</aside>
