import { describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { parse } from "svelte/compiler";
import { createDraftWorkspace } from "./mcpDrafts.svelte.js";

const draft = (id) => ({ draft_id: id, content_hash: "content", record_hash: "record", product_record: null, wikitext: "original", status: "validated",
  publish_readiness: { ready: true, current_policy_version: "policy" } });
const deferred = () => { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b; }); return { promise, resolve, reject }; };
function setup(options = {}) {
  const api = { get: vi.fn(async (path) => path.endsWith("/csrf") ? { csrf_token: "csrf" }
    : path === "/mcp-drafts" ? { drafts: [], next_cursor: null }
    : path.endsWith("/preview") ? { diff: "diff" } : path.endsWith("/render") ? { document: "<p>preview</p>" } : draft(path.split("/").at(-1))),
    post: vi.fn(async () => ({ approval_status: "approved" })) };
  const workspace = createDraftWorkspace({ api, getOwner: () => "alice", ...options });
  return { api, workspace };
}

describe("private draft workspace", () => {
  it("uses the notice CSS class for every status and error message", () => {
    const source = readFileSync(new URL("../pages/McpDraftsPage.svelte", import.meta.url), "utf8");
    const classes = [];
    function visit(node) {
      if (!node || typeof node !== "object") return;
      if (node.type === "Attribute" && node.name === "class" && Array.isArray(node.value)) {
        classes.push(node.value.map((part) => part.data || "").join("").split(/\s+/));
      }
      for (const child of Object.values(node)) {
        if (Array.isArray(child)) child.forEach(visit);
        else if (child && typeof child === "object") visit(child);
      }
    }
    visit(parse(source, { modern: true }));
    const messages = classes.filter((tokens) => tokens.includes("error") || tokens.includes("info"));
    expect(messages).toHaveLength(6);
    for (const tokens of messages) expect(tokens).toContain("notice");
  });
  it("ignores an older detail response", async () => {
    const { api, workspace: w } = setup(); const old = deferred();
    const original = api.get.getMockImplementation();
    api.get.mockImplementation((path, opts) => path.endsWith("/old") ? old.promise : original(path, opts));
    const first = w.load("old"); await w.load("new"); old.resolve(draft("old")); await first;
    expect(w.draft.draft_id).toBe("new"); expect(w.preview.diff).toBe("diff");
  });
  it("ignores an older list and its failure", async () => {
    const { api, workspace: w } = setup(); const old = deferred();
    api.get.mockReturnValueOnce(old.promise).mockResolvedValueOnce({ drafts: [{ draft_id: "new" }] });
    const first = w.loadList(); await w.loadList("", true); old.reject(Error("old failure")); await first;
    expect(w.listing.drafts[0].draft_id).toBe("new"); expect(w.listFailure).toBe("");
  });
  it("does not advance a failed cursor or discard its filters", async () => {
    const { api, workspace: w } = setup();
    api.get.mockResolvedValueOnce({ drafts: [], next_cursor: "next" });
    w.filters.title = "case"; await w.loadList("", true);
    api.get.mockRejectedValueOnce(Error("offline")); await w.nextPage();
    expect(w.cursor).toBe(""); expect(w.previousCursors).toEqual([]); expect(w.appliedFilters.title).toBe("case");
  });
  it("approval sends exactly one approval, never a publication", async () => {
    const { api, workspace: w } = setup(); await w.load("a"); await w.decide("approve");
    expect(api.post).toHaveBeenCalledTimes(1);
    expect(api.post.mock.calls[0]).toEqual(["/mcp-drafts/a/approval", { json: { content_hash: "content", decision: "approve", approval_request_id: "" }, headers: { "X-CSRF-Token": "csrf" } }]);
    expect(w.notice).toContain("아직 게시하지 않았습니다");
  });
  it("switches to the returned draft version after revalidation", async () => {
    const { api, workspace: w } = setup(); await w.load("old");
    api.post.mockResolvedValueOnce({ draft_id: "new", already: false }); await w.revalidate();
    expect(w.draftId).toBe("new"); expect(w.draft.draft_id).toBe("new");
  });
  it("never retries an uncertain publish automatically", async () => {
    const { api, workspace: w } = setup(); await w.load("a");
    api.post.mockRejectedValueOnce(Error("response lost")); await w.command("publish", { content_hash: "content" });
    expect(api.post).toHaveBeenCalledTimes(1); expect(w.failure).toBe("response lost");
  });
  it("does not send a write after account changes during CSRF retrieval", async () => {
    let owner = "alice"; const { api, workspace: w } = setup({ getOwner: () => owner }); await w.load("a");
    const csrf = deferred(); api.get.mockReturnValueOnce(csrf.promise);
    const command = w.decide("approve"); owner = "bob"; csrf.resolve({ csrf_token: "old" }); await command;
    expect(api.post).not.toHaveBeenCalled();
  });
  it("clears private state and ignores responses after unmount", async () => {
    const { api, workspace: w } = setup(); const pending = deferred(); api.get.mockReturnValueOnce(pending.promise);
    const load = w.load("old"); w.dispose(); pending.resolve(draft("old")); await load;
    expect(w.draft).toBeNull(); expect(w.listing).toBeNull();
  });
  it("keeps unsaved edits and prevents approval, publication and draft switching", async () => {
    const { api, workspace: w } = setup(); await w.load("a");
    w.editorText = "edited";
    await w.decide("approve"); await w.command("publish", { content_hash: "content" });
    await w.revalidate(); await w.load("b");
    expect(w.dirty).toBe(true); expect(w.previewCurrent).toBe(false);
    expect(w.draftId).toBe("a"); expect(w.editorText).toBe("edited");
    expect(api.post).not.toHaveBeenCalled();
  });
  it("renders an unsaved edit without saving or approving it", async () => {
    const { api, workspace: w } = setup(); await w.load("a");
    w.editorText = "edited";
    api.post.mockResolvedValueOnce({ document: "<p>edited</p>", diff: "edited diff" });
    await w.refreshPreview();
    expect(api.post.mock.calls[0]).toEqual(["/mcp-drafts/a/render", {
      json: { expected_content_hash: "content", wikitext: "edited" }, headers: { "X-CSRF-Token": "csrf" }
    }]);
    expect(w.dirty).toBe(true); expect(w.previewCurrent).toBe(true);
    expect(w.preview.diff).toBe("edited diff");
    w.editorText = "another edit"; expect(w.previewCurrent).toBe(false);
  });
  it("saves edits as a child version and loads its own approval state", async () => {
    const { api, workspace: w } = setup(); await w.load("old"); w.editorText = "edited";
    api.post.mockResolvedValueOnce({ draft_id: "child", saved: true });
    await w.saveEdits();
    expect(api.post).toHaveBeenCalledTimes(1);
    expect(api.post.mock.calls[0][0]).toBe("/mcp-drafts/old/edit");
    expect(api.post.mock.calls[0][1].json).toMatchObject({ expected_content_hash: "content", wikitext: "edited" });
    expect(w.draftId).toBe("child"); expect(w.dirty).toBe(false);
    expect(w.notice).toContain("다시 승인");
  });
  it("retains unsaved edits when saving or rendering fails", async () => {
    const { api, workspace: w } = setup(); await w.load("a"); w.editorText = "edited";
    api.post.mockRejectedValueOnce(Error("save failed")); await w.saveEdits();
    expect(w.editorText).toBe("edited"); expect(w.dirty).toBe(true); expect(w.failure).toBe("save failed");
    api.post.mockRejectedValueOnce(Error("parse failed")); await w.refreshPreview();
    expect(w.editorText).toBe("edited"); expect(w.renderFailure).toBe("parse failed");
  });
  it("ignores a late render for a different draft", async () => {
    const { api, workspace: w } = setup(); await w.load("a");
    const pending = deferred(); api.post.mockReturnValueOnce(pending.promise);
    const request = w.refreshPreview(); await Promise.resolve();
    await w.load("b"); pending.resolve({ document: "private old preview" }); await request;
    expect(w.draftId).toBe("b"); expect(w.rendered).toBe("<p>preview</p>");
  });
  it("does not send unsaved private text if the account changes while fetching CSRF", async () => {
    let owner = "alice";
    const { api, workspace: w } = setup({ getOwner: () => owner }); await w.load("a");
    w.editorText = "private edit";
    const csrf = deferred(); api.get.mockReturnValueOnce(csrf.promise);
    const request = w.refreshPreview(); owner = "bob"; csrf.resolve({ csrf_token: "old" }); await request;
    expect(api.post).not.toHaveBeenCalled();
  });
  it("discards edits explicitly and restores the saved version", async () => {
    const { workspace: w } = setup(); await w.load("a"); w.editorText = "edited";
    w.discardEdits(); expect(w.dirty).toBe(false); expect(w.editorText).toBe("original");
  });
});
