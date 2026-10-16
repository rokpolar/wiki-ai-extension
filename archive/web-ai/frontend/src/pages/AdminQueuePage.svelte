<script>
  // 운영자용 실패 대기열 — 보관된 입력으로 재시도하거나 삭제한다
  import { api, errorText } from "../lib/api.js";
  import { formatTime, queueJobSummary } from "../lib/format.js";
  import { showFailure, task, trackTask } from "../lib/task.svelte.js";

  let jobs = $state([]);
  let loading = $state(false);
  let error = $state("");
  let retryingId = $state("");
  let pendingDelete = $state("");

  async function load() {
    loading = true;
    error = "";
    try {
      jobs = await api.get("/admin/queue/jobs");
    } catch (err) {
      error = errorText(err, "대기열을 불러오지 못했습니다.");
      jobs = [];
    } finally {
      loading = false;
    }
  }

  async function failureReason(data, queueId) {
    if (data.last_error || data.error) return data.last_error || data.error;
    try {
      return (await api.get(`/admin/queue/jobs/${queueId}`)).error || "";
    } catch {
      return "";
    }
  }

  async function retry(job) {
    if (retryingId) return;
    retryingId = job.queue_id;
    error = "";
    Object.assign(task, { visible: true, text: `재시도 중 — ${queueJobSummary(job)}`, badge: "전송", progress: 6 });
    try {
      const { task_id: taskId } = await api.post(`/admin/queue/jobs/${job.queue_id}/retry`);
      trackTask(taskId, {
        failureMessage: "재시도 작업이 실패했습니다.",
        hintDraftSave: false,
        onSuccess: () => {
          retryingId = "";
          load();
        },
        onFailure: async (data) => {
          showFailure((await failureReason(data, job.queue_id)) || "재시도 작업이 실패했습니다.");
          retryingId = "";
          load();
        }
      });
    } catch (err) {
      retryingId = "";
      error = `재시도 오류: ${errorText(err)}`;
      showFailure(error);
    }
  }

  async function remove(queueId) {
    if (pendingDelete !== queueId) {
      pendingDelete = queueId;
      return;
    }
    pendingDelete = "";
    error = "";
    try {
      await api.delete(`/admin/queue/jobs/${queueId}`);
      await load();
    } catch (err) {
      error = `삭제 오류: ${errorText(err)}`;
    }
  }

  $effect(() => {
    load();
  });
</script>

<div class="tool-panel admin-queue">
  <div class="admin-queue-head">
    <p class="lede">사용자에게는 실패 사실만 안내되며, 아래 목록은 운영자만 볼 수 있습니다.</p>
    <button class="secondary-action" type="button" onclick={load} disabled={loading}>
      {loading ? "불러오는 중..." : "새로고침"}
    </button>
  </div>

  {#if error}
    <div class="notice error" role="alert">{error}</div>
  {/if}

  {#if loading && !jobs.length}
    <p>실패한 작업을 불러오는 중...</p>
  {:else if !jobs.length}
    <p>현재 보관 중인 실패 작업이 없습니다.</p>
  {:else}
    <div class="admin-queue-list">
      {#each jobs as job (job.queue_id)}
        <article class="admin-queue-card">
          <header>
            <strong>{job.job_type}</strong>
            <span>{job.username || "알 수 없음"}</span>
            <time datetime={job.created_at ? new Date(job.created_at * 1000).toISOString() : undefined}>
              {formatTime(job.created_at)}
            </time>
          </header>
          <p>{queueJobSummary(job)}</p>
          {#if job.error}
            <pre class="admin-queue-error">{job.error}</pre>
          {/if}
          <div class="admin-queue-actions">
            <button class="primary-action" type="button" onclick={() => retry(job)} disabled={!!retryingId}>
              {retryingId === job.queue_id ? "재시도 중..." : "다시 시도"}
            </button>
            <button class="danger-action" type="button" onclick={() => remove(job.queue_id)}>
              {pendingDelete === job.queue_id ? "한 번 더 눌러 삭제" : "삭제"}
            </button>
          </div>
        </article>
      {/each}
    </div>
  {/if}
</div>
