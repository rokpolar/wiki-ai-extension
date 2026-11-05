const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"), vm = require("node:vm"), path = require("node:path");

function fixture(options = {}) {
  let listener, ticker, onRemoved, onStartup, now = 20000, paused = !!options.paused;
  let current = null, statusError = false, completed = 0, resultReady = false, outcome = "draft_reported", blocked = null;
  const held = Array.from({length: options.needsReview ?? (options.saved?.interrupted ? 1 : 0)}, () => ({state: "needs_review", reason: options.approvalResume ? "approval_required" : "response_timeout"}));
  const storage = {token: "local-test-token", ...options.saved};
  const total = options.count ?? 1, calls = [], sent = [], trace = [];
  const settled = [];
  const tabs = new Map([[42, {id: 42}], ...(options.saved?.workerTabId != null ? [[options.saved.workerTabId, {id: options.saved.workerTabId}]] : [])]);
  const popupUrl = "moz-extension://test/popup.html";
  let enterInspect, releaseInspect;
  const inspectionEntered = new Promise(resolve => {enterInspect = resolve;});
  const inspectionGate = new Promise(resolve => {releaseInspect = resolve;});
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../extension/background.js"), "utf8"), {
    crypto: {randomUUID: () => "client-test"}, Date: {now: () => now},
    AbortSignal: {timeout: () => undefined}, setInterval: callback => {ticker = callback;},
    fetch: async (url, config) => {
      assert.equal(url, "http://127.0.0.1:8765/rpc");
      assert.equal(config.headers.Authorization, "Bearer local-test-token");
      const request = JSON.parse(config.body); calls.push(request); trace.push(`rpc:${request.action}`);
      let value;
      if (request.action === "status" && !request.summary && statusError) throw Error("status_unavailable");
      if (request.action === "status") value = options.oldRunner ? {paused, jobs: []} : request.summary ? {
        paused, active: !!current, pending_count: total - completed - held.length - (current ? 1 : 0), needs_review_count: held.length, total_count: total
      } : {paused, jobs: [...held, ...settled, ...(current ? [{...current, state: "submitted"}] : [])]};
      else if (request.action === "claim") {
        current = {nonce: `test-${completed}`, client: request.client, prompt: "single product automation"}; resultReady = false; value = {job: current};
      } else if (request.action === "result") {
        if (options.resultError) throw Error("result_ack_lost");
        current = null; completed++; paused = ["blocked", "empty"].includes(request.result.outcome); value = {accepted: true, paused};
      } else if (request.action === "abort") {
        paused = true;
        if (options.abortError) throw Error("abort_unconfirmed");
        if (!current) return {ok: false, json: async () => ({error: "job_not_active"})};
        held.push({state: "needs_review", reason: request.reason}); current = null; value = {paused};
      } else if (request.action === "stop") {paused = true; value = {paused};}
      else if (request.action === "resume_pending" && options.approvalResume) {paused = false; value = {resumed: true};}
      else value = {accepted: true};
      return {ok: true, json: async () => value};
    },
    browser: {
      runtime: {getURL: () => popupUrl, onMessage: {addListener: cb => {listener = cb;}}, onStartup: {addListener: cb => {onStartup = cb;}}},
      storage: {local: {get: async key => typeof key === "string" ? {[key]: storage[key]} : Object.fromEntries(key.map(k => [k, storage[k]])), set: async value => Object.assign(storage, value)}},
      tabs: {
        onRemoved: {addListener: cb => {onRemoved = cb;}},
        get: async id => {if (!tabs.has(id)) throw Error("Invalid tab ID"); return tabs.get(id);},
        create: async () => assert.fail("automation must reuse the selected tab"),
        remove: async () => assert.fail("automation must preserve the selected tab"),
        sendMessage: async (id, request) => {
          assert.ok(tabs.has(id)); sent.push({id, ...request}); trace.push(`tab:${request.action}`);
          if (["inspect", "inspect_session"].includes(request.action)) {
            if (options.pauseInitialInspect) {enterInspect(); await inspectionGate;}
            return {ready: !options.contentNotReady, reason: "composer_not_empty"};
          }
          if (request.action === "release") {if (options.releaseError) throw Error("release_failed"); return {released: true};}
          if (request.action === "submit" && options.submitError) throw Error("delivery_uncertain");
          if (request.action === "poll") {
            if (blocked) return {blocked};
            if (resultReady) return {result: {nonce: current.nonce, outcome, item_id: "seed-1", draft_id: ["draft_reported", "published"].includes(outcome) ? "draft-1" : "", reason: "", ...(outcome === "published" ? {revision_id: 123} : {})}, conversation_url: "https://chatgpt.com/c/unit"};
          }
          return {submitted: true};
        }
      }
    }
  });
  return {calls, sent, trace, storage, inspectionEntered, releaseInspect,
    settle(state, overrides = {}) {
      settled.push({...current, state, reason: "response_timeout", ...overrides});
      current = null; paused = true;
    },
    breakStatus() { statusError = true; },
    startup: () => onStartup(), start: (tabId = 42) => listener({action: "start", tabId}, {url: popupUrl}),
    stop: () => listener({action: "stop"}, {url: popupUrl}), tick: () => ticker(), advance: ms => {now += ms;},
    complete: (value = "draft_reported") => {resultReady = true; outcome = value;}, approve: () => {blocked = "approval_required";},
    closeByUser: async () => {tabs.delete(42); await onRemoved(42);},
    pageStart: () => listener({action: "start", tabId: 42}, {url: "https://chatgpt.com/", tab: {id: 42}}),
    status: () => listener({action: "status"}, {url: popupUrl})};
}

for (const outcome of ["draft_reported", "published"]) test(`acknowledged ${outcome} releases the task and keeps the selected tab`, async () => {
  const run = fixture(); assert.equal((await run.start()).enabled, true);
  run.complete(outcome); await run.tick(); await run.tick();
  assert.deepEqual(run.sent.filter(r => r.action === "submit").map(r => r.id), [42]);
  assert.ok(run.trace.indexOf("rpc:result") < run.trace.indexOf("tab:release"));
  assert.equal((await run.status()).notice, "finished");
  if (outcome === "published") assert.equal(run.calls.find(r => r.action === "result").result.revision_id, 123);
});
test("sequential products reuse one conversation after a 15 second cooldown", async () => {
  const run = fixture({count: 2}); await run.start(); run.complete("review"); await run.tick();
  run.advance(14999); await run.tick(); assert.equal(run.calls.filter(r => r.action === "claim").length, 1);
  run.advance(1); await run.tick(); assert.equal(run.calls.filter(r => r.action === "claim").length, 2);
  assert.deepEqual(run.sent.filter(r => r.action === "submit").map(r => r.id), [42, 42]);
});
for (const options of [{submitError: true}, {resultError: true}, {submitError: true, abortError: true}]) test(`uncertain delivery stops without replay: ${JSON.stringify(options)}`, async () => {
  const run = fixture(options); await run.start(); run.complete(); await run.tick(); await run.tick();
  assert.equal((await run.status()).enabled, false);
  assert.equal(run.sent.filter(r => r.action === "submit").length, 1);
  await assert.rejects(run.start(), /needs_review|requires_review/);
});
test("approval and environment failures preserve the conversation", async () => {
  const run = fixture(); await run.start(); run.approve(); await run.tick();
  assert.equal((await run.status()).notice, "approval_required");
  const blocked = fixture(); await blocked.start(); blocked.complete("blocked"); await blocked.tick();
  assert.match((await blocked.status()).notice, /kept for review/);
  assert.equal(blocked.sent.filter(r => r.action === "release").length, 0);
});
test("failed content-task release stops before another product", async () => {
  const run = fixture({count: 2, releaseError: true}); await run.start(); run.complete(); await run.tick();
  assert.match((await run.status()).notice, /release_failed/);
  run.advance(20000); await run.tick(); assert.equal(run.calls.filter(r => r.action === "claim").length, 1);
});
test("closing the selected tab aborts its active delivery", async () => {
  const run = fixture(); await run.start(); await run.closeByUser(); await run.tick();
  assert.equal((await run.status()).notice, "worker_tab_closed");
  assert.equal(run.calls.filter(r => r.action === "abort").length, 1);
});
test("an unready selected composer prevents claim and transmission", async () => {
  const run = fixture({contentNotReady: true}); await assert.rejects(run.start(), /composer_not_empty/);
  assert.equal(run.calls.filter(r => r.action === "claim").length, 0);
});
test("concurrent starts claim once, and stop during initialization prevents transmission", async () => {
  const run = fixture(); const first = run.start(); await assert.rejects(run.start(), /already/); await first;
  assert.equal(run.calls.filter(r => r.action === "claim").length, 1);
  const stopping = fixture({pauseInitialInspect: true}); const starting = stopping.start();
  await stopping.inspectionEntered; await stopping.stop(); stopping.releaseInspect(); await starting;
  assert.equal(stopping.calls.filter(r => r.action === "claim").length, 0);
});
test("page scripts, paused ledgers and old runner versions cannot submit", async () => {
  const run = fixture({paused: true}); assert.equal(await run.pageStart(), undefined); assert.equal(run.calls.length, 0);
  await assert.rejects(run.start(), /resume_failed/);
  const old = fixture({oldRunner: true}); await assert.rejects(old.start(), /runner_update_required/);
});
test("explicit start continues pending products while retaining approval holds", async () => {
  const run = fixture({paused: true, approvalResume: true, needsReview: 1, count: 2}); await run.start();
  assert.equal(run.calls.filter(r => r.action === "resume_pending").length, 1);
  assert.equal(run.calls.filter(r => r.action === "claim").length, 1);
  assert.equal((await run.status()).runner.needs_review_count, 1);
});
test("extension restart refuses an uncertain retained delivery", async () => {
  const run = fixture({saved: {workerTabId: 88, interrupted: true, workerCompleted: false}});
  await assert.rejects(run.start(88), /previous_worker_tab_requires_review/);
});
test("a bound conversation cannot be replaced by selecting a different tab", async () => {
  const run = fixture({saved: {workerTabId: 88, interrupted: false, workerCompleted: true}});
  await assert.rejects(run.start(), /same_bound_chat_tab/);
  await run.start(88); assert.equal(run.sent.find(r => r.action === "submit").id, 88);
});
test("browser restart clears stale tab bindings", async () => {
  const run = fixture({saved: {workerTabId: 88, interrupted: false, workerCompleted: true}});
  await run.startup(); assert.equal(run.storage.workerTabId, null); await run.start();
  assert.equal(run.sent.find(r => r.action === "submit").id, 42);
});

for (const state of ["needs_review", "reported"]) test(`server-confirmed ${state} releases only the local lock after abort rejection`, async () => {
  const run = fixture({count: 2}); await run.start();
  run.settle(state); await run.tick();
  assert.equal((await run.status()).notice, "runner_paused_or_timeout");
  assert.ok(run.sent.some(message => message.action === "release" && message.nonce === "test-0"));
  await assert.rejects(run.start(), state === "needs_review" ? /previous_worker_tab_requires_review/ : /resume_failed/);
  assert.equal(run.calls.filter(message => message.action === "claim").length, 1);
  assert.equal(run.sent.filter(message => message.action === "submit").length, 1);
});
for (const overrides of [{client: "other-client"}, {nonce: "other-nonce"}, {state: "submitted"}]) test(`a different or nonterminal ledger row cannot clear an uncertain delivery: ${JSON.stringify(overrides)}`, async () => {
  const run = fixture({count: 2}); await run.start();
  run.settle("needs_review", overrides); await run.tick();
  assert.equal(run.sent.filter(message => message.action === "release").length, 0);
  await assert.rejects(run.start(), /already_running_or_needs_review/);
});
test("failed status reconciliation keeps the delivery lock", async () => {
  const run = fixture({count: 2}); await run.start();
  run.settle("needs_review"); run.breakStatus(); await run.tick();
  assert.equal(run.sent.filter(message => message.action === "release").length, 0);
  await assert.rejects(run.start(), /already_running_or_needs_review/);
});
