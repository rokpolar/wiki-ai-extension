import { errorText } from "./api.js";
import { createStore } from "./store.js";

export function createDraftWorkspace({ api, getOwner, initialDraftId = "", appUrl = (path) => path, replaceUrl = () => {} }) {
  let disposed = false;
  let detailTicket = 0;
  let listTicket = 0;
  let commandRunning = false;
  let renderTicket = 0;
  const owner = getOwner();
  const active = () => !disposed && getOwner() === owner;
  const store = createStore({
    draftId: initialDraftId,
    draft: null,
    preview: null,
    editorText: "",
    rendered: null,
    renderedText: null,
    renderBusy: false,
    renderFailure: "",
    busy: false,
    notice: "",
    failure: "",
    listing: null,
    listBusy: false,
    listFailure: "",
    filters: { status: "", category: "", title: "", mode: "", completed: "", sort: "updated_desc",
      created_after: "", created_before: "", updated_after: "", updated_before: "" },
    cursor: "",
    appliedFilters: null,
    previousCursors: [],
    selectedRecordId: "",
    recordCompared: false
  });
  const s = store.state;
  const readiness = () => s.draft?.publish_readiness;
  const recordChoices = () => s.draft?.product_record ? [s.draft.product_record] : s.draft?.record_candidates || [];
  const selectedRecord = () => recordChoices().find((item) => item.product_id === s.selectedRecordId);
  const dirty = () => !!s.draft && s.editorText !== s.draft.wikitext;
  const previewCurrent = () => !!s.rendered && s.renderedText === s.editorText;
  const editable = () => !!s.draft && !s.draft.native_draft && s.draft.status !== "published" && !s.draft.publication_attempt;

  async function loadList(next = "", reset = false) {
    if (!active()) return;
    const ticket = ++listTicket;
    const queryFilters = reset || !s.appliedFilters ? { ...s.filters } : s.appliedFilters;
    s.listBusy = true; s.listFailure = "";
    try {
      const result = await api.get("/mcp-drafts", { query: { ...queryFilters, cursor: next, limit: 20 } });
      if (!active() || ticket !== listTicket) return;
      s.listing = result; s.cursor = next; s.appliedFilters = queryFilters;
      if (reset) s.previousCursors = [];
    } catch (error) { if (active() && ticket === listTicket) s.listFailure = errorText(error); }
    finally { if (active() && ticket === listTicket) s.listBusy = false; }
  }

  async function nextPage() {
    const old = s.cursor;
    const next = s.listing?.next_cursor;
    if (!next || s.listBusy) return;
    await loadList(next);
    if (active() && s.cursor === next) s.previousCursors = [...s.previousCursors, old];
  }
  async function previousPage() {
    if (s.listBusy) return;
    const previous = s.previousCursors.at(-1) || "";
    await loadList(previous);
    if (active() && s.cursor === previous) s.previousCursors = s.previousCursors.slice(0, -1);
  }

  function formatDate(stamp) { return new Date(stamp * 1000).toLocaleString("ko-KR"); }

  async function load(id = s.draftId, discardChanges = false) {
    if (!active()) return;
    if (dirty() && !discardChanges) { s.failure = "수정 내용을 저장하거나 수정 취소 후 다른 초안을 불러오세요."; return; }
    const ticket = ++detailTicket;
    ++renderTicket;
    s.busy = true; s.failure = ""; s.draft = null; s.preview = null;
    s.editorText = ""; s.rendered = null; s.renderedText = null; s.renderBusy = false; s.renderFailure = "";
    s.selectedRecordId = ""; s.recordCompared = false;
    try {
      const result = await api.get('/mcp-drafts/' + encodeURIComponent(id.trim()));
      if (!active() || ticket !== detailTicket) return;
      s.draft = result; s.draftId = result.draft_id; s.editorText = result.wikitext || ""; s.selectedRecordId = result.product_record?.product_id || "";
      replaceUrl(appUrl('/mcp-drafts?draft_id=' + encodeURIComponent(s.draftId)));
      // Rendering may fail independently; keep the source and review actions available.
      await Promise.all([
        (async () => {
          try {
            const diff = await api.get('/mcp-drafts/' + encodeURIComponent(result.draft_id) + '/preview');
            if (active() && ticket === detailTicket) s.preview = diff;
          } catch (error) { if (active() && ticket === detailTicket) s.failure = errorText(error); }
        })(),
        refreshPreview(false)
      ]);
    } catch (error) { if (active() && ticket === detailTicket) s.failure = errorText(error); }
    finally { if (active() && ticket === detailTicket) s.busy = commandRunning; }
  }

  async function command(action, body) {
    if (!active() || s.busy || !s.draft) return;
    if (dirty() && action !== "edit") { s.failure = "수정 내용을 새 버전으로 저장한 뒤 승인·게시하세요."; return; }
    const target = s.draft.draft_id;
    commandRunning = true; s.busy = true;
    s.failure = "";
    s.notice = "";
    try {
      const { csrf_token } = await api.get("/mcp-drafts/csrf");
      if (!active()) return;
      const result = await api.post(`/mcp-drafts/${encodeURIComponent(target)}/${action}`, {
        json: body, headers: { "X-CSRF-Token": csrf_token }
      });
      if (!active()) return;
      if (action === "revalidate" || action === "edit") {
        s.notice = result.already ? "현재 초안을 재사용했습니다." : action === "edit"
          ? "수정한 새 초안 버전을 저장했습니다. 이 버전을 검토하고 다시 승인하세요. 아직 게시하지 않았습니다."
          : "원문을 보존한 새 검증 버전을 저장했습니다.";
        await load(result.draft_id, true);
      } else {
        s.notice = action === "approval"
          ? result.approval_status === "approved" ? "문서 승인을 기록했습니다. 아직 게시하지 않았습니다." : "승인을 거절했습니다. 게시하지 않았습니다."
          : result.published ? `게시를 확인했습니다. revision ${result.revision_id}` : `${result.outcome}: ${result.error_code || result.next_action || "승인이 필요합니다."}`;
        await load(target);
      }
      await loadList("", true);
    } catch (error) { if (active()) s.failure = errorText(error); }
    finally { commandRunning = false; if (active()) s.busy = false; }
  }

  function decide(decision) {
    if (!active() || !s.draft) return;
    return command("approval", { content_hash: s.draft.content_hash, decision,
      approval_request_id: s.draft.approval_request_id || "" });
  }

  function revalidate() {
    if (!active() || !s.draft) return;
    const record = selectedRecord();
    return command("revalidate", {
      expected_content_hash: s.draft.content_hash,
      idempotency_key: `web:${s.draft.draft_id}:${s.draft.content_hash}:${readiness().current_policy_version}:${s.recordCompared ? record?.record_hash || "" : s.draft.record_hash || ""}`,
      ...(s.recordCompared && record ? { product_id: record.product_id, record_hash: record.record_hash } : {})
    });
  }

  async function refreshPreview(unsaved = true) {
    if (!active() || !s.draft || (unsaved && s.busy)) return;
    const ticket = ++renderTicket;
    const target = s.draft.draft_id, text = s.editorText, hash = s.draft.content_hash;
    s.renderBusy = true; s.renderFailure = "";
    try {
      let result;
      if (unsaved) {
        const { csrf_token } = await api.get("/mcp-drafts/csrf");
        if (!active() || ticket !== renderTicket) return;
        result = await api.post(`/mcp-drafts/${encodeURIComponent(target)}/render`, {
          json: { expected_content_hash: hash, wikitext: text }, headers: { "X-CSRF-Token": csrf_token }
        });
      } else result = await api.get(`/mcp-drafts/${encodeURIComponent(target)}/render`);
      if (!active() || ticket !== renderTicket || s.draft?.draft_id !== target) return;
      s.rendered = result.document; s.renderedText = text;
      if (result.diff !== undefined) s.preview = { ...s.preview, diff: result.diff };
    } catch (error) { if (active() && ticket === renderTicket) s.renderFailure = errorText(error); }
    finally { if (active() && ticket === renderTicket) s.renderBusy = false; }
  }

  function saveEdits() {
    if (!editable() || !dirty() || !s.editorText.trim()) return;
    return command("edit", { expected_content_hash: s.draft.content_hash, wikitext: s.editorText,
      idempotency_key: `web-edit:${globalThis.crypto.randomUUID()}` });
  }

  function discardEdits() {
    if (s.busy || !s.draft) return;
    s.editorText = s.draft.wikitext;
    refreshPreview(false);
  }

  async function copyText() {
    try { await navigator.clipboard.writeText(s.editorText); s.notice = "현재 위키텍스트를 복사했습니다."; }
    catch { s.failure = "복사하지 못했습니다. 원문을 직접 선택해 복사하세요."; }
  }

  function setFilter(key, value) { s.filters = { ...s.filters, [key]: value }; }
  function setDraftId(value) { s.draftId = value; }
  function setEditorText(value) { s.editorText = value; }
  function selectRecord(value) { s.selectedRecordId = value; s.recordCompared = false; }
  function setRecordCompared(value) { s.recordCompared = value; }

  return {
    subscribe: store.subscribe,
    getVersion: store.getVersion,
    get draftId() { return s.draftId; }, set draftId(value) { s.draftId = value; },
    get draft() { return s.draft; },
    get preview() { return s.preview; },
    get editorText() { return s.editorText; }, set editorText(value) { s.editorText = value; },
    get rendered() { return s.rendered; },
    get renderBusy() { return s.renderBusy; },
    get renderFailure() { return s.renderFailure; },
    get dirty() { return dirty(); },
    get editable() { return editable(); },
    get previewCurrent() { return previewCurrent(); },
    get busy() { return s.busy; },
    get notice() { return s.notice; },
    get failure() { return s.failure; },
    get listing() { return s.listing; },
    get listBusy() { return s.listBusy; },
    get listFailure() { return s.listFailure; },
    get filters() { return s.filters; },
    get cursor() { return s.cursor; },
    get appliedFilters() { return s.appliedFilters; },
    get previousCursors() { return s.previousCursors; },
    get selectedRecordId() { return s.selectedRecordId; }, set selectedRecordId(value) { s.selectedRecordId = value; },
    get recordCompared() { return s.recordCompared; }, set recordCompared(value) { s.recordCompared = value; },
    get readiness() { return readiness(); },
    get recordChoices() { return recordChoices(); },
    get selectedRecord() { return selectedRecord(); },
    loadList, load, nextPage, previousPage, formatDate, command, decide, revalidate, copyText,
    refreshPreview, saveEdits, discardEdits, setFilter, setDraftId, setEditorText, selectRecord, setRecordCompared,
    dispose() { disposed = true; detailTicket++; listTicket++; renderTicket++; s.draft = null; s.preview = null; s.listing = null; s.editorText = ""; s.rendered = null; s.renderedText = null; },
  };
}
