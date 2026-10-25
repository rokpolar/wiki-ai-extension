import { errorText } from "./api.js";

export function createDraftWorkspace({ api, getOwner, initialDraftId = "", appUrl = (path) => path, replaceUrl = () => {} }) {
  let disposed = false;
  let detailTicket = 0;
  let listTicket = 0;
  let commandRunning = false;
  let renderTicket = 0;
  const owner = getOwner();
  const active = () => !disposed && getOwner() === owner;
  let draftId = $state(initialDraftId);
  let draft = $state(null);
  let preview = $state(null);
  let editorText = $state("");
  let rendered = $state(null);
  let renderedText = $state(null);
  let renderBusy = $state(false);
  let renderFailure = $state("");
  let busy = $state(false);
  let notice = $state("");
  let failure = $state("");
  let listing = $state(null);
  let listBusy = $state(false);
  let listFailure = $state("");
  let filters = $state({ status: "", category: "", title: "", mode: "", completed: "", sort: "updated_desc",
    created_after: "", created_before: "", updated_after: "", updated_before: "" });
  let cursor = $state("");
  let appliedFilters = $state(null);
  let previousCursors = $state([]);
  let selectedRecordId = $state("");
  let recordCompared = $state(false);
  const readiness = $derived(draft?.publish_readiness);
  const recordChoices = $derived(draft?.product_record ? [draft.product_record] : draft?.record_candidates || []);
  const selectedRecord = $derived(recordChoices.find((item) => item.product_id === selectedRecordId));
  const dirty = $derived(!!draft && editorText !== draft.wikitext);
  const previewCurrent = $derived(!!rendered && renderedText === editorText);
  const editable = $derived(!!draft && !draft.native_draft && draft.status !== "published" && !draft.publication_attempt);

  async function loadList(next = "", reset = false) {
    if (!active()) return;
    const ticket = ++listTicket;
    const queryFilters = reset || !appliedFilters ? { ...filters } : appliedFilters;
    listBusy = true; listFailure = "";
    try {
      const result = await api.get("/mcp-drafts", { query: { ...queryFilters, cursor: next, limit: 20 } });
      if (!active() || ticket !== listTicket) return;
      listing = result; cursor = next; appliedFilters = queryFilters;
      if (reset) previousCursors = [];
    } catch (error) { if (active() && ticket === listTicket) listFailure = errorText(error); }
    finally { if (active() && ticket === listTicket) listBusy = false; }
  }

  async function nextPage() {
    const old = cursor;
    const next = listing?.next_cursor;
    if (!next || listBusy) return;
    await loadList(next);
    if (active() && cursor === next) previousCursors = [...previousCursors, old];
  }
  async function previousPage() {
    if (listBusy) return;
    const previous = previousCursors.at(-1) || "";
    await loadList(previous);
    if (active() && cursor === previous) previousCursors = previousCursors.slice(0, -1);
  }

  function formatDate(stamp) { return new Date(stamp * 1000).toLocaleString("ko-KR"); }

  async function load(id = draftId, discardChanges = false) {
    if (!active()) return;
    if (dirty && !discardChanges) { failure = "수정 내용을 저장하거나 수정 취소 후 다른 초안을 불러오세요."; return; }
    const ticket = ++detailTicket;
    ++renderTicket;
    busy = true; failure = ""; draft = null; preview = null;
    editorText = ""; rendered = null; renderedText = null; renderBusy = false; renderFailure = "";
    selectedRecordId = ""; recordCompared = false;
    try {
      const result = await api.get('/mcp-drafts/' + encodeURIComponent(id.trim()));
      if (!active() || ticket !== detailTicket) return;
      draft = result; draftId = result.draft_id; editorText = result.wikitext || ""; selectedRecordId = result.product_record?.product_id || "";
      replaceUrl(appUrl('/mcp-drafts?draft_id=' + encodeURIComponent(draftId)));
      // Rendering may fail independently; keep the source and review actions available.
      await Promise.all([
        (async () => {
          try {
            const diff = await api.get('/mcp-drafts/' + encodeURIComponent(result.draft_id) + '/preview');
            if (active() && ticket === detailTicket) preview = diff;
          } catch (error) { if (active() && ticket === detailTicket) failure = errorText(error); }
        })(),
        refreshPreview(false)
      ]);
    } catch (error) { if (active() && ticket === detailTicket) failure = errorText(error); }
    finally { if (active() && ticket === detailTicket) busy = commandRunning; }
  }

  async function command(action, body) {
    if (!active() || busy || !draft) return;
    if (dirty && action !== "edit") { failure = "수정 내용을 새 버전으로 저장한 뒤 승인·게시하세요."; return; }
    const target = draft.draft_id;
    commandRunning = true; busy = true;
    failure = "";
    notice = "";
    try {
      const { csrf_token } = await api.get("/mcp-drafts/csrf");
      if (!active()) return;
      const result = await api.post(`/mcp-drafts/${encodeURIComponent(target)}/${action}`, {
        json: body, headers: { "X-CSRF-Token": csrf_token }
      });
      if (!active()) return;
      if (action === "revalidate" || action === "edit") {
        notice = result.already ? "현재 초안을 재사용했습니다." : action === "edit"
          ? "수정한 새 초안 버전을 저장했습니다. 이 버전을 검토하고 다시 승인하세요. 아직 게시하지 않았습니다."
          : "원문을 보존한 새 검증 버전을 저장했습니다.";
        await load(result.draft_id, true);
      } else {
        notice = action === "approval"
          ? result.approval_status === "approved" ? "문서 승인을 기록했습니다. 아직 게시하지 않았습니다." : "승인을 거절했습니다. 게시하지 않았습니다."
          : result.published ? `게시를 확인했습니다. revision ${result.revision_id}` : `${result.outcome}: ${result.error_code || result.next_action || "승인이 필요합니다."}`;
        await load(target);
      }
      await loadList("", true);
    } catch (error) { if (active()) failure = errorText(error); }
    finally { commandRunning = false; if (active()) busy = false; }
  }

  function decide(decision) {
    if (!active() || !draft) return;
    return command("approval", { content_hash: draft.content_hash, decision,
      approval_request_id: draft.approval_request_id || "" });
  }

  function revalidate() {
    if (!active() || !draft) return;
    return command("revalidate", {
      expected_content_hash: draft.content_hash,
      idempotency_key: `web:${draft.draft_id}:${draft.content_hash}:${readiness.current_policy_version}:${recordCompared ? selectedRecord?.record_hash || "" : draft.record_hash || ""}`,
      ...(recordCompared && selectedRecord ? { product_id: selectedRecord.product_id, record_hash: selectedRecord.record_hash } : {})
    });
  }

  async function refreshPreview(unsaved = true) {
    if (!active() || !draft || (unsaved && busy)) return;
    const ticket = ++renderTicket;
    const target = draft.draft_id, text = editorText, hash = draft.content_hash;
    renderBusy = true; renderFailure = "";
    try {
      let result;
      if (unsaved) {
        const { csrf_token } = await api.get("/mcp-drafts/csrf");
        if (!active() || ticket !== renderTicket) return;
        result = await api.post(`/mcp-drafts/${encodeURIComponent(target)}/render`, {
          json: { expected_content_hash: hash, wikitext: text }, headers: { "X-CSRF-Token": csrf_token }
        });
      } else result = await api.get(`/mcp-drafts/${encodeURIComponent(target)}/render`);
      if (!active() || ticket !== renderTicket || draft?.draft_id !== target) return;
      rendered = result.document; renderedText = text;
      if (result.diff !== undefined) preview = { ...preview, diff: result.diff };
    } catch (error) { if (active() && ticket === renderTicket) renderFailure = errorText(error); }
    finally { if (active() && ticket === renderTicket) renderBusy = false; }
  }

  function saveEdits() {
    if (!editable || !dirty || !editorText.trim()) return;
    return command("edit", { expected_content_hash: draft.content_hash, wikitext: editorText,
      idempotency_key: `web-edit:${globalThis.crypto.randomUUID()}` });
  }

  function discardEdits() {
    if (busy || !draft) return;
    editorText = draft.wikitext;
    refreshPreview(false);
  }

  async function copyText() {
    try { await navigator.clipboard.writeText(editorText); notice = "현재 위키텍스트를 복사했습니다."; }
    catch { failure = "복사하지 못했습니다. 원문을 직접 선택해 복사하세요."; }
  }


  return {
    get draftId() { return draftId; }, set draftId(value) { draftId = value; },
    get draft() { return draft; },
    get preview() { return preview; },
    get editorText() { return editorText; }, set editorText(value) { editorText = value; },
    get rendered() { return rendered; },
    get renderBusy() { return renderBusy; },
    get renderFailure() { return renderFailure; },
    get dirty() { return dirty; },
    get editable() { return editable; },
    get previewCurrent() { return previewCurrent; },
    get busy() { return busy; },
    get notice() { return notice; },
    get failure() { return failure; },
    get listing() { return listing; },
    get listBusy() { return listBusy; },
    get listFailure() { return listFailure; },
    get filters() { return filters; },
    get cursor() { return cursor; },
    get appliedFilters() { return appliedFilters; },
    get previousCursors() { return previousCursors; },
    get selectedRecordId() { return selectedRecordId; }, set selectedRecordId(value) { selectedRecordId = value; },
    get recordCompared() { return recordCompared; }, set recordCompared(value) { recordCompared = value; },
    get readiness() { return readiness; },
    get recordChoices() { return recordChoices; },
    get selectedRecord() { return selectedRecord; },
    loadList, load, nextPage, previousPage, formatDate, command, decide, revalidate, copyText,
    refreshPreview, saveEdits, discardEdits,
    dispose() { disposed = true; detailTicket++; listTicket++; renderTicket++; draft = null; preview = null; listing = null; editorText = ""; rendered = null; renderedText = null; },
  };
}
