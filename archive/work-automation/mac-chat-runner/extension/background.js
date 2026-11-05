"use strict";
let active = null, tabId = null, enabled = false, ticking = false;
let client = crypto.randomUUID(), notice = "stopped", finishedAt = 0;
let readinessWaitStarted = 0, controlRevision = 0;
const COOLDOWN_MS = 15000;
const rpc = async payload => {
  const {token} = await browser.storage.local.get("token");
  if (!token) throw Error("connection_token_required");
  const response = await fetch("http://127.0.0.1:8765/rpc", {
    method: "POST", headers: {"Authorization": `Bearer ${token}`, "Content-Type": "application/json"},
    body: JSON.stringify(payload), signal: AbortSignal.timeout(10000)
  });
  const value = await response.json();
  if (!response.ok) throw Error(value.error || "runner_error");
  return value;
};
const summary = async () => {
  const status = await rpc({action: "status", summary: true});
  if (!Number.isInteger(status.pending_count) || !Number.isInteger(status.needs_review_count))
    throw Error("runner_update_required; restart local runner");
  return status;
};
async function halt(reason, conversation_url = "") {
  enabled = false; notice = reason; controlRevision++;
  const interrupted = active;
  if (interrupted) {
    let settled = false;
    try {
      const ack = await rpc({action: "abort", nonce: interrupted.nonce, client, reason, conversation_url});
      settled = ack.paused === true;
    } catch (_) {
      // expire()/runner restart may have settled the delivery before abort.
      // Reconcile the exact job and client; a transport failure alone says
      // nothing about whether the browser submitted the prompt.
      try {
        const ledger = await rpc({action: "status"});
        settled = Array.isArray(ledger.jobs) && ledger.jobs.some(job =>
          job.nonce === interrupted.nonce && job.client === client &&
          ["needs_review", "reported"].includes(job.state));
      } catch (_) { /* Unknown delivery keeps the in-memory lock for review. */ }
    }
    // Settled jobs stay in the ledger. Only the browser's local delivery lock
    // is released; existing pause/review requirements still govern recovery.
    if (settled && active?.nonce === interrupted.nonce) {
      try { await browser.tabs.sendMessage(tabId, {action: "release", nonce: interrupted.nonce}); }
      catch (_) { /* A later extension reload resets the isolated content-script task. */ }
      active = null;
    }
  }
  await browser.storage.local.set({interrupted: !!interrupted, workerCompleted: !interrupted});
}
async function recoverWorkerTab() {
  const saved = await browser.storage.local.get(["workerTabId", "workerCompleted", "interrupted"]);
  if (saved.workerTabId == null) return;
  try { await browser.tabs.get(saved.workerTabId); }
  catch (error) {
    if (!/invalid.*tab|no tab|not found|does not exist/i.test(error.message || String(error)))
      throw error;
    await browser.storage.local.set({workerTabId: null, workerCompleted: false});
    return;
  }
  // Reuse the selected tab. Clear a stale interruption only when the server has
  // no active delivery, all held rows are explicit approval holds, and the
  // existing conversation is idle. Any uncertain delivery still requires review.
  if (saved.interrupted && !saved.workerCompleted) {
    const ledger = await rpc({action: "status"});
    const activeJobs = ledger.jobs.filter(job => ["claimed", "submitted"].includes(job.state));
    const heldJobs = ledger.jobs.filter(job => job.state === "needs_review");
    if (activeJobs.length || heldJobs.some(job => job.reason !== "approval_required"))
      throw Error("previous_worker_tab_requires_review; inspect its conversation before restart");
    const ready = await browser.tabs.sendMessage(saved.workerTabId, {action: "inspect_session"});
    if (!ready.ready)
      throw Error(`previous_worker_tab_requires_review; ${ready.reason || "conversation_not_idle"}`);
    await browser.storage.local.set({interrupted: false, workerCompleted: true});
  }
  tabId = saved.workerTabId;
}
async function tick() {
  if (!enabled || ticking) return;
  ticking = true;
  try {
    if (active) {
      const status = await summary();
      if (!enabled) return;
      if (status.paused) { await halt("runner_paused_or_timeout"); return; }
      const state = await browser.tabs.sendMessage(tabId, {action: "poll", nonce: active.nonce});
      if (!enabled) return;
      if (state.blocked) { await halt(state.blocked, state.conversation_url || ""); return; }
      if (state.result) {
        const ack = await rpc({action: "result", nonce: active.nonce, client,
          result: state.result, conversation_url: state.conversation_url});
        const completedNonce = active.nonce;
        active = null; finishedAt = Date.now();
        await browser.storage.local.set({interrupted: false, workerCompleted: true});
        if (state.result.outcome === "blocked") {
          enabled = false; notice = "blocked; selected tab kept for review"; return;
        }
        try { await browser.tabs.sendMessage(tabId, {action: "release", nonce: completedNonce}); }
        catch (_) {
          enabled = false; notice = "reported_but_tab_release_failed; selected tab kept"; return;
        }
        if (!enabled) return;
        if (ack.paused) { enabled = false; notice = state.result.outcome; return; }
        const remaining = await summary();
        if (!enabled) return;
        if (!remaining.pending_count) { enabled = false; notice = "finished"; return; }
        notice = "reported; reusing selected tab after 15 seconds";
      }
    } else if (Date.now() - finishedAt >= COOLDOWN_MS) {
      if (tabId === null) {
        await halt("selected_chat_tab_required"); return;
      }
      if (!readinessWaitStarted) readinessWaitStarted = Date.now();
      let ready;
      // This worker intentionally reuses one conversation for sequential seed
      // rows; only require an idle, empty composer, not an empty conversation.
      try { ready = await browser.tabs.sendMessage(tabId, {action: "inspect_session"}); }
      catch (error) {
        const message = error.message || String(error);
        if (!/Could not establish connection|Receiving end does not exist/i.test(message)) throw error;
        if (Date.now() - readinessWaitStarted < 60000) {
          notice = "waiting for Chat tab readiness"; return;
        }
        await halt("chat_content_script_not_ready"); return;
      }
      if (!enabled) return;
      if (!ready.ready && ["login_or_ui_changed", "chat_mode_not_confirmed"].includes(ready.reason) &&
          Date.now() - readinessWaitStarted < 60000) {
        notice = "waiting for Chat tab readiness"; return;
      }
      if (!ready.ready) { await halt(ready.reason); return; }
      readinessWaitStarted = 0;
      const value = await rpc({action: "claim", client});
      if (!value.job) {
        enabled = false; notice = value.finished ? "finished" : "runner_paused_or_active"; return;
      }
      active = value.job;
      await browser.storage.local.set({interrupted: true, workerCompleted: false});
      if (!enabled) { await halt("user_paused"); return; }
      await rpc({action: "submitted", client, nonce: active.nonce});
      if (!enabled) return;
      await browser.tabs.sendMessage(tabId, {action: "submit", job: active});
      if (enabled) notice = "waiting for Chat response";
    }
  } catch (error) { await halt(error.message || String(error)); }
  finally { ticking = false; }
}
browser.tabs.onRemoved.addListener(async removedId => {
  if (removedId !== tabId) return;
  tabId = null;
  await browser.storage.local.set({workerTabId: null, workerCompleted: false});
  if (enabled || active) await halt("worker_tab_closed");
});
// Tab IDs can be reused after a browser restart. Never close a tab based on a prior session's ID.
browser.runtime.onStartup.addListener(async () => {
  await browser.storage.local.set({workerTabId: null, workerCompleted: false});
});
browser.runtime.onMessage.addListener(async (message, sender) => {
  if (sender.tab || !sender.url?.startsWith(browser.runtime.getURL("popup.html"))) return;
  if (message.action === "status") return {enabled, notice, tabId, runner: await summary()};
  if (message.action === "stop") {
    await halt("user_paused"); await rpc({action: "stop"});
    return {enabled, notice};
  }
  if (message.action === "start") {
    if (enabled || active || ticking) throw Error("already_running_or_needs_review");
    // Lock initialization too: two popup requests must never open two workers.
    ticking = true;
    const startRevision = controlRevision;
    try {
      await recoverWorkerTab();
      if (tabId !== null && tabId !== message.tabId)
        throw Error("select_the_same_bound_chat_tab_to_continue");
      const status = await summary();
      if (status.paused) {
        const resumed = await rpc({action: "resume_pending"});
        if (!resumed.resumed) throw Error("runner_resume_failed");
      }
      const readyStatus = await summary();
      if (readyStatus.paused || readyStatus.active)
        throw Error("runner_requires_manual_review; inspect state file and MCP queue");
      if (!readyStatus.pending_count) { notice = "finished"; return {enabled: false, notice}; }
      const ready = await browser.tabs.sendMessage(message.tabId, {action: "inspect_session"});
      if (!ready.ready) throw Error(ready.reason);
      tabId = message.tabId;
      readinessWaitStarted = Date.now();
      await browser.storage.local.set({workerTabId: tabId, workerCompleted: true, interrupted: false});
      if (startRevision !== controlRevision) return {enabled: false, notice};
      client = crypto.randomUUID(); enabled = true; notice = "started";
      finishedAt = Date.now() - COOLDOWN_MS;
    } finally { ticking = false; }
    await tick();
    return {enabled, notice};
  }
});
setInterval(tick, 2000);
