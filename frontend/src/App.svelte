<script>
  import { onMount, tick } from "svelte";
  import { cubicOut } from "svelte/easing";
  import FileDropzone from "./FileDropzone.svelte";
  import StatusPanel from "./StatusPanel.svelte";
  import AdminDashboard from "./AdminDashboard.svelte";
  import BotDrafts from "./BotDrafts.svelte";
  import ThemeToggleButton from "./ThemeToggleButton.svelte";
  import { applyTheme, resolveInitialTheme, toggleTheme as flipTheme } from "./theme.js";

  const base = window.AI_EXTENSION_BASE || window.WIKI_AI_EXTENSION_BASE || "";
  const wikiHome = `${window.location.origin}/`;
  const logoUrl = `${base}/static/logo-icon.png`;
  const userNavItems = [
    { path: "/", label: "새 문서 생성", shortLabel: "새 문서" },
    { path: "/append", label: "기존 문서 수정", shortLabel: "문서 수정" }
  ];
  const dcImportNavItem = { path: "/dcimport", label: "디시에서 불러오기", shortLabel: "DC 불러오기" };
  const adminExtraNavItems = [
    { path: "/admin/dashboard", label: "대시보드", shortLabel: "대시보드" },
    { path: "/admin/bot-drafts", label: "봇 초안", shortLabel: "봇 초안" },
    { path: "/admin/queue", label: "실패 대기열", shortLabel: "대기열" }
  ];
  const ROUTE_ORDER = {
    "/": 0,
    "/dcimport": 1,
    "/append": 2,
    "/admin/queue": 3,
    "/admin/bot-drafts": 4,
    "/admin/dashboard": 5
  };
  let navItems = userNavItems;
  let swipeableRoutes = ["/", "/append"];
  const SWIPE_THRESHOLD = 56;
  let slideDirection = 1;
  let sideNavEl;
  let navIndicatorReady = false;
  let navIndicatorStyle = "opacity: 0;";
  let swipeStartX = 0;
  let swipeStartY = 0;
  let swipeTracking = false;
  const motionDuration =
    typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 280;

  $: navActiveIndex = navItems.findIndex((item) => item.path === route);

  const USER_FAILURE_MESSAGE =
    "문서 생성에 실패했습니다. 임시저장 버튼을 눌러 입력 내용을 보관하세요.";

  const BLOCKED_TEMPLATE_NAMES = new Set(["후기"]);

  let adminQueueJobs = [];
  let adminQueueLoading = false;
  let adminQueueError = "";
  let adminQueueRetryId = "";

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
  let maxText = 8000;
  let maxAppendText = 4000;
  let maxImages = 4;
  let imageInput;
  let selectedFiles = [];
  let dragActive = false;
  let repImageInput;
  let representativeFiles = [];
  let repDragActive = false;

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
  let serverDrafts = [];
  let activeServerDraftId = null;
  let activeAppendDraftId = null;
  let draftPanelOpen = false;
  let draftSaving = false;
  let draftLoading = false;
  let draftNotice = "";
  let draftSaveBlink = false;

  function normalizeTemplateName(name) {
    return (name || "").trim().replace(/^(틀:|Template:)/i, "");
  }

  function isBlockedTemplateName(name) {
    return BLOCKED_TEMPLATE_NAMES.has(normalizeTemplateName(name));
  }

  function blockedTemplateMessage(name) {
    return `'${normalizeTemplateName(name)}' 틀은 AI Extension에서 사용할 수 없습니다.`;
  }

  function userFailureMessage() {
    if (route === "/append") {
      return "문서 수정에 실패했습니다. 임시저장 버튼을 눌러 입력 내용을 보관하세요.";
    }
    if (route === "/dcimport") {
      return "import에 실패했습니다. 임시저장 버튼을 눌러 입력 내용을 보관하세요.";
    }
    return USER_FAILURE_MESSAGE;
  }

  function triggerDraftSaveHint() {
    if (motionDuration === 0) return;
    draftSaveBlink = false;
    requestAnimationFrame(() => {
      draftSaveBlink = true;
    });
  }

  function onDraftSaveBlinkEnd(event) {
    if (event.animationName === "draft-save-blink") {
      draftSaveBlink = false;
    }
  }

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

  // 메뉴 이동 방향에 맞춰 스와이프처럼 보이는 전환을 적용합니다
  function swipeIn(_node, { direction = 1, duration = 300 }) {
    const sign = direction >= 0 ? 1 : -1;
    return {
      duration,
      easing: cubicOut,
      css: (t) =>
        `transform: translate3d(${(1 - t) * sign * 12}%, 0, 0); opacity: ${t};`
    };
  }

  function swipeOut(_node, { direction = 1, duration = 300 }) {
    const sign = direction >= 0 ? 1 : -1;
    return {
      duration,
      easing: cubicOut,
      css: (_t, u) =>
        `transform: translate3d(${(u - 1) * sign * 12}%, 0, 0); opacity: ${u};`
    };
  }

  // 운영자 여부에 따라 사이드 네비 항목을 구성합니다 (디시 import는 운영자 전용)
  function buildNavItems(isAdmin) {
    if (!isAdmin) return userNavItems;
    return [userNavItems[0], dcImportNavItem, userNavItems[1], ...adminExtraNavItems];
  }

  // 운영자만 접근 가능한 라우트인지 확인합니다
  function isAdminOnlyRoute(path) {
    return path === "/dcimport" || path.startsWith("/admin/");
  }

  // 비운영자가 운영자 전용 URL에 접근하면 홈으로 돌립니다
  function guardRestrictedRoute(path) {
    if (authChecked && isAdminOnlyRoute(path) && !authUser?.is_queue_admin) {
      return "/";
    }
    return path;
  }

  // 라우트 전환 방향을 계산합니다
  function resolveSlideDirection(fromRoute, toRoute) {
    const fromIndex = ROUTE_ORDER[fromRoute] ?? 0;
    const toIndex = ROUTE_ORDER[toRoute] ?? 0;
    return toIndex >= fromIndex ? 1 : -1;
  }

  // 라우트 변경 후 필요한 화면 데이터를 불러옵니다
  function afterRouteChange(nextRoute) {
    if (nextRoute === "/admin/queue" && authUser?.is_queue_admin) {
      loadAdminQueue();
    }
    // 생성/수정 보관함은 별개 관리이므로 화면 전환 시 현재 종류 목록을 다시 불러온다
    if (authUser && (nextRoute === "/" || nextRoute === "/append")) {
      fetchServerDrafts();
    }
    window.scrollTo({ top: 0, behavior: motionDuration ? "smooth" : "auto" });
  }

  // 메인 화면에서 좌우 스와이프로 이동할 수 있는지 확인합니다
  function swipeableIndex(path) {
    return swipeableRoutes.indexOf(path);
  }

  // 스와이프 제스처가 폼 조작과 겹치지 않도록 시작 지점을 검사합니다
  function isSwipeTarget(target) {
    if (!(target instanceof Element)) return false;
    if (target.closest("input, textarea, select, button, a, label, .suggestions, .image-thumb")) {
      return false;
    }
    return true;
  }

  // 인접한 메인 메뉴로 스와이프 이동합니다
  function navigateBySwipe(direction) {
    const index = swipeableIndex(route);
    if (index < 0) return;

    const nextIndex = index + direction;
    if (nextIndex < 0 || nextIndex >= swipeableRoutes.length) return;

    const next = swipeableRoutes[nextIndex];
    slideDirection = direction;
    route = next;
    history.pushState({ route: next }, "", aiExtensionUrl(next));
    afterRouteChange(next);
  }

  function onSwipeStart(x, y, target) {
    if (!isSwipeTarget(target) || swipeableIndex(route) < 0) return;
    swipeStartX = x;
    swipeStartY = y;
    swipeTracking = true;
  }

  function onSwipeEnd(x, y) {
    if (!swipeTracking) return;
    swipeTracking = false;

    const dx = x - swipeStartX;
    const dy = y - swipeStartY;
    if (Math.abs(dx) < SWIPE_THRESHOLD) return;
    if (Math.abs(dx) < Math.abs(dy) * 1.2) return;

    navigateBySwipe(dx < 0 ? 1 : -1);
  }

  function onTouchStart(event) {
    const touch = event.touches[0];
    if (!touch) return;
    onSwipeStart(touch.clientX, touch.clientY, event.target);
  }

  function onTouchEnd(event) {
    const touch = event.changedTouches[0];
    if (!touch) return;
    onSwipeEnd(touch.clientX, touch.clientY);
  }

  // 상단 메뉴의 주황색 인디케이터 위치를 갱신합니다
  async function updateNavIndicator() {
    await tick();
    if (!sideNavEl || navActiveIndex < 0) {
      navIndicatorReady = false;
      return;
    }

    const links = sideNavEl.querySelectorAll("a");
    const activeLink = links[navActiveIndex];
    if (!activeLink) return;

    const navRect = sideNavEl.getBoundingClientRect();
    const linkRect = activeLink.getBoundingClientRect();
    const x = linkRect.left - navRect.left;
    const y = linkRect.top - navRect.top;
    navIndicatorStyle = `width: ${linkRect.width}px; height: ${linkRect.height}px; transform: translate3d(${x}px, ${y}px, 0);`;
    navIndicatorReady = true;
  }

  function bindSideNav(node) {
    sideNavEl = node;
    const onResize = () => updateNavIndicator();
    const resizeObserver = typeof ResizeObserver !== "undefined" ? new ResizeObserver(onResize) : null;
    resizeObserver?.observe(node);
    window.addEventListener("resize", onResize);
    updateNavIndicator();

    return {
      destroy() {
        resizeObserver?.disconnect();
        window.removeEventListener("resize", onResize);
        if (sideNavEl === node) sideNavEl = null;
      }
    };
  }

  $: if (authChecked && route && sideNavEl) {
    updateNavIndicator();
  }

  // 클라이언트 라우팅으로 메뉴 전환 시 스와이프 애니메이션을 보여줍니다
  function navigateTo(path, event) {
    event?.preventDefault();
    const next = path.replace(/\/$/, "") || "/";
    if (next === route) return;

    slideDirection = resolveSlideDirection(route, next);
    route = next;
    history.pushState({ route: next }, "", aiExtensionUrl(next));
    afterRouteChange(next);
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

  // 임시저장 목록 시각을 표시합니다
  function formatDraftTime(ts) {
    if (!ts) return "";
    return new Date(ts * 1000).toLocaleString("ko-KR", {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit"
    });
  }

  // 현재 도구 화면(생성/수정)에 해당하는 임시저장 종류를 반환합니다
  function currentDraftType() {
    return route === "/append" ? "append" : "generate";
  }

  // 현재 화면이 서버 임시저장을 지원하는지 확인합니다
  function supportsServerDraft() {
    return route === "/" || route === "/append";
  }

  // 현재 도구 종류의 서버 임시저장 목록을 불러옵니다 (생성/수정 별개 관리)
  async function fetchServerDrafts() {
    try {
      const url = aiExtensionUrl(`/drafts?draft_type=${currentDraftType()}`);
      const response = await fetch(url, { credentials: "include" });
      if (!response.ok) return;
      serverDrafts = await response.json();
    } catch (_) {}
  }

  // 임시저장 이미지를 File 객체로 변환합니다
  async function draftImageToFile(draftId, image) {
    const response = await fetch(aiExtensionUrl(`/drafts/${draftId}/images/${image.image_id}`), {
      credentials: "include"
    });
    if (!response.ok) throw new Error("이미지를 불러오지 못했습니다.");
    const blob = await response.blob();
    return new File([blob], image.filename, { type: image.mime || blob.type || "image/jpeg" });
  }

  // 임시저장 이미지를 폼 파일 입력으로 변환합니다 (AI 이미지 / 대표 이미지 분리)
  async function draftImagesToFiles(draft) {
    const aiFiles = [];
    let representative = [];
    for (const image of draft.images || []) {
      const file = await draftImageToFile(draft.draft_id, image);
      if (image.role === "representative") representative = [file];
      else aiFiles.push(file);
    }
    return { aiFiles, representative };
  }

  // 기존 문서 수정(append) 임시저장을 폼에 적용합니다
  async function applyAppendDraft(draft) {
    appendPageTitle = draft.page_title || "";
    appendText = draft.text || "";
    appendInstruction = draft.instruction || "";
    activeAppendDraftId = draft.draft_id;

    const { aiFiles, representative } = await draftImagesToFiles(draft);
    selectedFiles = aiFiles;
    representativeFiles = representative;
  }

  // 서버 임시저장을 폼에 적용합니다
  async function applyServerDraft(draft) {
    if ((draft.draft_type || "generate") === "append") {
      await applyAppendDraft(draft);
      return;
    }

    const templateNames = templates.map((item) => item.name);
    if (draft.template_name && templateNames.includes(draft.template_name)) {
      if (isBlockedTemplateName(draft.template_name)) {
        templateName = "";
        templateCustom = "";
      } else {
        templateName = draft.template_name;
        templateCustom = "";
      }
    } else if (draft.template_name) {
      if (isBlockedTemplateName(draft.template_custom || draft.template_name)) {
        templateName = "";
        templateCustom = "";
      } else {
        templateName = "__custom__";
        templateCustom = draft.template_custom || draft.template_name;
      }
    } else {
      templateName = "";
      templateCustom = "";
    }

    pageTitle = draft.page_title || "";
    text = draft.text || "";
    activeServerDraftId = draft.draft_id;

    const { aiFiles, representative } = await draftImagesToFiles(draft);
    selectedFiles = aiFiles;
    representativeFiles = representative;
  }

  // 임시저장함 패널을 엽니다
  async function openDraftPanel() {
    draftPanelOpen = true;
    draftLoading = true;
    await fetchServerDrafts();
    draftLoading = false;
  }

  // FormData에 현재 도구 폼 값을 채웁니다 (생성/수정 별개)
  function buildDraftFormData() {
    const formData = new FormData();
    if (route === "/append") {
      formData.set("draft_type", "append");
      if (activeAppendDraftId) formData.set("draft_id", activeAppendDraftId);
      formData.set("page_title", appendPageTitle || "");
      formData.set("text", appendText || "");
      formData.set("instruction", appendInstruction || "");
      formData.set("label", appendPageTitle.trim() || "제목 없음");
    } else {
      let selectedTemplate = templateName;
      if (selectedTemplate === "__custom__") {
        selectedTemplate = templateCustom.trim();
      }
      formData.set("draft_type", "generate");
      if (activeServerDraftId) formData.set("draft_id", activeServerDraftId);
      formData.set("template_name", selectedTemplate || "");
      formData.set("template_custom", templateCustom || "");
      formData.set("page_title", pageTitle || "");
      formData.set("text", text || "");
      formData.set("label", pageTitle.trim() || "제목 없음");
    }
    selectedFiles.forEach((file) => formData.append("images", file));
    if (representativeFiles[0]) {
      formData.append("representative_image", representativeFiles[0]);
    }
    return formData;
  }

  // 현재 도구(생성/수정) 폼을 서버에 임시저장합니다
  async function saveServerDraft() {
    draftSaving = true;
    draftNotice = "";
    try {
      const response = await fetch(aiExtensionUrl("/drafts"), {
        method: "POST",
        body: buildDraftFormData(),
        credentials: "include"
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        draftNotice = data.error || data.detail || "임시저장에 실패했습니다.";
        return;
      }

      if (route === "/append") {
        activeAppendDraftId = data.draft_id;
      } else {
        activeServerDraftId = data.draft_id;
      }
      draftNotice = "임시저장했습니다.";
      await fetchServerDrafts();
    } catch (_) {
      draftNotice = "서버에 연결할 수 없습니다.";
    } finally {
      draftSaving = false;
    }
  }

  // 서버 임시저장을 불러옵니다
  async function loadServerDraft(draftId) {
    draftLoading = true;
    draftNotice = "";
    try {
      const response = await fetch(aiExtensionUrl(`/drafts/${draftId}`), { credentials: "include" });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        draftNotice = data.error || data.detail || "임시저장을 불러오지 못했습니다.";
        return;
      }

      const targetRoute = (data.draft_type || "generate") === "append" ? "/append" : "/";
      if (route !== targetRoute) {
        navigateTo(targetRoute, null);
      }
      await applyServerDraft(data);
      draftPanelOpen = false;
      draftNotice = `"${data.label}" 임시저장을 불러왔습니다.`;
    } catch (_) {
      draftNotice = "임시저장을 불러오지 못했습니다.";
    } finally {
      draftLoading = false;
    }
  }

  // 서버 임시저장을 삭제합니다
  async function deleteServerDraft(draftId) {
    if (!confirm("이 임시저장을 삭제할까요?")) return;
    draftLoading = true;
    try {
      const response = await fetch(aiExtensionUrl(`/drafts/${draftId}`), {
        method: "DELETE",
        credentials: "include"
      });
      if (!response.ok) {
        draftNotice = "삭제에 실패했습니다.";
        return;
      }
      if (activeServerDraftId === draftId) {
        activeServerDraftId = null;
      }
      if (activeAppendDraftId === draftId) {
        activeAppendDraftId = null;
      }
      await fetchServerDrafts();
    } catch (_) {
      draftNotice = "삭제에 실패했습니다.";
    } finally {
      draftLoading = false;
    }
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
      progress: 6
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
      queueId: data.queueId || data.queue_id || status.queueId || ""
    };
    submitBusy = false;
    if (data.hintDraftSave) {
      triggerDraftSaveHint();
    }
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
  async function fetchAdminJobError(queueId) {
    try {
      const response = await fetch(aiExtensionUrl(`/admin/queue/jobs/${queueId}`));
      const job = await response.json();
      if (response.ok) return job.error || "";
    } catch (_) {}
    return "";
  }

  async function retryAdminQueueJob(queueId) {
    if (!queueId || adminQueueRetryId) return;
    adminQueueError = "";
    adminQueueRetryId = queueId;
    const job = adminQueueJobs.find((item) => item.queue_id === queueId);
    const summary = job ? queueJobSummary(job) : queueId;
    resetStatus(`재시도 중 — ${summary}`);
    try {
      const response = await fetch(aiExtensionUrl(`/admin/queue/jobs/${queueId}/retry`), { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || data.detail || "재시도에 실패했습니다.");
      if (!data.task_id) throw new Error("task_id가 없습니다.");
      pollTaskStatus(data.task_id, data.queue_id || queueId, { forAdmin: true });
    } catch (error) {
      adminQueueRetryId = "";
      const message = `재시도 오류: ${error.message}`;
      setError(message);
      adminQueueError = message;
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
      setError(`${errorPrefix}: ${error.message}`, { hintDraftSave: true });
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

  // 사용자에게 보여줄 작업 상태 문구를 반환합니다
  function userStatusText(data) {
    if (data.status === "FAILURE") return userFailureMessage();
    if (data.status === "SUCCESS") return "작업이 완료되었습니다";
    if (data.status === "PENDING") return "작업을 준비하고 있습니다...";
    if (data.status === "STARTED") return "문서 생성을 시작했습니다...";
    if (data.status === "RETRY") return "일시적인 오류가 있어 다시 시도하고 있습니다...";
    if (data.step === "model_switch" || data.message === "모델을 변경합니다") {
      return "모델을 변경합니다";
    }

    const stepMessages = {
      start: "작업을 시작합니다...",
      validate: "입력 내용을 확인하고 있습니다...",
      url_fetch: "URL을 불러오고 있습니다...",
      fetch_page: "위키 문서를 불러오고 있습니다...",
      templatedata: "틀 정보를 확인하고 있습니다...",
      dc_fetch: "게시글을 불러오고 있습니다...",
      dc_parse: "게시글을 분석하고 있습니다...",
      dc_images: "이미지를 처리하고 있습니다...",
      ai_extract: "AI가 문서 내용을 작성하고 있습니다...",
      ai_transform: "AI가 위키 형식으로 변환하고 있습니다...",
      ai_append: "AI가 문서를 수정하고 있습니다...",
      wiki_upload: "위키에 업로드하고 있습니다...",
      done: "완료되었습니다"
    };

    return stepMessages[data.step] || "처리 중입니다...";
  }

  // Celery 작업 상태를 주기적으로 조회합니다
  async function pollTaskStatus(taskId, queueId = "", options = {}) {
    const forAdmin = options.forAdmin === true;
    try {
      const response = await fetch(aiExtensionUrl(`/status/${taskId}`));
      const data = await response.json();
      const activeQueueId = data.queue_id || queueId || status.queueId || "";
      const level = data.level || (data.status === "FAILURE" ? "error" : "info");

      status = {
        ...status,
        visible: true,
        text: forAdmin && data.status === "FAILURE"
          ? "재시도 작업이 실패했습니다"
          : userStatusText(data),
        level,
        badge:
          data.status === "SUCCESS" ? "완료" :
          data.status === "FAILURE" ? "실패" :
          data.status === "RETRY" ? "재시도" :
          "진행 중",
        progress: progressFor(data),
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
          wikiLabel: data.result?.draft ? "위키 편집 화면 열기" : "편집한 문서 보러가기",
          sourceUrl: data.result?.source_url || "",
          queueId: activeQueueId
        };
        submitBusy = false;
        if (forAdmin) {
          adminQueueRetryId = "";
          await loadAdminQueue();
        } else {
          if (DRAFT_BY_ROUTE[route]) clearDraft(DRAFT_BY_ROUTE[route]);
          const finishedDraftId = route === "/append" ? activeAppendDraftId : activeServerDraftId;
          if (finishedDraftId) {
            fetch(aiExtensionUrl(`/drafts/${finishedDraftId}`), {
              method: "DELETE",
              credentials: "include"
            }).finally(() => {
              if (route === "/append") activeAppendDraftId = null;
              else activeServerDraftId = null;
              fetchServerDrafts();
            });
          }
        }
      } else if (data.status === "FAILURE") {
        if (forAdmin) {
          let failureMsg = data.last_error || data.error;
          if (!failureMsg && activeQueueId) {
            failureMsg = await fetchAdminJobError(activeQueueId);
          }
          setError(failureMsg || "재시도 작업이 실패했습니다.", { queueId: activeQueueId });
          adminQueueRetryId = "";
          await loadAdminQueue();
        } else {
          setError(userFailureMessage(), { hintDraftSave: true });
        }
      } else {
        window.setTimeout(() => pollTaskStatus(taskId, activeQueueId, options), 2000);
      }
    } catch (error) {
      if (forAdmin) {
        adminQueueRetryId = "";
        const message = `상태 조회 오류: ${error.message}`;
        setError(message);
        adminQueueError = message;
      } else {
        setError(`상태 조회 오류: ${error.message}`, { hintDraftSave: true });
      }
    }
  }

  // 서버에서 위키 틀 목록을 불러옵니다
  async function loadTemplates() {
    try {
      const response = await fetch(aiExtensionUrl("/templates"));
      templates = (await response.json()).filter((item) => !isBlockedTemplateName(item.name));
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
      const authPath =
        route === "/login" ? "/auth/me?bootstrap=false" : "/auth/me";
      const response = await fetch(aiExtensionUrl(authPath), {
        credentials: "include",
      });
      if (response.status === 401 && route !== "/login") {
        const next = encodeURIComponent(window.location.pathname + window.location.search);
        window.location.replace(aiExtensionUrl(`/login?next=${next}`));
        return;
      }
      if (response.ok) {
        authUser = await response.json();
        if (!authUser.is_approved && route !== "/login") {
          authChecked = true;
          return;
        }
        navItems = buildNavItems(authUser.is_queue_admin);
        swipeableRoutes = authUser.is_queue_admin ? ["/", "/dcimport", "/append"] : ["/", "/append"];
        const safeRoute = guardRestrictedRoute(route);
        if (safeRoute !== route) {
          route = safeRoute;
          history.replaceState({ route: safeRoute }, "", aiExtensionUrl(safeRoute));
        }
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
  onMount(() => {
    const onPopState = () => {
      let next = guardRestrictedRoute(currentRoute());
      if (next === route) return;
      slideDirection = resolveSlideDirection(route, next);
      route = next;
      afterRouteChange(next);
    };

    window.addEventListener("popstate", onPopState);

    (async () => {
      theme = applyTheme(resolveInitialTheme());
      await checkAuth();
      if (route !== "/login") {
        loadTemplates();
        loadLimits();
        if (route === "/admin/queue" && authUser?.is_queue_admin) {
          loadAdminQueue();
        }
        fetchServerDrafts();
        const generateDraft = loadDraft("generate");
        if (generateDraft) {
          templateName = generateDraft.templateName || templateName;
          templateCustom = generateDraft.templateCustom || templateCustom;
          pageTitle = generateDraft.pageTitle || pageTitle;
          text = generateDraft.text || text;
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
    })();

    return () => window.removeEventListener("popstate", onPopState);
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
        const data = await response.json();
        if (!data.is_approved) {
          authUser = data;
          authChecked = true;
          return;
        }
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

  function syncRepresentativeFiles() {
    const incoming = Array.from(repImageInput?.files || []);
    if (incoming.length > 0) {
      representativeFiles = [incoming[0]];
    }
  }

  function setDroppedRepresentativeFiles(files) {
    const incoming = Array.from(files).filter((f) => f.type.startsWith("image/"));
    if (incoming.length > 0) {
      representativeFiles = [incoming[0]];
    }
  }

  function removeRepresentativeFile(index) {
    representativeFiles = representativeFiles.filter((_, i) => i !== index);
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
        alert("틀 이름을 입력하세요.");
        return;
      }
    }
    if (!selectedTemplate) {
      alert("틀을 선택하세요.");
      return;
    }
    if (isBlockedTemplateName(selectedTemplate)) {
      alert(blockedTemplateMessage(selectedTemplate));
      return;
    }
    if (!pageTitle.trim()) {
      alert("위키 문서 제목을 입력하세요.");
      return;
    }
    if (!text.trim() && selectedFiles.length === 0) {
      alert("텍스트 정보 또는 AI 전송 이미지 중 하나 이상을 입력해 주세요.");
      return;
    }

    saveDraft("generate", { templateName: selectedTemplate, templateCustom, pageTitle, text });
    const formData = new FormData();
    formData.set("template_name", selectedTemplate);
    formData.set("page_title", pageTitle);
    formData.set("text", text);
    selectedFiles.forEach((file) => formData.append("images", file));
    if (representativeFiles[0]) {
      formData.append("representative_image", representativeFiles[0]);
    }
    await submitTask("/generate", { method: "POST", body: formData }, {
      busyMessage: "데이터를 전송하고 있습니다...",
      errorPrefix: "서버 연결 오류"
    });
    selectedFiles = [];
    representativeFiles = [];
  }

  // 디시인사이드 import 폼을 제출합니다
  async function submitDcImport(event) {
    event.preventDefault();
    if (!dcTemplate) {
      alert("틀을 선택하세요.");
      return;
    }
    if (isBlockedTemplateName(dcTemplate)) {
      alert(blockedTemplateMessage(dcTemplate));
      return;
    }
    if (!dcPageTitle.trim()) {
      alert("위키 문서 제목을 입력하세요.");
      return;
    }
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
      { busyMessage: "URL을 전송하고 있습니다..." }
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
    syncRepresentativeFiles();
    if (selectedFiles.length > maxImages) {
      alert(`이미지는 최대 ${maxImages}장까지만 업로드할 수 있습니다.`);
      return;
    }
    if (!appendText.trim() && selectedFiles.length === 0 && representativeFiles.length === 0 && !appendInstruction.trim()) {
      alert("추가할 내용, 이미지, 지시사항 중 하나 이상이 필요합니다.");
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
    if (representativeFiles[0]) {
      formData.append("representative_image", representativeFiles[0]);
    }
    await submitTask("/append", { method: "POST", body: formData }, {
      busyMessage: "데이터를 전송하고 있습니다..."
    });
    selectedFiles = [];
    representativeFiles = [];
  }
</script>

<svelte:head>
  <title>
    {route === "/login" ? "AI Extension - 로그인" : route === "/dcimport" ? "AI Extension - 디시 import" : route === "/append" ? "AI Extension - 문서 추가" : route === "/admin/queue" ? "AI Extension - 실패 대기열" : route === "/admin/dashboard" ? "AI Extension - 운영자 대시보드" : "AI Extension - 문서 생성"}
  </title>
</svelte:head>

{#if route === "/login"}
  <div class="floating-actions">
    <a class="wiki-back-btn wiki-back-btn-floating" href={wikiHome}>sffwiki로 돌아가기</a>
    <ThemeToggleButton {theme} floating on:click={toggleTheme} />
  </div>
  <main class="login-page">
    <section class="login-panel">
      <a class="brand-logo" href={wikiHome}>
        <img class="brand-logo-icon" src={logoUrl} alt="" width="50" height="50" />
        <span class="brand-logo-wordmark">sffwiki</span>
      </a>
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
{:else if authChecked && authUser && !authUser.is_approved}
  <main class="login-page">
    <section class="login-panel">
      <a class="brand-logo" href={wikiHome}>
        <img class="brand-logo-icon" src={logoUrl} alt="" width="50" height="50" />
        <span class="brand-logo-wordmark">sffwiki</span>
      </a>
      <h1>승인 대기 중</h1>
      <p class="lede">
        <strong>{authUser.username}</strong> 계정은 가입이 완료되었지만, 운영자 승인 전까지 AI Extension을 사용할 수 없습니다.
      </p>
      <p class="fineprint">승인 후 다시 로그인하거나 페이지를 새로고침하세요.</p>
      <div class="form-grid">
        <a class="primary-action wiki-back-btn" href={wikiHome}>위키로 돌아가기</a>
        <button type="button" on:click={logout}>로그아웃</button>
      </div>
    </section>
  </main>
{:else if !authChecked}
  <main class="login-page">
    <section class="login-panel">
      <p class="lede">불러오는 중...</p>
    </section>
  </main>
{:else if !authUser}
  <div class="floating-actions">
    <a class="wiki-back-btn wiki-back-btn-floating" href={wikiHome}>sffwiki로 돌아가기</a>
    <ThemeToggleButton {theme} floating on:click={toggleTheme} />
  </div>
  <main class="login-page">
    <section class="login-panel">
      <a class="brand-logo" href={wikiHome}>
        <img class="brand-logo-icon" src={logoUrl} alt="" width="50" height="50" />
        <span class="brand-logo-wordmark">sffwiki</span>
      </a>
      <h1>AI Extension 로그인</h1>
      <p class="lede">세션이 만료되었습니다. 다시 로그인해 주세요.</p>
      <a class="primary-action" href={aiExtensionUrl("/login")}>로그인 화면으로 이동</a>
    </section>
  </main>
{:else if authChecked}
  <div class="app-shell">
    <aside class="wiki-rail" aria-label="도구 내비게이션">
      <div class="rail-top">
        <a class="site-wordmark" href={aiExtensionUrl("/")}>
          <img class="site-logo-icon" src={logoUrl} alt="" width="40" height="40" />
          <span class="site-wordmark-title">sffwiki AI Extension</span>
        </a>
        <ThemeToggleButton {theme} on:click={toggleTheme} />
      </div>

      {#if authUser}
        <div class="user-card">
          <p class="user-card-name" title={authUser.username}>{authUser.username}</p>
          <button type="button" class="user-logout-btn" on:click={logout}>로그아웃</button>
          <div class="user-card-actions">
            <button type="button" class="draft-list-btn" on:click={openDraftPanel}>
              보관함{serverDrafts.length ? ` (${serverDrafts.length})` : ""}
            </button>
            <button
              type="button"
              class="draft-save-btn"
              class:draft-save-btn-blink={draftSaveBlink}
              on:animationend={onDraftSaveBlinkEnd}
              on:click={saveServerDraft}
              disabled={draftSaving}
            >
              {draftSaving ? "저장 중" : "임시저장"}
            </button>
          </div>
        </div>
      {/if}

      <nav class="side-nav" use:bindSideNav>
        <div
          class="side-nav-indicator"
          class:side-nav-indicator-ready={navIndicatorReady}
          style={navIndicatorStyle}
          aria-hidden="true"
        ></div>
        {#each navItems as item}
          <a
            class:active={route === item.path}
            href={aiExtensionUrl(item.path)}
            on:click={(event) => navigateTo(item.path, event)}
          >
            {item.label}
          </a>
        {/each}
      </nav>
    </aside>

    <main class="workspace">
      <div
        class="workspace-stage"
        role="region"
        aria-label="문서 작업 화면"
        on:touchstart={onTouchStart}
        on:touchend={onTouchEnd}
        on:touchcancel={() => {
          swipeTracking = false;
        }}
      >
        {#key route}
          <div
            class="route-view"
            in:swipeIn={{ direction: slideDirection, duration: motionDuration }}
            out:swipeOut={{ direction: slideDirection, duration: motionDuration }}
          >
            <header class="page-header">
              <div>
                <h1>{route === "/dcimport" ? "디시인사이드 import" : route === "/append" ? "기존 문서 수정" : route === "/admin/queue" ? "실패 대기열" : route === "/admin/bot-drafts" ? "봇 수집 초안" : route === "/admin/dashboard" ? "운영자 대시보드" : "새 위키 문서 생성"}</h1>
              </div>
              <div class="header-actions">
                <a class="wiki-back-btn" href={wikiHome}>sffwiki로 돌아가기</a>
              </div>
            </header>

            {#if route === "/admin/dashboard"}
        <AdminDashboard {aiExtensionUrl} />
      {:else if route === "/admin/bot-drafts"}
        <BotDrafts {aiExtensionUrl} />
      {:else if route === "/admin/queue"}
        <section class="tool-layout">
        <div class="tool-panel admin-queue">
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
                    <button
                      class="primary-action"
                      type="button"
                      on:click={() => retryAdminQueueJob(job.queue_id)}
                      disabled={!!adminQueueRetryId}
                    >
                      {adminQueueRetryId === job.queue_id ? "재시도 중..." : "다시 시도"}
                    </button>
                    <button class="danger-action" type="button" on:click={() => deleteAdminQueueJob(job.queue_id)}>
                      삭제
                    </button>
                  </div>
                </article>
              {/each}
            </div>
          {/if}
        </div>
        <StatusPanel {status} />
        </section>
      {:else if route === "/dcimport" && authUser?.is_queue_admin}
        <section class="tool-layout">
          <form class="tool-panel form-grid" on:submit={submitDcImport}>
            <label class="full">
              <span>디시 글 URL *</span>
              <input bind:value={dcUrl} type="url" required placeholder="https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1626743" />
              <small> DCinside 게시글의 URL을 지원합니다.</small>
            </label>

            <label>
              <span>틀 *</span>
              <select bind:value={dcTemplate} required>
                <option value="" disabled>틀을 선택하세요</option>
                {#each templates as template}
                  <option value={template.name}>{template.name}{template.source === "wiki" ? "" : " (로컬)"}</option>
                {/each}
              </select>
              <small>문서 주제에 맞는 틀을 지정합니다. (예: GPU)</small>
            </label>

            <label>
              <span>위키 문서 제목 *</span>
              <input bind:value={dcPageTitle} type="text" required placeholder="예: ASUS PROART 지포스 RTX5090 OC D7 32GB" />
              <small>커뮤니티 글 제목이 아니라, 만들 위키 문서의 주제를 입력합니다.</small>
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
              <small>기존에 존재하는 위키 문서를 선택하세요. (본문·틀·분류 등 모든 네임스페이스)</small>
            </label>

            <label class="full">
              <span>추가·반영할 내용 <small class="optional-label">(선택)</small></span>
              <textarea bind:value={appendText} rows="7" placeholder="문서에 반영할 새 정보를 적어주세요. 비워 두고 지시사항만으로 기존 문서를 고칠 수도 있습니다."></textarea>
              <small class:over={appendText.length > maxAppendText}>{appendText.length.toLocaleString()} / {maxAppendText.toLocaleString()}자</small>
            </label>

            <label class="full">
              <span>지시사항 <small class="optional-label">(선택)</small></span>
              <textarea bind:value={appendInstruction} rows="4" placeholder="예: 성능 비교 섹션을 새로 써줘 / 오래된 스펙 문단을 최신 정보로 바꿔줘 / 빈 정보칸을 본문 내용으로 채워줘"></textarea>
            </label>

            <FileDropzone
              bind:imageInput
              bind:selectedFiles
              bind:dragActive
              {maxImages}
              label="추가할 이미지"
              addLabel="이미지 추가"
              {syncFiles}
              {setDroppedFiles}
              {removeFile}
            />

            <FileDropzone
              bind:imageInput={repImageInput}
              bind:selectedFiles={representativeFiles}
              bind:dragActive={repDragActive}
              maxImages={1}
              label="대표 사진 넣기"
              addLabel="대표 사진"
              syncFiles={syncRepresentativeFiles}
              setDroppedFiles={setDroppedRepresentativeFiles}
              removeFile={removeRepresentativeFile}
            />

            <p class="full append-note">AI가 기존 문서 전체(본문·인포박스·섹션)를 지시에 맞게 수정합니다. 추가 내용·이미지·지시사항 중 하나만 있어도 됩니다. 업로드한 대표 사진은 인포박스 사진 필드에 반영되고, 추가 이미지는 갤러리 섹션으로 붙습니다.</p>

            <button class="primary-action" type="submit" disabled={submitBusy}>{submitBusy ? "처리 중..." : "문서 수정 시작"}</button>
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
              <span>위키 문서 제목 *</span>
              <input bind:value={pageTitle} type="text" required placeholder="저장할 미디어위키 문서의 제목" />
              <small>이 제목으로 위키 페이지가 생성됩니다.</small>
            </label>

            <label class="full">
              <span>텍스트 정보</span>
              <textarea bind:value={text} rows="8" placeholder="제품·인물·대상에 대한 설명을 적어주세요. AI 전송 이미지와 함께 분석됩니다."></textarea>
              <small class:over={text.length > maxText}>{text.length.toLocaleString()} / {maxText.toLocaleString()}자</small>
            </label>

            <FileDropzone
              bind:imageInput
              bind:selectedFiles
              bind:dragActive
              {maxImages}
              label="AI에 전송할 이미지"
              addLabel="이미지 추가"
              {syncFiles}
              {setDroppedFiles}
              {removeFile}
            />

            <FileDropzone
              bind:imageInput={repImageInput}
              bind:selectedFiles={representativeFiles}
              bind:dragActive={repDragActive}
              maxImages={1}
              label="대표 사진 넣기"
              addLabel="대표 사진"
              syncFiles={syncRepresentativeFiles}
              setDroppedFiles={setDroppedRepresentativeFiles}
              removeFile={removeRepresentativeFile}
            />

            <button class="primary-action" type="submit" disabled={submitBusy}>{submitBusy ? "처리 중..." : "문서 생성 시작"}</button>
          </form>

          <StatusPanel {status} />
        </section>
            {/if}
          </div>
        {/key}
      </div>
    </main>

    {#if authUser?.is_approved}
      <nav class="mobile-tab-nav" aria-label="도구 내비게이션">
        {#each navItems as item}
          <a
            class:active={route === item.path}
            href={aiExtensionUrl(item.path)}
            on:click={(event) => navigateTo(item.path, event)}
          >
            <span class="mobile-nav-icon" aria-hidden="true">
              {#if item.path === "/"}
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="12" y1="18" x2="12" y2="12"/><line x1="9" y1="15" x2="15" y2="15"/></svg>
              {:else if item.path === "/dcimport"}
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
              {:else if item.path === "/append"}
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"/></svg>
              {:else}
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>
              {/if}
            </span>
            <span class="mobile-nav-label">{item.shortLabel || item.label}</span>
          </a>
        {/each}
      </nav>
    {/if}

    {#if draftPanelOpen}
      <div class="draft-overlay" role="presentation" on:click={() => { draftPanelOpen = false; }}></div>
      <section class="draft-panel" aria-label="임시저장함">
        <header class="draft-panel-head">
          <div>
            <h2>임시저장함 · {route === "/append" ? "기존 문서 수정" : "새 문서 생성"}</h2>
            <p>계정에 저장된 {route === "/append" ? "기존 문서 수정" : "새 문서 생성"} 초안입니다. 생성과 수정 초안은 별개로 관리되며 다른 기기에서도 불러올 수 있습니다.</p>
          </div>
          <button type="button" class="draft-panel-close" on:click={() => { draftPanelOpen = false; }} aria-label="닫기">×</button>
        </header>

        {#if draftNotice}
          <div class="notice info draft-notice">{draftNotice}</div>
        {/if}

        {#if draftLoading}
          <p class="draft-empty">불러오는 중...</p>
        {:else if !serverDrafts.length}
          <p class="draft-empty">저장된 임시저장이 없습니다.</p>
        {:else}
          <ul class="draft-list">
            {#each serverDrafts as draft}
              <li class="draft-card">
                <div>
                  <strong>{draft.label}</strong>
                  <span>{draft.image_count}장 · {formatDraftTime(draft.updated_at)}</span>
                  {#if draft.page_title}
                    <small>{draft.page_title}</small>
                  {/if}
                </div>
                <div class="draft-card-actions">
                  <button type="button" class="secondary-action" on:click={() => loadServerDraft(draft.draft_id)}>불러오기</button>
                  <button type="button" class="danger-action" on:click={() => deleteServerDraft(draft.draft_id)}>삭제</button>
                </div>
              </li>
            {/each}
          </ul>
        {/if}
      </section>
    {/if}
  </div>
{/if}
