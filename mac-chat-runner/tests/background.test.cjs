const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"), vm = require("node:vm"), path = require("node:path");

function fixture(options = {}) {
  let listener, ticker, onRemoved, onStartup, now = 20000, paused = !!options.paused;
  let current = null, completed = 0, needsReview = options.needsReview ?? 0, resultReady = false, outcome = "draft_reported";
  let blocked = null, nextId = 100, removeError = !!options.removeError;
  let contentNotReady = !!options.contentNotReady;
  const storage = {token: "local-test-token", ...options.saved};
  const total = options.count ?? 1, calls = [], sent = [], created = [], removed = [], trace = [];
  const tabs = new Map([[42, {id: 42, windowId: 7}], ...(options.saved?.workerTabId != null ?
    [[options.saved.workerTabId, {id: options.saved.workerTabId, windowId: 7}]] : [])]);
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
      if (request.action === "status") value = options.oldRunner ? {paused, jobs: []} : {
        paused, active: !!current, pending_count: total - completed - (current ? 1 : 0),
        needs_review_count: needsReview, total_count: total
      };
      else if (request.action === "claim") {
        current = {nonce: `test-${completed}`, prompt: "draft-only"};
        resultReady = false; value = {job: current};
      } else if (request.action === "result") {
        if (options.resultError) throw Error("result_ack_lost");
        current = null; completed++; paused = ["blocked", "empty"].includes(request.result.outcome);
        value = {accepted: true, paused};
      } else if (request.action === "abort") {
        paused = true; needsReview++; value = {paused};
      } else if (request.action === "stop") { paused = true; value = {paused}; }
      else if (request.action === "resume_pending" && options.approvalResume) {
        paused = false; value = {resumed: true, held_for_review: needsReview, pending_count: total};
      }
      else value = {accepted: true};
      return {ok: true, json: async () => value};
    },
    browser: {
      runtime: {getURL: () => popupUrl,
        onMessage: {addListener: callback => {listener = callback;}},
        onStartup: {addListener: callback => {onStartup = callback;}}},
      storage: {local: {
        get: async key => typeof key === "string" ? {[key]: storage[key]} :
          Object.fromEntries(key.map(k => [k, storage[k]])),
        set: async value => Object.assign(storage, value)
      }},
      tabs: {
        onRemoved: {addListener: callback => {onRemoved = callback;}},
        get: async id => {if (!tabs.has(id)) throw Error("Invalid tab ID"); return tabs.get(id);},
        create: async spec => {
          assert.equal(spec.windowId, 7); assert.equal(spec.url, "https://chatgpt.com/");
          assert.equal([...tabs.keys()].filter(id => id !== 42).length, 0, "only one worker at a time");
          const tab = {id: nextId++, windowId: 7}; tabs.set(tab.id, tab); created.push(tab.id);
          trace.push(`create:${tab.id}`); return tab;
        },
        remove: async id => {
          assert.notEqual(id, 42, "the selected user tab must never close");
          if (removeError) throw Error("tab_close_failed");
          assert.ok(tabs.has(id)); tabs.delete(id); removed.push(id); trace.push(`remove:${id}`);
          await onRemoved(id);
        },
        sendMessage: async (id, request) => {
          assert.ok(tabs.has(id)); sent.push({id, ...request});
          if (["inspect", "inspect_session"].includes(request.action)) {
            if (id === 42 && options.pauseInitialInspect) {enterInspect(); await inspectionGate;}
            if (id !== 42 && contentNotReady) throw Error("Receiving end does not exist");
            return {ready: true};
          }
          assert.notEqual(id, 42);
          if (request.action === "submit" && options.submitError) throw Error("delivery_uncertain");
          if (request.action === "poll") {
            if (blocked) return {blocked};
            if (resultReady) return {result: {nonce: current.nonce, outcome, item_id: "work-1",
              draft_id: outcome === "draft_reported" ? "draft-1" : "", reason: ""},
              conversation_url: "https://chatgpt.com/c/unit"};
          }
          return {submitted: true};
        }
      }
    }
  });
  return {calls, sent, created, removed, trace, storage, inspectionEntered, releaseInspect,
    startup: () => onStartup(),
    start: () => listener({action: "start", tabId: 42}, {url: popupUrl}),
    stop: () => listener({action: "stop"}, {url: popupUrl}), tick: () => ticker(),
    advance: ms => {now += ms;}, ready: () => {contentNotReady = false;},
    complete: (value = "draft_reported") => {resultReady = true; outcome = value;},
    approve: () => {blocked = "approval_required";}, allowClose: () => {removeError = false;},
    closeByUser: async () => {const id = created.at(-1); tabs.delete(id); await onRemoved(id);},
    pageStart: () => listener({action: "start", tabId: 42}, {url: "https://chatgpt.com/", tab: {id: 42}}),
    status: () => listener({action: "status"}, {url: popupUrl})};
}

test("result acknowledgement precedes worker close, and the user tab stays open", async () => {
  const run = fixture();
  assert.equal((await run.start()).enabled, true);
  assert.equal(run.sent.filter(r => r.action === "submit").length, 1);
  run.complete(); await run.tick(); await run.tick();
  assert.deepEqual(run.created, [100]); assert.deepEqual(run.removed, [100]);
  assert.ok(run.trace.indexOf("rpc:result") < run.trace.indexOf("remove:100"));
  assert.equal((await run.status()).notice, "finished");
});
test("sequential jobs close each worker and wait 15 seconds before opening the next", async () => {
  const run = fixture({count: 2});
  await run.start(); run.complete("review"); await run.tick();
  run.advance(14999); await run.tick(); assert.deepEqual(run.created, [100]);
  run.advance(1); await run.tick(); assert.deepEqual(run.created, [100, 101]);
  run.complete(); await run.tick(); assert.deepEqual(run.removed, [100, 101]);
  assert.ok(run.trace.indexOf("remove:100") < run.trace.indexOf("create:101"));
});
for (const options of [{submitError: true}, {resultError: true}]) {
  test(`uncertain delivery retains the worker and never resends: ${JSON.stringify(options)}`, async () => {
    const run = fixture(options); await run.start(); run.complete(); await run.tick(); await run.tick();
    assert.equal((await run.status()).enabled, false); assert.deepEqual(run.removed, []);
    assert.equal(run.sent.filter(r => r.action === "submit").length, 1);
    await assert.rejects(run.start(), /needs_review/);
  });
}
test("approval and environment block keep the worker for inspection", async () => {
  const approval = fixture(); await approval.start(); approval.approve(); await approval.tick();
  assert.equal((await approval.status()).notice, "approval_required"); assert.deepEqual(approval.removed, []);
  const failure = fixture(); await failure.start(); failure.complete("blocked"); await failure.tick();
  assert.match((await failure.status()).notice, /kept for review/); assert.deepEqual(failure.removed, []);
});
test("a failed close stops further tab creation; restart cleans up the recorded worker", async () => {
  const run = fixture({removeError: true}); await run.start(); run.complete(); await run.tick();
  assert.equal((await run.status()).enabled, false); assert.deepEqual(run.created, [100]);
  assert.equal(run.storage.workerCompleted, true);
  run.allowClose(); await run.start(); assert.deepEqual(run.removed, [100]);
});
test("manual worker close aborts active delivery rather than replacing its tab", async () => {
  const run = fixture(); await run.start(); await run.closeByUser(); await run.tick();
  assert.equal((await run.status()).notice, "worker_tab_closed");
  assert.equal(run.calls.filter(r => r.action === "abort").length, 1);
  assert.equal(run.created.length, 1);
});
test("readiness wait does not claim a product, and stop cannot send later", async () => {
  const run = fixture({contentNotReady: true}); await run.start(); await run.tick();
  assert.equal(run.created.length, 1); assert.equal(run.calls.filter(r => r.action === "claim").length, 0);
  await run.stop(); run.ready(); await run.tick();
  assert.equal(run.sent.filter(r => r.action === "submit").length, 0);
});
test("concurrent starts create one worker; stop during initialization prevents starting", async () => {
  const run = fixture(); const first = run.start(); await assert.rejects(run.start(), /already/);
  await first; assert.equal(run.created.length, 1);
  const stopping = fixture({pauseInitialInspect: true}); const starting = stopping.start();
  await stopping.inspectionEntered; await stopping.stop(); stopping.releaseInspect(); await starting;
  assert.equal(stopping.created.length, 0);
});
test("page scripts, paused ledgers and old runner versions cannot submit", async () => {
  const run = fixture({paused: true}); assert.equal(await run.pageStart(), undefined);
  assert.equal(run.calls.length, 0); await assert.rejects(run.start(), /resume_failed/);
  assert.equal(run.sent.length, 0);
  const old = fixture({oldRunner: true}); await assert.rejects(old.start(), /runner_update_required/);
  assert.equal(old.created.length, 0);
});
test("an explicit start can continue pending rows while keeping an existing approval hold", async () => {
  const run = fixture({paused: true, approvalResume: true, needsReview: 1, count: 2});
  await run.start();
  assert.equal(run.calls.filter(r => r.action === "resume_pending").length, 1);
  assert.equal(run.calls.filter(r => r.action === "claim").length, 1);
  assert.equal((await run.status()).runner.needs_review_count, 1);
  assert.deepEqual(run.created, [100]);
});
test("extension restart will not accumulate a worker over an uncertain retained tab", async () => {
  const run = fixture({saved: {workerTabId: 88, interrupted: true, workerCompleted: false}});
  await assert.rejects(run.start(), /previous_worker_tab_requires_review/);
  assert.equal(run.created.length, 0); assert.equal(run.removed.length, 0);
});
test("browser restart forgets old tab IDs so another user's tab cannot be closed", async () => {
  const run = fixture({saved: {workerTabId: 42, interrupted: false, workerCompleted: true}});
  await run.startup();
  assert.equal(run.storage.workerTabId, null);
  await run.start();
  assert.equal(run.removed.length, 0);
});
