<script>
  import { onMount } from "svelte";
  import { api, errorText } from "../lib/api.js";
  import { formatTime } from "../lib/format.js";
  let logs = $state({ items: [], total: 0 });
  let filters = $state({ username: "", level: "", step: "" });
  let offset = $state(0);
  let busy = $state(false);
  let error = $state("");
  let generation = 0;
  let disposed = false;
  async function load(next = 0) {
    const ticket = ++generation;
    busy = true; error = "";
    try {
      const result = await api.get("/admin/dashboard/logs", { query: { ...filters, source: "auto_approval", offset: next, limit: 100 } });
      if (!disposed && ticket === generation) { logs = result; offset = next; }
    } catch (e) { if (!disposed && ticket === generation) error = errorText(e); }
    finally { if (!disposed && ticket === generation) busy = false; }
  }
  onMount(() => { load(); return () => { disposed = true; generation++; }; });
</script>
<section>
  <h1>신규 가입 자동 승인 로그</h1>
  <p>기존 승인 처리의 읽기 전용 기록입니다. 이 화면에서 승인하거나 재시도하지 않습니다.</p>
  <form onsubmit={(e) => { e.preventDefault(); load(); }}>
    <label>계정<input bind:value={filters.username} /></label>
    <label>단계<input bind:value={filters.step} /></label>
    <label>수준<select bind:value={filters.level}><option value="">전체</option><option>info</option><option>warning</option><option>error</option></select></label>
    <button disabled={busy}>조회</button>
  </form>
  {#if error}<p role="alert" class="notice error">{error}</p>{/if}
  {#if busy}<p role="status">조회 중...</p>{/if}
  <div class="log-table"><table><thead><tr><th>시각</th><th>계정</th><th>단계</th><th>기록</th></tr></thead><tbody>
    {#each logs.items as item (item.id)}<tr><td>{formatTime(item.ts_unix)}</td><td>{item.username || "-"}</td><td>{item.level} · {item.step}</td><td>{item.message}</td></tr>{/each}
  </tbody></table></div>
  <button disabled={busy || !offset} onclick={() => load(Math.max(0, offset - 100))}>이전</button>
  <button disabled={busy || offset + 100 >= logs.total} onclick={() => load(offset + 100)}>다음</button>
</section>
<style>
  form { display: flex; flex-wrap: wrap; gap: 1rem; align-items: end; }
  label { display: grid; gap: .3rem; }
  .log-table { overflow: auto; }
  table { border-collapse: collapse; width: 100%; }
  th, td { padding: .6rem; border-bottom: 1px solid var(--line); text-align: left; overflow-wrap: anywhere; }
</style>
