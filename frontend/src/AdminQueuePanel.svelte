<script>
  // 운영자용 실패 대기열 목록 — 보관된 입력으로 재시도하거나 삭제한다
  import { formatQueueTime, queueJobSummary } from "./lib/format.js";

  export let jobs = [];
  export let loading = false;
  export let error = "";
  export let retryingId = "";
  export let onRefresh;
  export let onRetry;
  export let onDelete;
</script>

<div class="tool-panel admin-queue">
  <div class="admin-queue-head">
    <p class="lede">사용자에게는 실패 사실만 안내되며, 아래 목록은 운영자만 볼 수 있습니다.</p>
    <button class="secondary-action" type="button" on:click={onRefresh} disabled={loading}>
      {loading ? "불러오는 중..." : "새로고침"}
    </button>
  </div>

  {#if error}
    <div class="notice error">{error}</div>
  {/if}

  {#if loading}
    <p>실패한 작업을 불러오는 중...</p>
  {:else if !jobs.length}
    <p>현재 보관 중인 실패 작업이 없습니다.</p>
  {:else}
    <div class="admin-queue-list">
      {#each jobs as job}
        <article class="admin-queue-card">
          <header>
            <strong>{job.job_type}</strong>
            <span>{job.username || "알 수 없음"}</span>
            <time datetime="">{formatQueueTime(job.created_at)}</time>
          </header>
          <p>{queueJobSummary(job)}</p>
          {#if job.error}
            <pre class="admin-queue-error">{job.error}</pre>
          {/if}
          <div class="admin-queue-actions">
            <button
              class="primary-action"
              type="button"
              on:click={() => onRetry(job.queue_id)}
              disabled={!!retryingId}
            >
              {retryingId === job.queue_id ? "재시도 중..." : "다시 시도"}
            </button>
            <button class="danger-action" type="button" on:click={() => onDelete(job.queue_id)}>
              삭제
            </button>
          </div>
        </article>
      {/each}
    </div>
  {/if}
</div>
