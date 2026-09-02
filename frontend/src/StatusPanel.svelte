<script>
  // 작업 진행 상태·로그·실패 시 재시도 버튼을 표시하는 사이드 패널 컴포넌트
  export let status;
</script>

<aside class:visible={status.visible} class="status-panel">
  <div class="status-head">
    <div class="status-head-main">
      <p class="eyebrow">작업 상태</p>
      <h2>{status.visible ? status.text : "아직 등록된 작업이 없습니다"}</h2>
    </div>
    <span class={`status-badge ${status.level}`}>{status.badge}</span>
  </div>
  <div class="progress-track"><span style={`width: ${status.progress}%`}></span></div>

  {#if status.failure}
    <div class="notice error">{status.failure}</div>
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
