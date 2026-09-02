<script>
  /**
   * AI Extension 셸 — 라우팅, 인증, 임시저장, 작업 제출·상태 폴링을 담당한다.
   *
   * 화면 조각은 각 컴포넌트(*.svelte)로, 순수 로직은 lib/*.js로 분리해 두었다.
   */
  import { onMount } from "svelte";

  import AdminDashboard from "./AdminDashboard.svelte";
  import AdminQueuePanel from "./AdminQueuePanel.svelte";
  import AppendForm from "./AppendForm.svelte";
  import BotDrafts from "./BotDrafts.svelte";
  import DcImportForm from "./DcImportForm.svelte";
  import DraftPanel from "./DraftPanel.svelte";
  import GenerateForm from "./GenerateForm.svelte";
  import LoginScreen from "./LoginScreen.svelte";
  import MobileTabNav from "./MobileTabNav.svelte";
  import PendingApprovalScreen from "./PendingApprovalScreen.svelte";
  import SessionExpiredScreen from "./SessionExpiredScreen.svelte";
  import SideNav from "./SideNav.svelte";
  import ThemeToggleButton from "./ThemeToggleButton.svelte";
  import { aiExtensionUrl, errorMessage, fetchJson } from "./lib/api.js";
  import { queueJobSummary } from "./lib/format.js";
  import { firstFileOrKeep, imagesOnly, mergeFiles } from "./lib/imageFiles.js";
  import {
    LOCAL_DRAFT_BY_ROUTE,
    clearLocalDraft,
    loadLocalDraft,
    saveLocalDraft
  } from "./lib/localDrafts.js";
  import {
    ROUTE_ADMIN_BOT_DRAFTS,
    ROUTE_ADMIN_DASHBOARD,
    ROUTE_ADMIN_QUEUE,
    ROUTE_APPEND,
    ROUTE_DCIMPORT,
    ROUTE_HOME,
    ROUTE_LOGIN,
    USER_NAV,
    buildNavItems,
    currentRoute,
    documentTitleFor,
    isAdminOnlyRoute,
    normalizeRoute,
    pageHeadingFor,
    resolveSlideDirection,
    swipeableRoutesFor
  } from "./lib/routes.js";
  import {
    deleteDraft as deleteDraftRequest,
    draftImagesToFiles,
    fetchDraftList,
    loadDraft as loadDraftRequest,
    saveDraft as saveDraftRequest
  } from "./lib/serverDrafts.js";
  import { isSwipeTarget, swipeDirection } from "./lib/swipe.js";
  import { badgeFor, createEmptyStatus, progressFor, userStatusText } from "./lib/taskStatus.js";
  import {
    CUSTOM_TEMPLATE_VALUE,
    blockedTemplateMessage,
    isBlockedTemplateName,
    resolveSelectedTemplate
  } from "./lib/templates.js";
  import { motionDuration, swipeIn, swipeOut } from "./lib/transitions.js";
  import { applyTheme, resolveInitialTheme, toggleTheme as flipTheme } from "./theme.js";

  const wikiHome = `${window.location.origin}/`;
  const logoUrl = aiExtensionUrl("/static/logo-icon.png");

  const SUGGESTION_DEBOUNCE_MS = 300;
  const STATUS_POLL_INTERVAL_MS = 2000;

  // 화면별 실패 안내 문구 (모두 임시저장을 권한다)
  const FAILURE_MESSAGES = {
    [ROUTE_APPEND]: "문서 수정에 실패했습니다. 임시저장 버튼을 눌러 입력 내용을 보관하세요.",
    [ROUTE_DCIMPORT]: "import에 실패했습니다. 임시저장 버튼을 눌러 입력 내용을 보관하세요."
  };
  const DEFAULT_FAILURE_MESSAGE =
    "문서 생성에 실패했습니다. 임시저장 버튼을 눌러 입력 내용을 보관하세요.";

  // ── 화면 상태 ─────────────────────────────────────────────────────────────
  let route = currentRoute();
  let slideDirection = 1;
  let navItems = USER_NAV;
  let swipeableRoutes = swipeableRoutesFor(false);
  let theme = resolveInitialTheme();

  // ── 인증 ──────────────────────────────────────────────────────────────────
  let authUser = null;
  let authChecked = false;
  let loginUsername = "";
  let loginPassword = "";
  let loginError = "";
  let loginBusy = false;

  // ── 새 문서 생성 폼 ───────────────────────────────────────────────────────
  let templates = [];
  let templateName = "";
  let templateCustom = "";
  let pageTitle = "";
  let text = "";
  let maxText = 8000;
  let maxAppendText = 4000;
  let maxImages = 4;

  // ── 이미지 입력 (생성·수정 폼 공용) ───────────────────────────────────────
  let imageInput;
  let selectedFiles = [];
  let dragActive = false;
  let repImageInput;
  let representativeFiles = [];
  let repDragActive = false;

  // ── 디시 import 폼 ────────────────────────────────────────────────────────
  let dcUrl = "";
  let dcTemplate = "";
  let dcInstruction = "";
  let dcPageTitle = "";

  // ── 기존 문서 수정 폼 ─────────────────────────────────────────────────────
  let appendPageTitle = "";
  let appendText = "";
  let appendInstruction = "";
  let suggestions = [];
  let suggestionsVisible = false;
  let suggestionTimer;

  // ── 작업 상태 ─────────────────────────────────────────────────────────────
  let submitBusy = false;
  let activeTaskRoute = null;
  let status = createEmptyStatus();

  // ── 임시저장(보관함) ──────────────────────────────────────────────────────
  let serverDrafts = [];
  let activeServerDraftId = null;
  let activeAppendDraftId = null;
  let draftPanelOpen = false;
  let draftSaving = false;
  let draftLoading = false;
  let draftNotice = "";
  let draftSaveBlink = false;

  // ── 운영자 실패 대기열 ────────────────────────────────────────────────────
  let adminQueueJobs = [];
  let adminQueueLoading = false;
  let adminQueueError = "";
  let adminQueueRetryId = "";

  $: isAdmin = !!authUser?.is_queue_admin;
  $: draftKindLabel = route === ROUTE_APPEND ? "기존 문서 수정" : "새 문서 생성";

  // 스크립트 안에서는 반응형 값이 아직 갱신되지 않았을 수 있어 직접 읽는다
  function isQueueAdmin() {
    return !!authUser?.is_queue_admin;
  }

  function userFailureMessage() {
    return FAILURE_MESSAGES[route] || DEFAULT_FAILURE_MESSAGE;
  }

  // 라이트/다크 테마를 토글하고 위키 skin-theme와 동기화합니다
  function toggleTheme() {
    theme = flipTheme(theme);
  }

  // ── 라우팅 ────────────────────────────────────────────────────────────────

  // 비운영자가 운영자 전용 URL에 접근하면 홈으로 돌립니다
  function guardRestrictedRoute(path) {
    if (authChecked && isAdminOnlyRoute(path) && !isQueueAdmin()) return ROUTE_HOME;
    return path;
  }

  // 라우트 변경 후 필요한 화면 데이터를 불러옵니다
  function afterRouteChange(nextRoute) {
    if (nextRoute === ROUTE_ADMIN_QUEUE && isQueueAdmin()) {
      loadAdminQueue();
    }
    // 생성/수정 보관함은 별개 관리이므로 화면 전환 시 현재 종류 목록을 다시 불러온다
    if (authUser && (nextRoute === ROUTE_HOME || nextRoute === ROUTE_APPEND)) {
      fetchServerDrafts();
    }
    window.scrollTo({ top: 0, behavior: motionDuration ? "smooth" : "auto" });
  }

  // 클라이언트 라우팅으로 화면을 전환합니다
  function goToRoute(next, { push = true } = {}) {
    slideDirection = resolveSlideDirection(route, next);
    route = next;
    if (push) {
      history.pushState({ route: next }, "", aiExtensionUrl(next));
    }
    afterRouteChange(next);
  }

  // 메뉴 링크 클릭을 클라이언트 라우팅으로 처리합니다
  function navigateTo(path, event) {
    event?.preventDefault();
    const next = normalizeRoute(path);
    if (next === route) return;
    goToRoute(next);
  }

  // ── 스와이프 이동 ─────────────────────────────────────────────────────────
  let swipeStartX = 0;
  let swipeStartY = 0;
  let swipeTracking = false;

  // 인접한 메인 메뉴로 스와이프 이동합니다
  function navigateBySwipe(direction) {
    const index = swipeableRoutes.indexOf(route);
    if (index < 0) return;

    const nextIndex = index + direction;
    if (nextIndex < 0 || nextIndex >= swipeableRoutes.length) return;

    slideDirection = direction;
    const next = swipeableRoutes[nextIndex];
    route = next;
    history.pushState({ route: next }, "", aiExtensionUrl(next));
    afterRouteChange(next);
  }

  function onTouchStart(event) {
    const touch = event.touches[0];
    if (!touch) return;
    if (!isSwipeTarget(event.target) || swipeableRoutes.indexOf(route) < 0) return;
    swipeStartX = touch.clientX;
    swipeStartY = touch.clientY;
    swipeTracking = true;
  }

  function onTouchEnd(event) {
    const touch = event.changedTouches[0];
    if (!touch || !swipeTracking) return;
    swipeTracking = false;

    const direction = swipeDirection(swipeStartX, swipeStartY, touch.clientX, touch.clientY);
    if (direction) navigateBySwipe(direction);
  }

  // ── 임시저장 (서버 보관함) ────────────────────────────────────────────────

  // 현재 도구 화면(생성/수정)에 해당하는 임시저장 종류를 반환합니다
  function currentDraftType() {
    return route === ROUTE_APPEND ? "append" : "generate";
  }

  // 임시저장 버튼을 깜빡여 저장을 유도합니다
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

  // 현재 도구 종류의 서버 임시저장 목록을 불러옵니다
  async function fetchServerDrafts() {
    const list = await fetchDraftList(currentDraftType());
    if (list) serverDrafts = list;
  }

  // 임시저장함 패널을 엽니다
  async function openDraftPanel() {
    draftPanelOpen = true;
    draftLoading = true;
    await fetchServerDrafts();
    draftLoading = false;
  }

  function closeDraftPanel() {
    draftPanelOpen = false;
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

  // 임시저장에 담긴 틀 정보를 생성 폼의 select/직접입력 상태로 되돌립니다
  function applyDraftTemplate(draft) {
    const known = templates.some((item) => item.name === draft.template_name);
    if (!draft.template_name) {
      templateName = "";
      templateCustom = "";
      return;
    }
    if (known) {
      const blocked = isBlockedTemplateName(draft.template_name);
      templateName = blocked ? "" : draft.template_name;
      templateCustom = "";
      return;
    }

    const customName = draft.template_custom || draft.template_name;
    if (isBlockedTemplateName(customName)) {
      templateName = "";
      templateCustom = "";
      return;
    }
    templateName = CUSTOM_TEMPLATE_VALUE;
    templateCustom = customName;
  }

  // 새 문서 생성 임시저장을 폼에 적용합니다
  async function applyGenerateDraft(draft) {
    applyDraftTemplate(draft);
    pageTitle = draft.page_title || "";
    text = draft.text || "";
    activeServerDraftId = draft.draft_id;

    const { aiFiles, representative } = await draftImagesToFiles(draft);
    selectedFiles = aiFiles;
    representativeFiles = representative;
  }

  // 서버 임시저장을 종류에 맞는 폼에 적용합니다
  async function applyServerDraft(draft) {
    if ((draft.draft_type || "generate") === "append") {
      await applyAppendDraft(draft);
    } else {
      await applyGenerateDraft(draft);
    }
  }

  // 이미지·대표사진을 포함해 현재 폼 값을 FormData로 만듭니다
  function buildDraftFormData() {
    const formData = new FormData();
    if (route === ROUTE_APPEND) {
      formData.set("draft_type", "append");
      if (activeAppendDraftId) formData.set("draft_id", activeAppendDraftId);
      formData.set("page_title", appendPageTitle || "");
      formData.set("text", appendText || "");
      formData.set("instruction", appendInstruction || "");
      formData.set("label", appendPageTitle.trim() || "제목 없음");
    } else {
      formData.set("draft_type", "generate");
      if (activeServerDraftId) formData.set("draft_id", activeServerDraftId);
      formData.set("template_name", resolveSelectedTemplate(templateName, templateCustom) || "");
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
      const { ok, data } = await saveDraftRequest(buildDraftFormData());
      if (!ok) {
        draftNotice = errorMessage(data, "임시저장에 실패했습니다.");
        return;
      }

      if (route === ROUTE_APPEND) {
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

  // 서버 임시저장을 불러와 해당 화면으로 이동합니다
  async function loadServerDraft(draftId) {
    draftLoading = true;
    draftNotice = "";
    try {
      const { ok, data } = await loadDraftRequest(draftId);
      if (!ok) {
        draftNotice = errorMessage(data, "임시저장을 불러오지 못했습니다.");
        return;
      }

      const targetRoute = (data.draft_type || "generate") === "append" ? ROUTE_APPEND : ROUTE_HOME;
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
      const response = await deleteDraftRequest(draftId);
      if (!response.ok) {
        draftNotice = "삭제에 실패했습니다.";
        return;
      }
      if (activeServerDraftId === draftId) activeServerDraftId = null;
      if (activeAppendDraftId === draftId) activeAppendDraftId = null;
      await fetchServerDrafts();
    } catch (_) {
      draftNotice = "삭제에 실패했습니다.";
    } finally {
      draftLoading = false;
    }
  }

  // 작업이 성공하면 그 작업에 쓰인 임시저장을 정리합니다
  function discardFinishedDraft() {
    const localName = LOCAL_DRAFT_BY_ROUTE[route];
    if (localName) clearLocalDraft(localName);

    const finishedDraftId = route === ROUTE_APPEND ? activeAppendDraftId : activeServerDraftId;
    if (!finishedDraftId) return;

    deleteDraftRequest(finishedDraftId).finally(() => {
      if (route === ROUTE_APPEND) activeAppendDraftId = null;
      else activeServerDraftId = null;
      fetchServerDrafts();
    });
  }

  // ── 작업 상태 ─────────────────────────────────────────────────────────────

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
  function setError(message, { queueId = "", hintDraftSave = false } = {}) {
    status = {
      ...status,
      visible: true,
      text: message,
      level: "error",
      badge: "실패",
      progress: 100,
      failure: message,
      queueId: queueId || status.queueId || ""
    };
    submitBusy = false;
    if (hintDraftSave) triggerDraftSaveHint();
  }

  // API에 작업을 제출하고 상태 폴링을 시작합니다
  async function submitTask(
    url,
    init,
    { busyMessage, errorPrefix = "오류", taskRoute = route } = {}
  ) {
    submitBusy = true;
    resetStatus(busyMessage);
    try {
      const { ok, data } = await fetchJson(url, init);
      if (!ok) throw new Error(data.error || data.message || "작업 등록에 실패했습니다.");
      if (!data.task_id) throw new Error("task_id가 없습니다.");

      activeTaskRoute = taskRoute;
      status = {
        ...status,
        text: "문서 생성을 시작했습니다.",
        badge: "등록됨",
        progress: 10,
        queueId: ""
      };
      pollTaskStatus(data.task_id, data.queue_id || "");
    } catch (error) {
      activeTaskRoute = null;
      setError(`${errorPrefix}: ${error.message}`, { hintDraftSave: true });
    }
  }

  // 작업 성공 시 결과 링크·문구로 상태 패널을 마무리합니다
  function applySuccessStatus(data, queueId) {
    const isDraft = !!data.result?.draft;
    status = {
      ...status,
      level: "success",
      text: isDraft ? "편집 화면에서 내용을 확인한 뒤 저장하세요" : "작업 완료",
      result: data.result,
      wikiUrl: data.result?.url || "",
      wikiLabel: isDraft ? "위키 편집 화면 열기" : "편집한 문서 보러가기",
      sourceUrl: data.result?.source_url || "",
      queueId
    };
    submitBusy = false;
  }

  // 운영자 재시도 작업의 실패 사유를 대기열 레코드에서 찾아봅니다
  async function fetchAdminJobError(queueId) {
    try {
      const { ok, data } = await fetchJson(`/admin/queue/jobs/${queueId}`);
      if (ok) return data.error || "";
    } catch (_) {
      // 실패 사유 조회 실패는 무시하고 기본 문구를 쓴다
    }
    return "";
  }

  // Celery 작업 상태를 주기적으로 조회합니다
  async function pollTaskStatus(taskId, queueId = "", options = {}) {
    const forAdmin = options.forAdmin === true;
    try {
      const { data } = await fetchJson(`/status/${taskId}`);
      const activeQueueId = data.queue_id || queueId || status.queueId || "";

      status = {
        ...status,
        visible: true,
        text:
          forAdmin && data.status === "FAILURE"
            ? "재시도 작업이 실패했습니다"
            : userStatusText(data, userFailureMessage()),
        level: data.level || (data.status === "FAILURE" ? "error" : "info"),
        badge: badgeFor(data.status),
        progress: progressFor(data),
        failure: "",
        queueId: activeQueueId
      };

      if (data.status === "SUCCESS") {
        applySuccessStatus(data, activeQueueId);
        if (forAdmin) {
          adminQueueRetryId = "";
          await loadAdminQueue();
        } else {
          if (activeTaskRoute === ROUTE_HOME) {
            clearGenerateForm();
          }
          discardFinishedDraft();
        }
        activeTaskRoute = null;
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
        activeTaskRoute = null;
      } else {
        window.setTimeout(
          () => pollTaskStatus(taskId, activeQueueId, options),
          STATUS_POLL_INTERVAL_MS
        );
      }
    } catch (error) {
      const message = `상태 조회 오류: ${error.message}`;
      if (forAdmin) {
        adminQueueRetryId = "";
        setError(message);
        adminQueueError = message;
      } else {
        setError(message, { hintDraftSave: true });
      }
      activeTaskRoute = null;
    }
  }

  // ── 운영자 실패 대기열 ────────────────────────────────────────────────────

  // 운영자용 실패 대기열을 불러옵니다
  async function loadAdminQueue() {
    adminQueueLoading = true;
    adminQueueError = "";
    try {
      const { ok, data } = await fetchJson("/admin/queue/jobs");
      if (!ok) throw new Error(data.detail || data.error || "대기열을 불러오지 못했습니다.");
      adminQueueJobs = data;
    } catch (error) {
      adminQueueError = error.message;
      adminQueueJobs = [];
    } finally {
      adminQueueLoading = false;
    }
  }

  // 운영자가 실패 대기열 작업을 재시도합니다
  async function retryAdminQueueJob(queueId) {
    if (!queueId || adminQueueRetryId) return;
    adminQueueError = "";
    adminQueueRetryId = queueId;

    const job = adminQueueJobs.find((item) => item.queue_id === queueId);
    resetStatus(`재시도 중 — ${job ? queueJobSummary(job) : queueId}`);
    try {
      const { ok, data } = await fetchJson(`/admin/queue/jobs/${queueId}/retry`, {
        method: "POST"
      });
      if (!ok) throw new Error(errorMessage(data, "재시도에 실패했습니다."));
      if (!data.task_id) throw new Error("task_id가 없습니다.");
      pollTaskStatus(data.task_id, data.queue_id || queueId, { forAdmin: true });
    } catch (error) {
      adminQueueRetryId = "";
      const message = `재시도 오류: ${error.message}`;
      setError(message);
      adminQueueError = message;
    }
  }

  // 운영자가 실패 대기열 작업을 삭제합니다
  async function deleteAdminQueueJob(queueId) {
    if (!queueId) return;
    if (!window.confirm("이 대기열 항목을 삭제할까요? 저장된 입력 내용도 함께 제거됩니다.")) return;

    adminQueueError = "";
    try {
      const { ok, data } = await fetchJson(`/admin/queue/jobs/${queueId}`, { method: "DELETE" });
      if (!ok) throw new Error(errorMessage(data, "삭제에 실패했습니다."));
      await loadAdminQueue();
    } catch (error) {
      adminQueueError = `삭제 오류: ${error.message}`;
    }
  }

  // ── 초기 데이터 로드 ──────────────────────────────────────────────────────

  // 서버에서 위키 틀 목록을 불러옵니다 (차단된 틀은 제외)
  async function loadTemplates() {
    try {
      const { data } = await fetchJson("/templates");
      templates = data.filter((item) => !isBlockedTemplateName(item.name));
    } catch (error) {
      console.warn("틀 목록 로드 실패:", error);
    }
  }

  // 텍스트·이미지 입력 제한값을 불러옵니다
  async function loadLimits() {
    try {
      const { data } = await fetchJson("/limits");
      maxText = data.max_text_length || maxText;
      maxAppendText = data.max_append_text_length || maxAppendText;
      maxImages = data.max_images || maxImages;
    } catch (_) {
      // 제한값을 못 받아도 기본값으로 계속 동작한다
    }
  }

  // 로그인 상태를 반영해 메뉴·접근 가능한 화면을 갱신합니다
  function applyAuthUser(user) {
    authUser = user;
    navItems = buildNavItems(user.is_queue_admin);
    swipeableRoutes = swipeableRoutesFor(user.is_queue_admin);

    const safeRoute = guardRestrictedRoute(route);
    if (safeRoute !== route) {
      route = safeRoute;
      history.replaceState({ route: safeRoute }, "", aiExtensionUrl(safeRoute));
    }
  }

  // 로그인 후 돌아갈 URL (next 파라미터가 있으면 그곳으로)
  function nextUrlAfterLogin() {
    return new URLSearchParams(window.location.search).get("next") || aiExtensionUrl(ROUTE_HOME);
  }

  // 로그인 여부를 확인하고 필요 시 리다이렉트합니다
  async function checkAuth() {
    try {
      const authPath = route === ROUTE_LOGIN ? "/auth/me?bootstrap=false" : "/auth/me";
      const response = await fetch(aiExtensionUrl(authPath), { credentials: "include" });

      if (response.status === 401 && route !== ROUTE_LOGIN) {
        const next = encodeURIComponent(window.location.pathname + window.location.search);
        window.location.replace(aiExtensionUrl(`/login?next=${next}`));
        return;
      }
      if (!response.ok) return;

      const user = await response.json();
      if (!user.is_approved && route !== ROUTE_LOGIN) {
        authUser = user;
        authChecked = true;
        return;
      }

      applyAuthUser(user);
      if (route === ROUTE_LOGIN) {
        window.location.href = nextUrlAfterLogin();
      }
    } catch (_) {
      authUser = null;
    } finally {
      authChecked = true;
    }
  }

  // 브라우저에 남아 있던 마지막 입력을 각 폼에 되돌립니다
  function restoreLocalDrafts() {
    const generateDraft = loadLocalDraft("generate");
    if (generateDraft) {
      templateName = generateDraft.templateName || templateName;
      templateCustom = generateDraft.templateCustom || templateCustom;
      pageTitle = generateDraft.pageTitle || pageTitle;
      text = generateDraft.text || text;
    }

    const appendDraft = loadLocalDraft("append");
    if (appendDraft) {
      appendPageTitle = appendDraft.appendPageTitle || appendPageTitle;
      appendText = appendDraft.appendText || appendText;
      appendInstruction = appendDraft.appendInstruction || appendInstruction;
    }

    const dcDraft = loadLocalDraft("dcimport");
    if (dcDraft) {
      dcUrl = dcDraft.dcUrl || dcUrl;
      dcTemplate = dcDraft.dcTemplate || dcTemplate;
      dcInstruction = dcDraft.dcInstruction || dcInstruction;
      dcPageTitle = dcDraft.dcPageTitle || dcPageTitle;
    }
  }

  // 마운트 시 인증·설정·입력 백업을 복원합니다
  onMount(() => {
    const onPopState = () => {
      const next = guardRestrictedRoute(currentRoute());
      if (next === route) return;
      goToRoute(next, { push: false });
    };

    window.addEventListener("popstate", onPopState);

    (async () => {
      theme = applyTheme(resolveInitialTheme());
      await checkAuth();
      if (route === ROUTE_LOGIN) return;

      loadTemplates();
      loadLimits();
      if (route === ROUTE_ADMIN_QUEUE && isQueueAdmin()) {
        loadAdminQueue();
      }
      fetchServerDrafts();
      restoreLocalDrafts();
    })();

    return () => window.removeEventListener("popstate", onPopState);
  });

  // ── 로그인·로그아웃 ───────────────────────────────────────────────────────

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
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        loginError = data.detail || "로그인에 실패했습니다.";
        return;
      }

      const data = await response.json();
      if (!data.is_approved) {
        authUser = data;
        authChecked = true;
        return;
      }
      window.location.href = nextUrlAfterLogin();
    } catch (_) {
      loginError = "서버에 연결할 수 없습니다.";
    } finally {
      loginBusy = false;
    }
  }

  async function logout() {
    await fetch(aiExtensionUrl("/auth/logout"), { method: "POST" });
    window.location.href = aiExtensionUrl(ROUTE_LOGIN);
  }

  // ── 이미지 입력 ───────────────────────────────────────────────────────────

  // 파일 선택창에서 고른 파일을 기존 목록에 누적합니다
  function syncFiles() {
    selectedFiles = mergeFiles(selectedFiles, imageInput?.files || [], maxImages);
  }

  // 드래그앤드롭한 이미지를 기존 목록에 누적합니다
  function setDroppedFiles(files) {
    selectedFiles = mergeFiles(selectedFiles, imagesOnly(files), maxImages);
  }

  function removeFile(index) {
    selectedFiles = selectedFiles.filter((_, i) => i !== index);
  }

  function syncRepresentativeFiles() {
    representativeFiles = firstFileOrKeep(representativeFiles, repImageInput?.files || []);
  }

  function setDroppedRepresentativeFiles(files) {
    representativeFiles = firstFileOrKeep(representativeFiles, imagesOnly(files));
  }

  function removeRepresentativeFile(index) {
    representativeFiles = representativeFiles.filter((_, i) => i !== index);
  }

  function clearImageInputs() {
    selectedFiles = [];
    representativeFiles = [];
    if (imageInput) imageInput.value = "";
    if (repImageInput) repImageInput.value = "";
  }

  // 새 문서 생성 폼 입력을 모두 비웁니다 (성공 후 연속 생성용)
  function clearGenerateForm() {
    templateName = "";
    templateCustom = "";
    pageTitle = "";
    text = "";
    clearImageInputs();
    clearLocalDraft("generate");
  }

  // ── 문서 제목 자동완성 ────────────────────────────────────────────────────

  async function loadSuggestions() {
    const query = appendPageTitle.trim();
    if (!query) {
      suggestions = [];
      suggestionsVisible = false;
      return;
    }
    try {
      const { data } = await fetchJson(
        `/pages?prefix=${encodeURIComponent(query)}&limit=10`
      );
      suggestions = data;
      suggestionsVisible = suggestions.length > 0;
    } catch (_) {
      suggestions = [];
      suggestionsVisible = false;
    }
  }

  function scheduleSuggestions() {
    window.clearTimeout(suggestionTimer);
    suggestionTimer = window.setTimeout(loadSuggestions, SUGGESTION_DEBOUNCE_MS);
  }

  // ── 폼 제출 ───────────────────────────────────────────────────────────────

  // 새 문서 생성 폼을 검증합니다. 문제가 있으면 알린 뒤 null을 반환합니다.
  function validateGenerateForm() {
    if (selectedFiles.length > maxImages) {
      alert(`이미지는 최대 ${maxImages}장까지만 업로드할 수 있습니다.`);
      return null;
    }
    if (text.length > maxText) {
      alert(`텍스트는 최대 ${maxText.toLocaleString()}자까지 입력 가능합니다.`);
      return null;
    }

    const selectedTemplate = resolveSelectedTemplate(templateName, templateCustom);
    if (templateName === CUSTOM_TEMPLATE_VALUE && !selectedTemplate) {
      alert("틀 이름을 입력하세요.");
      return null;
    }
    if (!selectedTemplate) {
      alert("틀을 선택하세요.");
      return null;
    }
    if (isBlockedTemplateName(selectedTemplate)) {
      alert(blockedTemplateMessage(selectedTemplate));
      return null;
    }
    if (!pageTitle.trim()) {
      alert("위키 문서 제목을 입력하세요.");
      return null;
    }
    if (!text.trim() && selectedFiles.length === 0) {
      alert("텍스트 정보 또는 AI 전송 이미지 중 하나 이상을 입력해 주세요.");
      return null;
    }
    return selectedTemplate;
  }

  // 이미지·대표사진을 담은 작업 제출용 FormData를 만듭니다
  function buildSubmitFormData(fields) {
    const formData = new FormData();
    for (const [key, value] of Object.entries(fields)) {
      formData.set(key, value);
    }
    selectedFiles.forEach((file) => formData.append("images", file));
    if (representativeFiles[0]) {
      formData.append("representative_image", representativeFiles[0]);
    }
    return formData;
  }

  async function submitGenerate(event) {
    event.preventDefault();
    syncFiles();

    const selectedTemplate = validateGenerateForm();
    if (!selectedTemplate) return;

    saveLocalDraft("generate", {
      templateName: selectedTemplate,
      templateCustom,
      pageTitle,
      text
    });
    const body = buildSubmitFormData({
      template_name: selectedTemplate,
      page_title: pageTitle,
      text
    });

    await submitTask(
      "/generate",
      { method: "POST", body },
      {
        busyMessage: "데이터를 전송하고 있습니다...",
        errorPrefix: "서버 연결 오류",
        taskRoute: ROUTE_HOME
      }
    );
  }

  async function submitAppend(event) {
    event.preventDefault();
    syncFiles();
    syncRepresentativeFiles();

    if (selectedFiles.length > maxImages) {
      alert(`이미지는 최대 ${maxImages}장까지만 업로드할 수 있습니다.`);
      return;
    }
    const hasInput =
      appendText.trim() ||
      selectedFiles.length ||
      representativeFiles.length ||
      appendInstruction.trim();
    if (!hasInput) {
      alert("추가할 내용, 이미지, 지시사항 중 하나 이상이 필요합니다.");
      return;
    }
    if (appendText.length > maxAppendText) {
      alert(`텍스트는 최대 ${maxAppendText.toLocaleString()}자까지 입력 가능합니다.`);
      return;
    }

    saveLocalDraft("append", { appendPageTitle, appendText, appendInstruction });
    const body = buildSubmitFormData({
      page_title: appendPageTitle,
      text: appendText,
      instruction: appendInstruction
    });

    await submitTask(
      "/append",
      { method: "POST", body },
      { busyMessage: "데이터를 전송하고 있습니다..." }
    );
    clearImageInputs();
  }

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

    saveLocalDraft("dcimport", { dcUrl, dcTemplate, dcInstruction, dcPageTitle });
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
</script>

<svelte:head>
  <title>{documentTitleFor(route)}</title>
</svelte:head>

{#if route === ROUTE_LOGIN}
  <LoginScreen
    {theme}
    {wikiHome}
    {logoUrl}
    bind:username={loginUsername}
    bind:password={loginPassword}
    error={loginError}
    busy={loginBusy}
    on:submit={login}
    on:click={toggleTheme}
  />
{:else if authChecked && authUser && !authUser.is_approved}
  <PendingApprovalScreen
    {wikiHome}
    {logoUrl}
    username={authUser.username}
    on:click={logout}
  />
{:else if !authChecked}
  <main class="login-page">
    <section class="login-panel">
      <p class="lede">불러오는 중...</p>
    </section>
  </main>
{:else if !authUser}
  <SessionExpiredScreen
    {theme}
    {wikiHome}
    {logoUrl}
    loginUrl={aiExtensionUrl(ROUTE_LOGIN)}
    on:click={toggleTheme}
  />
{:else}
  <div class="app-shell">
    <SideNav
      {logoUrl}
      {navItems}
      {route}
      {authUser}
      {draftSaving}
      {draftSaveBlink}
      {theme}
      {wikiHome}
      homeUrl={aiExtensionUrl(ROUTE_HOME)}
      hrefFor={aiExtensionUrl}
      draftCount={serverDrafts.length}
      onNavigate={navigateTo}
      onOpenDraftPanel={openDraftPanel}
      onSaveDraft={saveServerDraft}
      onLogout={logout}
      onThemeToggle={toggleTheme}
      pageHeading={pageHeadingFor(route)}
      {onDraftSaveBlinkEnd}
      {status}
    />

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
                <h1>{pageHeadingFor(route)}</h1>
              </div>
              <div class="header-actions">
                <ThemeToggleButton {theme} on:click={toggleTheme} />
                <a class="wiki-back-btn" href={wikiHome}>sffwiki로 돌아가기</a>
              </div>
            </header>

            {#if route === ROUTE_ADMIN_DASHBOARD}
              <AdminDashboard {aiExtensionUrl} />
            {:else if route === ROUTE_ADMIN_BOT_DRAFTS}
              <BotDrafts {aiExtensionUrl} />
            {:else if route === ROUTE_ADMIN_QUEUE}
              <section class="tool-layout">
                <AdminQueuePanel
                  jobs={adminQueueJobs}
                  loading={adminQueueLoading}
                  error={adminQueueError}
                  retryingId={adminQueueRetryId}
                  onRefresh={loadAdminQueue}
                  onRetry={retryAdminQueueJob}
                  onDelete={deleteAdminQueueJob}
                />
              </section>
            {:else if route === ROUTE_DCIMPORT && isAdmin}
              <section class="tool-layout">
                <DcImportForm
                  bind:url={dcUrl}
                  bind:templateName={dcTemplate}
                  bind:pageTitle={dcPageTitle}
                  bind:instruction={dcInstruction}
                  {templates}
                  {submitBusy}
                  on:submit={submitDcImport}
                />
              </section>
            {:else if route === ROUTE_APPEND}
              <section class="tool-layout">
                <AppendForm
                  bind:pageTitle={appendPageTitle}
                  bind:text={appendText}
                  bind:instruction={appendInstruction}
                  bind:suggestions
                  bind:suggestionsVisible
                  {maxAppendText}
                  {maxImages}
                  {submitBusy}
                  onTitleInput={scheduleSuggestions}
                  onTitleFocus={loadSuggestions}
                  bind:imageInput
                  bind:selectedFiles
                  bind:dragActive
                  {syncFiles}
                  {setDroppedFiles}
                  {removeFile}
                  bind:repImageInput
                  bind:representativeFiles
                  bind:repDragActive
                  {syncRepresentativeFiles}
                  {setDroppedRepresentativeFiles}
                  {removeRepresentativeFile}
                  on:submit={submitAppend}
                />
              </section>
            {:else}
              <section class="tool-layout">
                <GenerateForm
                  {templates}
                  bind:templateName
                  bind:templateCustom
                  bind:pageTitle
                  bind:text
                  {maxText}
                  {maxImages}
                  {submitBusy}
                  bind:imageInput
                  bind:selectedFiles
                  bind:dragActive
                  {syncFiles}
                  {setDroppedFiles}
                  {removeFile}
                  bind:repImageInput
                  bind:representativeFiles
                  bind:repDragActive
                  {syncRepresentativeFiles}
                  {setDroppedRepresentativeFiles}
                  {removeRepresentativeFile}
                  on:submit={submitGenerate}
                />
              </section>
            {/if}
          </div>
        {/key}
      </div>
    </main>

    {#if authUser?.is_approved}
      <MobileTabNav {navItems} {route} hrefFor={aiExtensionUrl} onNavigate={navigateTo} />
    {/if}

    {#if draftPanelOpen}
      <DraftPanel
        kindLabel={draftKindLabel}
        drafts={serverDrafts}
        notice={draftNotice}
        loading={draftLoading}
        onClose={closeDraftPanel}
        onLoad={loadServerDraft}
        onDelete={deleteServerDraft}
      />
    {/if}
  </div>
{/if}
