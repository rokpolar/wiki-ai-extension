<script>
  import { onMount } from "svelte";
  import FileDropzone from "./FileDropzone.svelte";
  import StatusPanel from "./StatusPanel.svelte";
  import { applyTheme, resolveInitialTheme, toggleTheme as flipTheme } from "./theme.js";

  const base = window.AI_EXTENSION_BASE || window.WIKI_AI_EXTENSION_BASE || "";
  const wikiHome = `${window.location.origin}/`;
  const baseNavItems = [
    { path: "/", label: "새 문서 생성" },
    { path: "/dcimport", label: "디시 import" },
    { path: "/append", label: "기존 문서 추가" }
  ];
  let navItems = baseNavItems;

  const USER_FAILURE_MESSAGE =
    "문서 생성에 실패했습니다. 입력 내용은 운영자 확인을 위해 보관되었습니다. 잠시 후 다시 시도해 주세요.";

  let adminQueueJobs = [];
  let adminQueueLoading = false;
  let adminQueueError = "";

  let route = currentRoute();
  let authUser = null;
  let authChecked = false;
  let loginUsername = "";
  let loginPassword = "";
  let loginError = "";
  let loginBusy = false;

  let templates = [];
  let templateName = "";
  let templateCustom = "";
  let pageTitle = "";
  let sourceUrl = "";
  let text = "";
  let instruction = "";
  let maxText = 8000;
  let maxAppendText = 4000;
  let maxImages = 4;
  let imageInput;
  let selectedFiles = [];
  let dragActive = false;

  let dcUrl = "";
  let dcTemplate = "";
  let dcInstruction = "";
  let dcPageTitle = "";

  let appendPageTitle = "";
  let appendText = "";
  let appendInstruction = "";
  let suggestions = [];
  let suggestionsVisible = false;
  let suggestionTimer;

  let submitBusy = false;
  let status = createEmptyStatus();
  let theme = resolveInitialTheme();

  // 라이트/다크 테마를 토글하고 위키 skin-theme와 동기화합니다
  function toggleTheme() {
    theme = flipTheme(theme);
  }

  // 현재 URL에서 앱 라우트 경로를 계산합니다
  function currentRoute() {
    let path = window.location.pathname;
    if (base && path.startsWith(base)) {
      path = path.slice(base.length) || "/";
    }
    if (path === "") return "/";
    return path.replace(/\/$/, "") || "/";
  }

  // 베이스 경로를 붙여 API·페이지 URL을 만듭니다
  function aiExtensionUrl(path) {
    const normalized = path.startsWith("/") ? path : `/${path}`;
    return `${base}${normalized}`;
  }

  const DRAFT_PREFIX = "ai_extension_draft:";
  const DRAFT_BY_ROUTE = { "/": "generate", "/append": "append", "/dcimport": "dcimport" };

  // localStorage 드래프트 저장 키를 생성합니다
  function draftKey(name) {
    return `${DRAFT_PREFIX}${name}`;
  }

  // 폼 입력을 localStorage에 저장합니다
  function saveDraft(name, data) {
    try {
      localStorage.setItem(draftKey(name), JSON.stringify(data));
    } catch (_) {}
  }

  // localStorage에서 저장된 드래프트를 불러옵니다
  function loadDraft(name) {
    try {
      const raw = localStorage.getItem(draftKey(name));
      return raw ? JSON.parse(raw) : null;
    } catch (_) {
      return null;
    }
  }

  // 저장된 드래프트를 삭제합니다
  function clearDraft(name) {
    localStorage.removeItem(draftKey(name));
  }

  // 빈 작업 상태 객체를 생성합니다
  function createEmptyStatus() {
    return {
      visible: false,
      text: "대기 중...",
      level: "info",
      badge: "대기",
      progress: 0,
      logs: [],
      result: null,
      wikiUrl: "",
      wikiLabel: "위키 편집 화면 열기",
      sourceUrl: "",
      failure: "",
      queueId: ""
    };
  }

  // 작업 시작 시 상태 패널을 초기화합니다
  function resetStatus(message) {
    status = {
      ...createEmptyStatus(),
      visible: true,
      text: message,
      badge: "전송",
      progress: 6,
      logs: [{ level: "info", step: "READY", message: "작업을 등록하고 있습니다." }]
    };
  }

  // 실패 메시지로 상태 패널을 갱신합니다
  function setError(message, data = {}) {
    status = {
      ...status,
      visible: true,
      text: message,
      level: "error",
      badge: "실패",
      progress: 100,
      failure: message,
      logs: data.logs || status.logs,
      queueId: data.queueId || data.queue_id || status.queueId || ""
    };
    submitBusy = false;
  }

  // 운영자가 실패 대기열 작업을 삭제합니다
  async function deleteAdminQueueJob(queueId) {
    if (!queueId) return;
    if (!window.confirm("이 대기열 항목을 삭제할까요? 저장된 입력 내용도 함께 제거됩니다.")) return;
    adminQueueError = "";
    try {
      const response = await fetch(aiExtensionUrl(`/admin/queue/jobs/${queueId}`), { method: "DELETE" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || data.detail || "삭제에 실패했습니다.");
      await loadAdminQueue();
    } catch (error) {
      adminQueueError = `삭제 오류: ${error.message}`;
    }
  }

  // 운영자가 실패 대기열 작업을 재시도합니다
  async function retryAdminQueueJob(queueId) {
    if (!queueId) return;
    adminQueueError = "";
    try {
      const response = await fetch(aiExtensionUrl(`/admin/queue/jobs/${queueId}/retry`), { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || data.detail || "재시도에 실패했습니다.");
      await loadAdminQueue();
    } catch (error) {
      adminQueueError = `재시도 오류: ${error.message}`;
    }
  }

  // 운영자용 실패 대기열을 불러옵니다
  async function loadAdminQueue() {
    adminQueueLoading = true;
    adminQueueError = "";
    try {
      const response = await fetch(aiExtensionUrl("/admin/queue/jobs"));
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || data.error || "대기열을 불러오지 못했습니다.");
      adminQueueJobs = data;
    } catch (error) {
      adminQueueError = error.message;
      adminQueueJobs = [];
    } finally {
      adminQueueLoading = false;
    }
  }

  function formatQueueTime(ts) {
    if (!ts) return "-";
    return new Date(ts * 1000).toLocaleString("ko-KR");
  }

  function queueJobSummary(job) {
    const payload = job.payload || {};
    const parts = [];
    if (payload.page_title) parts.push(`제목: ${payload.page_title}`);
    if (payload.template_name) parts.push(`틀: ${payload.template_name}`);
    if (payload.url) parts.push(`URL: ${payload.url}`);
    if (payload.source_url) parts.push(`URL: ${payload.source_url}`);
    if (job.text_length) parts.push(`텍스트 ${job.text_length}자`);
    if (job.image_count) parts.push(`이미지 ${job.image_count}장`);
    return parts.join(" · ") || "입력 요약 없음";
  }

  // API에 작업을 제출하고 상태 폴링을 시작합니다
  async function submitTask(url, init, { busyMessage, errorPrefix = "오류" } = {}) {
    submitBusy = true;
    resetStatus(busyMessage);
    try {
      const response = await fetch(aiExtensionUrl(url), init);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || data.message || "작업 등록에 실패했습니다.");
      if (!data.task_id) throw new Error("task_id가 없습니다.");
      status = {
        ...status,
        text: "문서 생성을 시작했습니다.",
        badge: "등록됨",
        progress: 10,
        queueId: ""
      };
      pollTaskStatus(data.task_id, data.queue_id || "");
    } catch (error) {
      setError(`${errorPrefix}: ${error.message}`);
    }
  }

  const stepProgress = {
    start: 8,
    validate: 14,
    url_fetch: 22,
    fetch_page: 24,
    templatedata: 28,
    dc_fetch: 26,
    dc_parse: 38,
    dc_images: 48,
    ai_extract: 66,
    ai_transform: 68,
    ai_append: 68,
    wiki_upload: 86,
    done: 100,
    failed: 100,
    timeout: 100,
    error: 100
  };

  // 작업 단계·상태에 따른 진행률을 반환합니다
  function progressFor(data) {
    if (data.status === "SUCCESS" || data.status === "FAILURE") return 100;
    return stepProgress[data.step] || (data.status === "PENDING" ? 4 : 18);
  }

  // Celery 작업 상태를 주기적으로 조회합니다
  async function pollTaskStatus(taskId, queueId = "") {
    try {
      const response = await fetch(aiExtensionUrl(`/status/${taskId}`));
      const data = await response.json();
      const activeQueueId = data.queue_id || queueId || status.queueId || "";
      const level = data.level || (data.status === "FAILURE" ? "error" : "info");
      const parts = [`상태: ${data.status}`];
      if (data.step) parts.push(`단계: ${data.step}`);
      if (data.message) parts.push(data.message);
      if (data.status === "RETRY" && data.retry_count != null) {
        parts.push(`재시도 ${data.retry_count}/${data.max_retries}`);
      }

      status = {
        ...status,
        visible: true,
        text: parts.join(" | "),
        level,
        badge:
          data.status === "SUCCESS" ? "완료" :
          data.status === "FAILURE" ? "실패" :
          data.status === "RETRY" ? "재시도" :
          data.step || "진행 중",
        progress: progressFor(data),
        logs: data.logs || [],
        failure: "",
        queueId: activeQueueId
      };

      if (data.status === "SUCCESS") {
        status = {
          ...status,
          level: "success",
          text: data.result?.draft ? "편집 화면에서 내용을 확인한 뒤 저장하세요" : "작업 완료",
          result: data.result,
          wikiUrl: data.result?.url || "",
          wikiLabel: data.result?.draft ? "위키 편집 화면 열기" : "위키 문서 보러가기",
          sourceUrl: data.result?.source_url || "",
          queueId: activeQueueId
        };
        submitBusy = false;
        if (DRAFT_BY_ROUTE[route]) clearDraft(DRAFT_BY_ROUTE[route]);
      } else if (data.status === "FAILURE") {
        setError(USER_FAILURE_MESSAGE, { logs: [] });
      } else {
        window.setTimeout(() => pollTaskStatus(taskId, activeQueueId), 2000);
      }
    } catch (error) {
      setError(`상태 조회 오류: ${error.message}`);
    }
  }

  // 서버에서 위키 틀 목록을 불러옵니다
  async function loadTemplates() {
    try {
      const response = await fetch(aiExtensionUrl("/templates"));
      templates = await response.json();
    } catch (error) {
      console.warn("틀 목록 로드 실패:", error);
    }
  }

  // 텍스트·이미지 입력 제한값을 불러옵니다
  async function loadLimits() {
    try {
      const response = await fetch(aiExtensionUrl("/limits"));
      const data = await response.json();
      maxText = data.max_text_length || maxText;
      maxAppendText = data.max_append_text_length || maxAppendText;
      maxImages = data.max_images || maxImages;
    } catch (_) {}
  }

  // 로그인 여부를 확인하고 필요 시 리다이렉트합니다
  async function checkAuth() {
    try {
      const response = await fetch(aiExtensionUrl("/auth/me"));
      if (response.status === 401 && route !== "/login") {
        const next = encodeURIComponent(window.location.pathname + window.location.search);
        window.location.href = aiExtensionUrl(`/login?next=${next}`);
        return;
      }
      if (response.ok) {
        authUser = await response.json();
        navItems = authUser.is_queue_admin
          ? [...baseNavItems, { path: "/admin/queue", label: "실패 대기열" }]
          : baseNavItems;
        if (route === "/login") {
          const next = new URLSearchParams(window.location.search).get("next") || aiExtensionUrl("/");
          window.location.href = next;
        }
      }
    } catch (_) {
      authUser = null;
    } finally {
      authChecked = true;
    }
  }

  // 마운트 시 인증·설정·드래프트를 복원합니다
  onMount(async () => {
    theme = applyTheme(resolveInitialTheme());
    await checkAuth();
    if (route !== "/login") {
      loadTemplates();
      loadLimits();
      if (route === "/admin/queue" && authUser?.is_queue_admin) {
        loadAdminQueue();
      }
      const generateDraft = loadDraft("generate");
      if (generateDraft) {
        templateName = generateDraft.templateName || templateName;
        templateCustom = generateDraft.templateCustom || templateCustom;
        pageTitle = generateDraft.pageTitle || pageTitle;
        sourceUrl = generateDraft.sourceUrl || sourceUrl;
        text = generateDraft.text || text;
        instruction = generateDraft.instruction || instruction;
      }
      const appendDraft = loadDraft("append");
      if (appendDraft) {
        appendPageTitle = appendDraft.appendPageTitle || appendPageTitle;
        appendText = appendDraft.appendText || appendText;
        appendInstruction = appendDraft.appendInstruction || appendInstruction;
      }
      const dcDraft = loadDraft("dcimport");
      if (dcDraft) {
        dcUrl = dcDraft.dcUrl || dcUrl;
        dcTemplate = dcDraft.dcTemplate || dcTemplate;
        dcInstruction = dcDraft.dcInstruction || dcInstruction;
        dcPageTitle = dcDraft.dcPageTitle || dcPageTitle;
      }
    }
  });

  // 로그인 폼 제출을 처리합니다
  async function login(event) {
    event.preventDefault();
    loginBusy = true;
    loginError = "";
    const formData = new FormData();
    formData.set("username", loginUsername);
    formData.set("password", loginPassword);

    try {
      const response = await fetch(aiExtensionUrl("/auth/login"), {
        method: "POST",
        body: formData
      });
      if (response.ok) {
        const next = new URLSearchParams(window.location.search).get("next") || aiExtensionUrl("/");
        window.location.href = next;
      } else {
        const data = await response.json().catch(() => ({}));
        loginError = data.detail || "로그인에 실패했습니다.";
      }
    } catch (_) {
      loginError = "서버에 연결할 수 없습니다.";
    } finally {
      loginBusy = false;
    }
  }

  // 로그아웃 후 로그인 페이지로 이동합니다
  async function logout() {
    await fetch(aiExtensionUrl("/auth/logout"), { method: "POST" });
    window.location.href = aiExtensionUrl("/login");
  }

  // 선택된 틀의 설명·출처 문자열을 만듭니다
  function templateHint(name) {
    const template = templates.find((item) => item.name === name);
    if (!template) return "";
    const parts = [];
    if (template.description) parts.push(template.description);
    if (template.required?.length) parts.push(`필수: ${template.required.join(", ")}`);
    if (template.optional?.length) parts.push(`선택: ${template.optional.join(", ")}`);
    let source = template.source === "wiki" ? "미디어위키" : "로컬 스키마";
    if (template.has_template_data) source += " + TemplateData";
    else if (template.source === "wiki") source += " (TemplateData 없음)";
    parts.push(`출처: ${source}`);
    return parts.join(" · ");
  }

  // 파일 input에서 새로 선택한 파일을 기존 목록에 누적합니다 (중복 제외, 최대 maxImages)
  function syncFiles() {
    const incoming = Array.from(imageInput?.files || []);
    const existingKeys = new Set(selectedFiles.map((f) => `${f.name}_${f.size}`));
    const toAdd = incoming.filter((f) => !existingKeys.has(`${f.name}_${f.size}`));
    selectedFiles = [...selectedFiles, ...toAdd].slice(0, maxImages);
  }

  // 드래그앤드롭 이미지를 기존 목록에 누적합니다
  function setDroppedFiles(files) {
    const incoming = Array.from(files).filter((f) => f.type.startsWith("image/"));
    const existingKeys = new Set(selectedFiles.map((f) => `${f.name}_${f.size}`));
    const toAdd = incoming.filter((f) => !existingKeys.has(`${f.name}_${f.size}`));
    selectedFiles = [...selectedFiles, ...toAdd].slice(0, maxImages);
  }

  // 인덱스로 개별 파일을 제거합니다
  function removeFile(index) {
    selectedFiles = selectedFiles.filter((_, i) => i !== index);
  }

  // 새 문서 생성 폼을 검증 후 제출합니다
  async function submitGenerate(event) {
    event.preventDefault();
    syncFiles();
    if (selectedFiles.length > maxImages) {
      alert(`이미지는 최대 ${maxImages}장까지만 업로드할 수 있습니다.`);
      return;
    }
    if (text.length > maxText) {
      alert(`텍스트는 최대 ${maxText.toLocaleString()}자까지 입력 가능합니다.`);
      return;
    }
    let selectedTemplate = templateName;
    if (selectedTemplate === "__custom__") {
      selectedTemplate = templateCustom.trim();
      if (!selectedTemplate) {
        alert("틀 이름을 입력해 주세요.");
        return;
      }
    }
    if (!sourceUrl.trim() && !text.trim() && selectedFiles.length === 0) {
      alert("URL, 텍스트, 이미지 중 하나 이상을 입력해 주세요.");
      return;
    }

    saveDraft("generate", { templateName: selectedTemplate, templateCustom, pageTitle, sourceUrl, text, instruction });
    const formData = new FormData();
    formData.set("template_name", selectedTemplate);
    formData.set("page_title", pageTitle);
    formData.set("text", text);
    formData.set("instruction", instruction);
    if (sourceUrl.trim()) formData.set("source_url", sourceUrl.trim());
    selectedFiles.forEach((file) => formData.append("images", file));
    await submitTask("/generate", { method: "POST", body: formData }, {
      busyMessage: "API로 데이터를 전송하고 있습니다...",
      errorPrefix: "서버 연결 오류"
    });
    selectedFiles = [];
  }

  // 디시인사이드 import 폼을 제출합니다
  async function submitDcImport(event) {
    event.preventDefault();
    saveDraft("dcimport", { dcUrl, dcTemplate, dcInstruction, dcPageTitle });
    await submitTask(
      "/import/dcinside",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: dcUrl.trim(),
          template_name: dcTemplate || null,
          instruction: dcInstruction.trim() || null,
          page_title: dcPageTitle.trim() || null
        })
      },
      { busyMessage: "API로 URL을 전송하고 있습니다..." }
    );
  }

  // 문서 제목 자동완성 후보를 조회합니다
  async function loadSuggestions() {
    const query = appendPageTitle.trim();
    if (!query) {
      suggestions = [];
      suggestionsVisible = false;
      return;
    }
    try {
      const response = await fetch(aiExtensionUrl(`/pages?prefix=${encodeURIComponent(query)}&limit=10`));
      suggestions = await response.json();
      suggestionsVisible = suggestions.length > 0;
    } catch (_) {
      suggestions = [];
      suggestionsVisible = false;
    }
  }

  // 자동완성 API 호출을 디바운스로 예약합니다
  function scheduleSuggestions() {
    window.clearTimeout(suggestionTimer);
    suggestionTimer = window.setTimeout(loadSuggestions, 300);
  }

  // 기존 문서 추가 폼을 검증 후 제출합니다
  async function submitAppend(event) {
    event.preventDefault();
    syncFiles();
    if (selectedFiles.length > maxImages) {
      alert(`이미지는 최대 ${maxImages}장까지만 업로드할 수 있습니다.`);
      return;
    }
    if (appendText.length > maxAppendText) {
      alert(`텍스트는 최대 ${maxAppendText.toLocaleString()}자까지 입력 가능합니다.`);
      return;
    }

    saveDraft("append", { appendPageTitle, appendText, appendInstruction });
    const formData = new FormData();
    formData.set("page_title", appendPageTitle);
    formData.set("text", appendText);
    formData.set("instruction", appendInstruction);
    selectedFiles.forEach((file) => formData.append("images", file));
    await submitTask("/append", { method: "POST", body: formData }, {
      busyMessage: "API로 데이터를 전송하고 있습니다..."
    });
    selectedFiles = [];
  }
</script>

<svelte:head>
  <title>
    {route === "/login" ? "AI Extension - 로그인" : route === "/dcimport" ? "AI Extension - 디시 import" : route === "/append" ? "AI Extension - 문서 추가" : route === "/admin/queue" ? "AI Extension - 실패 대기열" : "AI Extension - 문서 생성"}
  </title>
</svelte:head>

{#if route === "/login"}
  <div class="floating-actions">
    <a class="wiki-back-btn wiki-back-btn-floating" href={wikiHome}>sffwiki로 돌아가기</a>
    <button
      type="button"
      class="theme-toggle theme-toggle-floating"
      on:click={toggleTheme}
      aria-label={theme === "dark" ? "라이트 모드로 전환" : "다크 모드로 전환"}
    >
      {theme === "dark" ? "라이트" : "다크"}
    </button>
  </div>
  <main class="login-page">
    <section class="login-panel">
      <div class="brand-mark">SFF Wiki</div>
      <h1>AI Extension 로그인</h1>
      <p class="lede">SFF Wiki 계정으로 문서 생성 도구에 접속합니다.</p>

      {#if loginError}
        <div class="notice error">{loginError}</div>
      {/if}

      <form class="form-grid" on:submit={login}>
        <label>
          <span>위키 아이디</span>
          <input bind:value={loginUsername} type="text" autocomplete="username" required placeholder="위키 사용자 이름" />
        </label>
        <label>
          <span>비밀번호</span>
          <input bind:value={loginPassword} type="password" autocomplete="current-password" required placeholder="비밀번호" />
        </label>
        <button class="primary-action" type="submit" disabled={loginBusy}>{loginBusy ? "로그인 중..." : "로그인"}</button>
      </form>

      <p class="fineprint">비밀번호는 MediaWiki API 인증에만 사용됩니다.</p>
    </section>
  </main>
{:else if authChecked}
  <div class="app-shell">
    <aside class="wiki-rail" aria-label="도구 내비게이션">
      <a class="site-wordmark" href={aiExtensionUrl("/")}>
        <span class="mark-dot"></span>
        <span>
          <strong>AI Extension</strong>
          <small>SFF Wiki</small>
        </span>
      </a>

      <nav class="side-nav">
        {#each navItems as item}
          <a class:active={route === item.path} href={aiExtensionUrl(item.path)}>{item.label}</a>
        {/each}
      </nav>

      {#if authUser}
        <div class="user-card">
          <span>{authUser.username}</span>
          <button type="button" on:click={logout}>로그아웃</button>
        </div>
      {/if}
    </aside>

    <main class="workspace">
      <header class="page-header">
        <div>
          <p class="eyebrow">SFF Wiki 자동 문서화</p>
          <h1>{route === "/dcimport" ? "디시인사이드 import" : route === "/append" ? "기존 문서에 내용 추가" : route === "/admin/queue" ? "실패 대기열" : "새 위키 문서 생성"}</h1>
        </div>
        <div class="header-actions">
          <a class="wiki-back-btn" href={wikiHome}>sffwiki로 돌아가기</a>
          <button
            type="button"
            class="theme-toggle"
            on:click={toggleTheme}
            aria-label={theme === "dark" ? "라이트 모드로 전환" : "다크 모드로 전환"}
          >
            {theme === "dark" ? "라이트" : "다크"}
          </button>
        </div>
      </header>

      {#if route === "/admin/queue"}
        <section class="tool-panel admin-queue">
          <div class="admin-queue-head">
            <p class="lede">사용자에게는 실패 사실만 안내되며, 아래 목록은 운영자만 볼 수 있습니다.</p>
            <button class="secondary-action" type="button" on:click={loadAdminQueue} disabled={adminQueueLoading}>
              {adminQueueLoading ? "불러오는 중..." : "새로고침"}
            </button>
          </div>

          {#if adminQueueError}
            <div class="notice error">{adminQueueError}</div>
          {/if}

          {#if adminQueueLoading}
            <p>실패한 작업을 불러오는 중...</p>
          {:else if !adminQueueJobs.length}
            <p>현재 보관 중인 실패 작업이 없습니다.</p>
          {:else}
            <div class="admin-queue-list">
              {#each adminQueueJobs as job}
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
                    <button class="primary-action" type="button" on:click={() => retryAdminQueueJob(job.queue_id)}>
                      다시 시도
                    </button>
                    <button class="danger-action" type="button" on:click={() => deleteAdminQueueJob(job.queue_id)}>
                      삭제
                    </button>
                  </div>
                </article>
              {/each}
            </div>
          {/if}
        </section>
      {:else if route === "/dcimport"}
        <section class="tool-layout">
          <form class="tool-panel form-grid" on:submit={submitDcImport}>
            <label class="full">
              <span>디시 글 URL *</span>
              <input bind:value={dcUrl} type="url" required placeholder="https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1626743" />
              <small>gall.dcinside.com의 mgallery, mini, board URL을 지원합니다.</small>
            </label>

            <label>
              <span>틀 적용</span>
              <select bind:value={dcTemplate}>
                <option value="">틀 없이 자유 변환</option>
                {#each templates as template}
                  <option value={template.name}>{template.name}{template.source === "wiki" ? "" : " (로컬)"}</option>
                {/each}
              </select>
            </label>

            <label>
              <span>위키 제목 강제</span>
              <input bind:value={dcPageTitle} type="text" placeholder="비우면 AI/원글 제목 사용" />
            </label>

            <label class="full">
              <span>추가 지시</span>
              <textarea bind:value={dcInstruction} rows="4" placeholder="예: 비교 결과를 wikitable로 정리해줘"></textarea>
            </label>

            <button class="primary-action" type="submit" disabled={submitBusy}>{submitBusy ? "처리 중..." : "import 시작"}</button>
          </form>

          <StatusPanel {status} />
        </section>
      {:else if route === "/append"}
        <section class="tool-layout">
          <form class="tool-panel form-grid" on:submit={submitAppend}>
            <label class="full autocomplete">
              <span>대상 위키 문서 *</span>
              <input bind:value={appendPageTitle} on:input={scheduleSuggestions} on:focus={loadSuggestions} type="text" required autocomplete="off" placeholder="문서 제목을 입력하면 자동완성됩니다" />
              {#if suggestionsVisible}
                <ul class="suggestions">
                  {#each suggestions as suggestion}
                    <li>
                      <button type="button" on:click={() => { appendPageTitle = suggestion; suggestionsVisible = false; }}>{suggestion}</button>
                    </li>
                  {/each}
                </ul>
              {/if}
              <small>기존에 존재하는 위키 문서를 선택하세요.</small>
            </label>

            <label class="full">
              <span>추가할 내용 *</span>
              <textarea bind:value={appendText} rows="7" required placeholder="이 문서에 추가하고 싶은 정보를 적어주세요."></textarea>
              <small class:over={appendText.length > maxAppendText}>{appendText.length.toLocaleString()} / {maxAppendText.toLocaleString()}자</small>
            </label>

            <label class="full">
              <span>지시사항</span>
              <textarea bind:value={appendInstruction} rows="4" placeholder="예: 성능 비교 섹션에 추가해줘"></textarea>
            </label>

            <FileDropzone bind:imageInput bind:selectedFiles bind:dragActive {maxImages} {syncFiles} {setDroppedFiles} {removeFile} />
          </form>

          <StatusPanel {status} />
        </section>
      {:else}
        <section class="tool-layout">
          <form class="tool-panel form-grid" on:submit={submitGenerate}>
            <label>
              <span>적용할 틀 *</span>
              <select bind:value={templateName} required>
                <option value="">틀을 선택하세요</option>
                {#if templates.filter((item) => item.source === "wiki").length}
                  <optgroup label="미디어위키 틀">
                    {#each templates.filter((item) => item.source === "wiki") as template}
                      <option value={template.name}>{template.name}</option>
                    {/each}
                  </optgroup>
                {/if}
                {#if templates.filter((item) => item.source === "local").length}
                  <optgroup label="로컬 스키마">
                    {#each templates.filter((item) => item.source === "local") as template}
                      <option value={template.name}>{template.name}</option>
                    {/each}
                  </optgroup>
                {/if}
                <option value="__custom__">직접 입력...</option>
              </select>
              <small>{templateName === "__custom__" ? "위키에 없는 틀 이름을 직접 입력할 수 있습니다." : templateHint(templateName)}</small>
            </label>

            {#if templateName === "__custom__"}
              <label>
                <span>틀 이름 직접 입력 *</span>
                <input bind:value={templateCustom} type="text" placeholder="틀 이름" required />
              </label>
            {/if}

            <label class="full">
              <span>위키 문서 제목{sourceUrl.trim() ? "" : " *"}</span>
              <input bind:value={pageTitle} type="text" required={!sourceUrl.trim()} placeholder={sourceUrl.trim() ? "비우면 URL 페이지 제목으로 자동 설정" : "저장할 미디어위키 문서의 제목"} />
              <small>이 제목으로 위키 페이지가 생성됩니다.</small>
            </label>

            <label class="full">
              <span>참조할 URL <span class="tag-optional">선택</span></span>
              <input bind:value={sourceUrl} type="url" placeholder="https://example.com/article" />
              <small>
                URL을 입력하면 해당 페이지에서 텍스트를 자동 추출합니다.
                로그인·봇 차단·CAPTCHA가 있는 페이지는 지원되지 않습니다.
              </small>
            </label>

            <label class="full">
              <span>LLM에 전달할 텍스트 정보{sourceUrl.trim() ? "" : " *"}</span>
              <textarea bind:value={text} rows="8" required={!sourceUrl.trim()} placeholder={sourceUrl.trim() ? "URL에서 자동 추출됩니다. 추가 정보를 직접 입력할 수도 있습니다." : "사진과 함께 판단할 제품/인물/대상 정보를 적어주세요."}></textarea>
              <small class:over={text.length > maxText}>{text.length.toLocaleString()} / {maxText.toLocaleString()}자</small>
            </label>

            <label class="full">
              <span>문서 작성 지시사항</span>
              <textarea bind:value={instruction} rows="4" placeholder="예: 사진 속 표의 내용을 중점적으로 추출해줘"></textarea>
            </label>

            <FileDropzone bind:imageInput bind:selectedFiles bind:dragActive {maxImages} {syncFiles} {setDroppedFiles} {removeFile} />

            <button class="primary-action" type="submit" disabled={submitBusy}>{submitBusy ? "처리 중..." : "문서 생성 시작"}</button>
          </form>

          <StatusPanel {status} />
        </section>
      {/if}
    </main>
  </div>
{/if}
