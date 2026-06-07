<script>
  import { onMount } from "svelte";
  import FileDropzone from "./FileDropzone.svelte";
  import StatusPanel from "./StatusPanel.svelte";
  import { applyTheme, resolveInitialTheme, toggleTheme as flipTheme } from "./theme.js";

  const base = window.AI_EXTENSION_BASE || window.WIKI_AI_EXTENSION_BASE || "";
  const wikiHome = `${window.location.origin}/`;
  const navItems = [
    { path: "/", label: "새 문서 생성" },
    { path: "/dcimport", label: "디시 import" },
    { path: "/append", label: "기존 문서 추가" }
  ];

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
      queueId: data.queueId || status.queueId || ""
    };
    submitBusy = false;
  }

  // 큐에 저장된 작업을 재시도합니다
  async function retryQueuedJob() {
    if (!status.queueId) return;
    submitBusy = true;
    resetStatus("대기열에 저장된 입력으로 다시 시도합니다...");
    try {
      const response = await fetch(aiExtensionUrl(`/queue/${status.queueId}/retry`), { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || data.detail || "재시도에 실패했습니다.");
      status = {
        ...status,
        text: `재시도 등록됨 (Task ID: ${data.task_id})`,
        badge: "재시도",
        progress: 12,
        failure: "",
        queueId: data.queue_id || status.queueId
      };
      pollTaskStatus(data.task_id, status.queueId);
    } catch (error) {
      setError(`재시도 오류: ${error.message}`);
    }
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
        text: `작업 큐 등록됨 (Task ID: ${data.task_id})`,
        badge: "등록됨",
        progress: 10,
        queueId: data.queue_id || ""
      };
      pollTaskStatus(data.task_id, data.queue_id || "");
    } catch (error) {
      setError(`${errorPrefix}: ${error.message}`);
    }
  }

  const stepProgress = {
    start: 8,
    validate: 14,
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
        setError(data.message || data.error || "작업 실패", { ...data, queueId: activeQueueId });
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
      const generateDraft = loadDraft("generate");
      if (generateDraft) {
        templateName = generateDraft.templateName || templateName;
        templateCustom = generateDraft.templateCustom || templateCustom;
        pageTitle = generateDraft.pageTitle || pageTitle;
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

  // 파일 input 선택 목록을 상태에 반영합니다
  function syncFiles() {
    selectedFiles = Array.from(imageInput?.files || []);
  }

  // 드래그앤드롭 이미지를 input과 상태에 설정합니다
  function setDroppedFiles(files) {
    const dt = new DataTransfer();
    Array.from(files)
      .filter((file) => file.type.startsWith("image/"))
      .forEach((file) => dt.items.add(file));
    imageInput.files = dt.files;
    syncFiles();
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

    saveDraft("generate", { templateName: selectedTemplate, templateCustom, pageTitle, text, instruction });
    const formData = new FormData();
    formData.set("template_name", selectedTemplate);
    formData.set("page_title", pageTitle);
    formData.set("text", text);
    formData.set("instruction", instruction);
    selectedFiles.forEach((file) => formData.append("images", file));
    await submitTask("/generate", { method: "POST", body: formData }, {
      busyMessage: "API로 데이터를 전송하고 있습니다...",
      errorPrefix: "서버 연결 오류"
    });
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
  }
</script>

<svelte:head>
  <title>
    {route === "/login" ? "AI Extension - 로그인" : route === "/dcimport" ? "AI Extension - 디시 import" : route === "/append" ? "AI Extension - 문서 추가" : "AI Extension - 문서 생성"}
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
          <h1>{route === "/dcimport" ? "디시인사이드 import" : route === "/append" ? "기존 문서에 내용 추가" : "새 위키 문서 생성"}</h1>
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

      {#if route === "/dcimport"}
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

          <StatusPanel {status} onRetry={retryQueuedJob} />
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

            <FileDropzone bind:imageInput bind:selectedFiles bind:dragActive {maxImages} {syncFiles} {setDroppedFiles} />

            <button class="primary-action" type="submit" disabled={submitBusy}>{submitBusy ? "처리 중..." : "내용 추가 시작"}</button>
          </form>

          <StatusPanel {status} onRetry={retryQueuedJob} />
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
              <span>위키 문서 제목 *</span>
              <input bind:value={pageTitle} type="text" required placeholder="저장할 미디어위키 문서의 제목" />
              <small>이 제목으로 위키 페이지가 생성됩니다.</small>
            </label>

            <label class="full">
              <span>LLM에 전달할 텍스트 정보 *</span>
              <textarea bind:value={text} rows="8" required placeholder="사진과 함께 판단할 제품/인물/대상 정보를 적어주세요."></textarea>
              <small class:over={text.length > maxText}>{text.length.toLocaleString()} / {maxText.toLocaleString()}자</small>
            </label>

            <label class="full">
              <span>문서 작성 지시사항</span>
              <textarea bind:value={instruction} rows="4" placeholder="예: 사진 속 표의 내용을 중점적으로 추출해줘"></textarea>
            </label>

            <FileDropzone bind:imageInput bind:selectedFiles bind:dragActive {maxImages} {syncFiles} {setDroppedFiles} />

            <button class="primary-action" type="submit" disabled={submitBusy}>{submitBusy ? "처리 중..." : "문서 생성 시작"}</button>
          </form>

          <StatusPanel {status} onRetry={retryQueuedJob} />
        </section>
      {/if}
    </main>
  </div>
{/if}
