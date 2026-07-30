<script>
  import { onMount } from "svelte";

  export let aiExtensionUrl = (path) => path;

  const periodOptions = [
    { days: 1, label: "오늘" },
    { days: 7, label: "7일" },
    { days: 30, label: "30일" },
    { days: 90, label: "90일" }
  ];

  let days = 30;
  let loading = false;
  let error = "";

  let stats = null;
  let jobs = [];
  let jobsTotal = 0;
  let logs = [];
  let logsTotal = 0;

  let jobUsername = "";
  let jobType = "";
  let jobStatus = "";
  let logUsername = "";
  let logLevel = "";
  let logStep = "";
  let logSource = "";
  let modelDate = "";

  function periodFromTs(dayCount) {
    const now = Date.now() / 1000;
    return now - dayCount * 24 * 3600;
  }

  function formatTime(ts) {
    if (!ts) return "-";
    return new Date(ts * 1000).toLocaleString("ko-KR");
  }

  function formatLogTs(ts) {
    return ts || "-";
  }

  function maxCalls(daily) {
    if (!daily?.length) return 1;
    return Math.max(1, ...daily.map((d) => d.calls || 0));
  }

  function barHeight(value, max) {
    const pct = max ? (value / max) * 100 : 0;
    return `${Math.max(4, pct)}%`;
  }

  function modelRowsForDate(dateStr) {
    if (!stats?.daily?.length) return [];
    const day = stats.daily.find((d) => d.date === dateStr);
    if (!day?.by_model) return [];
    return Object.entries(day.by_model).sort((a, b) => b[1] - a[1]);
  }

  $: chartMax = maxCalls(stats?.daily || []);
  $: modelRows = modelRowsForDate(modelDate || stats?.today?.date || "");
  $: modelMax = Math.max(1, ...modelRows.map(([, n]) => n));

  async function fetchJson(path) {
    const response = await fetch(aiExtensionUrl(path), { credentials: "include" });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || data.error || "요청에 실패했습니다.");
    }
    return data;
  }

  function buildQuery(base, params) {
    const q = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value !== "" && value !== null && value !== undefined) {
        q.set(key, String(value));
      }
    }
    const qs = q.toString();
    return qs ? `${base}?${qs}` : base;
  }

  async function loadAll() {
    loading = true;
    error = "";
    try {
      const fromTs = periodFromTs(days);
      const [statsData, jobsData, logsData] = await Promise.all([
        fetchJson(buildQuery("/admin/dashboard/stats", { days })),
        fetchJson(
          buildQuery("/admin/dashboard/jobs", {
            from_ts: fromTs,
            username: jobUsername,
            job_type: jobType,
            status: jobStatus,
            limit: 100
          })
        ),
        fetchJson(
          buildQuery("/admin/dashboard/logs", {
            from_ts: fromTs,
            username: logUsername,
            level: logLevel,
            step: logStep,
            source: logSource,
            limit: 100
          })
        )
      ]);
      stats = statsData;
      jobs = jobsData.items || [];
      jobsTotal = jobsData.total || 0;
      logs = logsData.items || [];
      logsTotal = logsData.total || 0;
      if (!modelDate && stats?.today?.date) {
        modelDate = stats.today.date;
      }
    } catch (err) {
      error = err.message;
      stats = null;
      jobs = [];
      logs = [];
    } finally {
      loading = false;
    }
  }

  async function applyJobFilters() {
    loading = true;
    error = "";
    try {
      const data = await fetchJson(
        buildQuery("/admin/dashboard/jobs", {
          from_ts: periodFromTs(days),
          username: jobUsername,
          job_type: jobType,
          status: jobStatus,
          limit: 100
        })
      );
      jobs = data.items || [];
      jobsTotal = data.total || 0;
    } catch (err) {
      error = err.message;
    } finally {
      loading = false;
    }
  }

  async function applyLogFilters() {
    loading = true;
    error = "";
    try {
      const data = await fetchJson(
        buildQuery("/admin/dashboard/logs", {
          from_ts: periodFromTs(days),
          username: logUsername,
          level: logLevel,
          step: logStep,
          source: logSource,
          limit: 100
        })
      );
      logs = data.items || [];
      logsTotal = data.total || 0;
    } catch (err) {
      error = err.message;
    } finally {
      loading = false;
    }
  }

  function jobPageTitle(job) {
    return job.result_page_title || job.page_title || "-";
  }

  onMount(() => {
    loadAll();
  });
</script>

<section class="tool-panel admin-dashboard">
  <div class="admin-dashboard-head">
    <p class="lede">OpenRouter 호출량, 문서 생성 기록, 작업 로그를 조회합니다. (최근 90일 보관)</p>
    <div class="admin-dashboard-controls">
      <div class="period-tabs" role="tablist" aria-label="기간">
        {#each periodOptions as opt}
          <button
            type="button"
            class:active={days === opt.days}
            on:click={() => {
              days = opt.days;
              loadAll();
            }}
          >
            {opt.label}
          </button>
        {/each}
      </div>
      <button class="secondary-action" type="button" on:click={loadAll} disabled={loading}>
        {loading ? "불러오는 중..." : "새로고침"}
      </button>
    </div>
  </div>

  {#if error}
    <div class="notice error">{error}</div>
  {/if}

  <div class="dashboard-grid">
    <section class="dashboard-card">
      <h2>OpenRouter 호출량</h2>
      {#if stats}
        <div class="stat-cards">
          <div class="stat-card">
            <span class="stat-label">오늘 호출</span>
            <strong class="stat-value">{stats.today.calls}</strong>
          </div>
          {#if stats.bot_ingest}
          <div class="stat-card">
            <span class="stat-label">봇 API</span>
            <strong class="stat-value">{stats.bot_ingest.calls_today} / {stats.bot_ingest.daily_limit}</strong>
          </div>
          {/if}
          <div class="stat-card">
            <span class="stat-label">성공</span>
            <strong class="stat-value">{stats.today.success}</strong>
          </div>
          <div class="stat-card">
            <span class="stat-label">오류</span>
            <strong class="stat-value">{stats.today.error}</strong>
          </div>
          <div class="stat-card">
            <span class="stat-label">429</span>
            <strong class="stat-value">{stats.today.rate_limit}</strong>
          </div>
        </div>

        {#if stats.bot_ingest}
        <p class="dashboard-lede">
          <a href={aiExtensionUrl("/admin/bot-drafts")}>봇 수집 초안 검토</a>
          — 검토 대기 {stats.bot_ingest.drafts?.pending_review ?? 0}건
        </p>
        {/if}

        <div class="bar-chart" aria-label="일별 OpenRouter 호출량">
          {#each stats.daily as day}
            <div class="bar-col" title="{day.date}: {day.calls}회">
              <div class="bar-fill" style="height: {barHeight(day.calls, chartMax)}"></div>
              <span class="bar-label">{day.date.slice(5)}</span>
              <span class="bar-count">{day.calls}</span>
            </div>
          {/each}
        </div>
      {:else if loading}
        <p>통계를 불러오는 중...</p>
      {:else}
        <p>표시할 통계가 없습니다.</p>
      {/if}
    </section>

    <section class="dashboard-card">
      <h2>모델별 생성 수</h2>
      {#if stats}
        <label class="dashboard-filter">
          <span>날짜</span>
          <select bind:value={modelDate}>
            {#each stats.daily as day}
              <option value={day.date}>{day.date}</option>
            {/each}
          </select>
        </label>

        {#if modelRows.length}
          <div class="model-bars">
            {#each modelRows as [model, count]}
              <div class="model-row">
                <span class="model-name" title={model}>{model}</span>
                <div class="model-bar-track">
                  <div class="model-bar-fill" style="width: {(count / modelMax) * 100}%"></div>
                </div>
                <span class="model-count">{count}</span>
              </div>
            {/each}
          </div>
        {:else}
          <p>선택한 날짜에 기록된 모델 사용이 없습니다.</p>
        {/if}
      {:else if loading}
        <p>모델 통계를 불러오는 중...</p>
      {/if}
    </section>

    <section class="dashboard-card dashboard-card-wide">
      <h2>문서 생성 기록</h2>
      <form class="dashboard-filters" on:submit|preventDefault={applyJobFilters}>
        <label>
          <span>사용자</span>
          <input bind:value={jobUsername} placeholder="전체" />
        </label>
        <label>
          <span>유형</span>
          <select bind:value={jobType}>
            <option value="">전체</option>
            <option value="generate">generate</option>
            <option value="append">append</option>
            <option value="dcimport">dcimport</option>
          </select>
        </label>
        <label>
          <span>상태</span>
          <select bind:value={jobStatus}>
            <option value="">전체</option>
            <option value="completed">completed</option>
            <option value="failed">failed</option>
            <option value="processing">processing</option>
            <option value="queued">queued</option>
          </select>
        </label>
        <button class="secondary-action" type="submit" disabled={loading}>필터</button>
      </form>
      <p class="dashboard-meta">총 {jobsTotal}건 (최대 100건 표시)</p>
      <div class="dashboard-table-wrap">
        <table class="dashboard-table">
          <thead>
            <tr>
              <th>날짜</th>
              <th>사용자</th>
              <th>유형</th>
              <th>상태</th>
              <th>제목</th>
              <th>모델</th>
            </tr>
          </thead>
          <tbody>
            {#if jobs.length}
              {#each jobs as job}
                <tr>
                  <td data-label="날짜">{formatTime(job.created_at)}</td>
                  <td data-label="사용자">{job.username || "-"}</td>
                  <td data-label="유형">{job.job_type}</td>
                  <td data-label="상태"><span class="status-pill status-{job.status}">{job.status}</span></td>
                  <td data-label="제목">
                    {#if job.result_url}
                      <a href={job.result_url} target="_blank" rel="noopener noreferrer">{jobPageTitle(job)}</a>
                    {:else}
                      {jobPageTitle(job)}
                    {/if}
                  </td>
                  <td data-label="모델" class="model-cell">{(job.models_used || []).join(", ") || "-"}</td>
                </tr>
              {/each}
            {:else}
              <tr><td colspan="6">기록이 없습니다.</td></tr>
            {/if}
          </tbody>
        </table>
      </div>
    </section>

    <section class="dashboard-card dashboard-card-wide">
      <h2>작업 로그</h2>
      <form class="dashboard-filters" on:submit|preventDefault={applyLogFilters}>
        <label>
          <span>사용자</span>
          <input bind:value={logUsername} placeholder="전체" />
        </label>
        <label>
          <span>level</span>
          <select bind:value={logLevel}>
            <option value="">전체</option>
            <option value="info">info</option>
            <option value="warn">warn</option>
            <option value="error">error</option>
            <option value="success">success</option>
          </select>
        </label>
        <label>
          <span>step</span>
          <input bind:value={logStep} placeholder="예: ai_extract" />
        </label>
        <label>
          <span>source</span>
          <select bind:value={logSource}>
            <option value="">전체</option>
            <option value="task">task</option>
            <option value="openrouter">openrouter</option>
          </select>
        </label>
        <button class="secondary-action" type="submit" disabled={loading}>필터</button>
      </form>
      <p class="dashboard-meta">총 {logsTotal}건 (최대 100건 표시)</p>
      <div class="dashboard-table-wrap">
        <table class="dashboard-table">
          <thead>
            <tr>
              <th>시각</th>
              <th>level</th>
              <th>step</th>
              <th>source</th>
              <th>사용자</th>
              <th>메시지</th>
            </tr>
          </thead>
          <tbody>
            {#if logs.length}
              {#each logs as entry}
                <tr>
                  <td data-label="시각">{formatLogTs(entry.ts)}</td>
                  <td data-label="level"><span class="level-pill level-{entry.level}">{entry.level}</span></td>
                  <td data-label="step">{entry.step || "-"}</td>
                  <td data-label="source">{entry.source || "-"}</td>
                  <td data-label="사용자">{entry.username || "-"}</td>
                  <td data-label="메시지" class="log-message">{entry.message}</td>
                </tr>
              {/each}
            {:else}
              <tr><td colspan="6">로그가 없습니다.</td></tr>
            {/if}
          </tbody>
        </table>
      </div>
    </section>
  </div>
</section>
