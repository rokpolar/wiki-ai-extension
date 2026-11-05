(() => {
  "use strict";
  const $ = selector => document.querySelector(selector);
  const list = $("#job-list"), search = $("#search"), filter = $("#filter");
  let jobs = [], selectedId = null, toastTimer = 0;
  const stateLabels = {
    reported: "보고됨", pending: "미처리", needs_review: "추가 확인",
    claimed: "할당됨", submitted: "전송됨", unknown: "알 수 없음",
  };

  function effectiveStatus(job) {
    if (job.state === "reported") return job.outcome || "reported";
    return job.state;
  }
  function labelFor(job) {
    const status = effectiveStatus(job);
    return {review: "검토 보류", pending: "미처리", needs_review: "추가 확인",
      draft_reported: "초안 보고", published: "게시 완료", done: "완료", blocked: "차단됨",
      empty: "결과 없음", claimed: "할당됨", submitted: "전송됨", reported: "보고됨"}[status]
      || stateLabels[job.state] || status;
  }
  function countStatus(job, status) {
    return effectiveStatus(job) === status;
  }
  function setCount(id, value) { $(id).textContent = String(value); }
  function updateSummary(data) {
    setCount("#count-drafts", jobs.filter(job => countStatus(job, "draft_reported")).length);
    setCount("#count-blocked", jobs.filter(job => countStatus(job, "blocked")).length);
    setCount("#count-review", jobs.filter(job => countStatus(job, "review")).length);
    setCount("#count-pending", jobs.filter(job => countStatus(job, "pending")).length);
    setCount("#count-needs", jobs.filter(job => countStatus(job, "needs_review")).length);
    setCount("#count-done", jobs.filter(job => countStatus(job, "done")).length);
    setCount("#count-published", jobs.filter(job => countStatus(job, "published")).length);
    const pill = $("#runner-state");
    pill.textContent = data.paused ? "일시 정지" : "실행 중";
    pill.className = `state-pill ${data.paused ? "paused" : "running"}`;
    const intent = data.intent_migration_required ? null : data.intent;
    $("#state-path").textContent = `${data.state_path} · ${intent ? `mode=${intent.mode} · account=${intent.account} · wiki=${intent.wiki} · policy=${intent.policy_version || "미확인"} · schema=${intent.schema_version || "미확인"} · prompt=${intent.prompt_version}` : "과거 실행: 모드 미확인 · 명시적 migration 필요"}`;
  }
  function matchesFilter(job, value) {
    if (value === "all") return true;
    if (value === "has-draft") return !!job.draft_id;
    return countStatus(job, value);
  }
  function matchesSearch(job, query) {
    if (!query) return true;
    const text = [job.row, job.category, job.manufacturer, job.product_name, job.model,
      job.seed_id, job.wiki_match_title, job.reason, job.result_reason, job.draft_id].join(" ").toLocaleLowerCase();
    return text.includes(query.toLocaleLowerCase());
  }
  function badge(job) {
    const status = effectiveStatus(job);
    const node = document.createElement("span");
    node.className = `status-badge ${["review", "pending", "needs_review", "draft_reported", "published", "done", "blocked"].includes(status) ? status : ""}`;
    node.textContent = labelFor(job);
    return node;
  }
  function renderList() {
    const filtered = jobs.filter(job => matchesFilter(job, filter.value) && matchesSearch(job, search.value.trim()));
    list.replaceChildren();
    for (const job of filtered) {
      const tr = document.createElement("tr");
      tr.className = `job-row${selectedId === job.job_id ? " selected" : ""}`;
      tr.tabIndex = 0;
      tr.setAttribute("aria-selected", String(selectedId === job.job_id));
      const row = document.createElement("td");
      row.className = "row-number";
      row.textContent = job.row ? String(job.row) : "—";
      const product = document.createElement("td");
      const name = document.createElement("span");
      name.className = "product-name";
      name.textContent = job.product_name || job.model || job.seed_id || "제품명 없음";
      const maker = document.createElement("span");
      maker.className = "product-maker";
      maker.textContent = job.manufacturer || job.category || "";
      product.append(name, maker);
      const state = document.createElement("td");
      state.append(badge(job));
      const draft = document.createElement("td");
      draft.className = job.draft_id ? "draft-mark" : "no-draft";
      draft.textContent = job.draft_id ? "있음" : "—";
      tr.append(row, product, state, draft);
      tr.addEventListener("click", () => selectJob(job));
      tr.addEventListener("keydown", event => {
        if (event.key === "Enter" || event.key === " ") { event.preventDefault(); selectJob(job); }
      });
      list.append(tr);
    }
    $("#empty-state").hidden = filtered.length > 0;
    $("#visible-count").textContent = `${filtered.length}개 표시`;
  }
  function field(label, value) {
    const wrapper = document.createElement("div"); wrapper.className = "detail-field";
    const caption = document.createElement("span"); caption.textContent = label;
    const strong = document.createElement("strong"); strong.textContent = value || "—";
    wrapper.append(caption, strong); return wrapper;
  }
  function section(title, text) {
    if (!text) return null;
    const wrapper = document.createElement("section"); wrapper.className = "detail-section";
    const heading = document.createElement("h4"); heading.textContent = title;
    const content = document.createElement("p"); content.textContent = text;
    wrapper.append(heading, content); return wrapper;
  }
  async function copyText(text, what) {
    if (!text) return;
    try { await navigator.clipboard.writeText(text); showToast(`${what} 복사됨`); }
    catch (_) { showToast("클립보드에 복사하지 못했습니다."); }
  }
  function showToast(text) {
    const node = $("#toast"); node.textContent = text; node.classList.add("show");
    clearTimeout(toastTimer); toastTimer = setTimeout(() => node.classList.remove("show"), 1600);
  }
  function selectJob(job) {
    selectedId = job.job_id;
    renderList();
    const panel = $("#detail"); panel.replaceChildren();
    const head = document.createElement("div"); head.className = "detail-head";
    const heading = document.createElement("div");
    const kicker = document.createElement("div"); kicker.className = "detail-kicker";
    kicker.textContent = job.row ? `SEED ROW ${job.row}` : "RUN ITEM";
    const title = document.createElement("h3"); title.textContent = job.product_name || job.model || "제품명 없음";
    const maker = document.createElement("div"); maker.className = "detail-maker"; maker.textContent = job.manufacturer || "";
    heading.append(kicker, title, maker); head.append(heading, badge(job)); panel.append(head);

    const grid = document.createElement("div"); grid.className = "detail-section detail-grid";
    grid.append(field("처리 상태", labelFor(job)), field("실행 결과", job.outcome || stateLabels[job.state] || job.state),
      field("Draft ID", job.draft_id), field("게시 revision", job.revision_id), field("Item ID", job.item_id),
      field("기존 문서", job.wiki_match_title), field("Seed ID", job.seed_id),
      field("Prompt version", job.prompt_version), field("Prompt SHA-256", job.prompt_sha256));
    panel.append(grid);
    const reason = job.result_reason || job.reason;
    const reasonSection = section(job.state === "reported" ? "검토 사유 / 결과" : "상태 사유", reason);
    if (reasonSection) panel.append(reasonSection);
    const source = section("공식 출처 URL", job.official_source_url);
    if (source) panel.append(source);
    const note = section("원본 메모", job.note);
    if (note) panel.append(note);
    if (job.history?.length) {
      const history = document.createElement("section"); history.className = "detail-section";
      const h = document.createElement("h4"); h.textContent = `이전 시도 ${job.history.length}건`;
      history.append(h);
      for (const attempt of job.history) {
        const line = document.createElement("div"); line.className = "history-item";
        line.textContent = [attempt.state, attempt.reason].filter(Boolean).join(" · ");
        history.append(line);
      }
      panel.append(history);
    }
    const actions = document.createElement("div"); actions.className = "detail-actions";
    if (job.conversation_url) {
      const copy = document.createElement("button"); copy.className = "copy-button"; copy.type = "button";
      copy.textContent = "대화 링크 복사";
      copy.addEventListener("click", () => copyText(job.conversation_url, "대화 링크")); actions.append(copy);
    }
    if (job.draft_id) {
      const copy = document.createElement("button"); copy.className = "copy-button"; copy.type = "button";
      copy.textContent = "Draft ID 복사";
      copy.addEventListener("click", () => copyText(job.draft_id, "Draft ID")); actions.append(copy);
    }
    if (actions.childElementCount) panel.append(actions);
  }
  async function refresh() {
    try {
      const response = await fetch("/api/state", {cache: "no-store"});
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      jobs = data.jobs.sort((a, b) => (a.row ?? 0) - (b.row ?? 0));
      updateSummary(data); renderList();
      if (selectedId) {
        const current = jobs.find(job => job.job_id === selectedId);
        if (current) selectJob(current);
        else {
          selectedId = null;
          const empty = document.createElement("p"); empty.className = "detail-empty";
          empty.textContent = "항목이 변경되었습니다. 목록에서 다시 선택하세요.";
          $("#detail").replaceChildren(empty);
        }
      }
      $("#last-refresh").textContent = `갱신 ${new Intl.DateTimeFormat("ko-KR", {hour: "2-digit", minute: "2-digit", second: "2-digit"}).format(new Date())}`;
    } catch (error) {
      $("#runner-state").textContent = "장부 읽기 실패";
      $("#runner-state").className = "state-pill paused";
      $("#state-path").textContent = String(error.message || error);
    }
  }
  $("#refresh").addEventListener("click", refresh);
  search.addEventListener("input", renderList);
  filter.addEventListener("change", renderList);
  refresh();
  setInterval(refresh, 10000);
})();
