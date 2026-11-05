const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"), vm = require("node:vm"), path = require("node:path");
const protocol = require("../extension/protocol.js");

function fixture(options = {}) {
  let listener, sends = 0, now = 0;
  const node = (text, attributes = {}) => ({
    textContent: text, innerText: text, disabled: false,
    getClientRects: () => [1], getAttribute: key => attributes[key] ?? null,
    hasAttribute: key => key in attributes, click() {sends++;},
  });
  class Textarea {
    constructor() {this.text = options.input || ""; this.tagName = "TEXTAREA";}
    get value() {return this.text;}
    set value(value) {this.text = value;}
    getClientRects() {return [1];}
    getAttribute(key) {return key === "placeholder" ? "ChatGPT에게 물어보세요" : null;}
    dispatchEvent() {}
    focus() {}
  }
  const input = new Textarea();
  const chat = node("Chat", {"aria-pressed": String(options.chat ?? true)});
  const work = node("Work", {"aria-pressed": String(options.work ?? false)});
  const send = node("보내기");
  let controls = options.missingMode ? [send] : [chat, work, send];
  let messages = [], dialogs = [], userMessages = [];
  const document = {
    querySelectorAll(selector) {
      if (selector.startsWith("button,")) return controls;
      if (selector.startsWith("textarea,")) return options.noComposer ? [] : [input];
      if (selector === '[data-message-author-role="assistant"]') return messages;
      if (selector === '[data-message-author-role="user"]') return userMessages;
      if (selector.startsWith('[role="dialog"],')) return dialogs;
      return [];
    },
    querySelector(selector) {return selector === '[role="dialog"]' ? dialogs[0] : null;}
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../extension/content.js"), "utf8"), {
    document, window: {}, getComputedStyle: () => ({visibility: "visible"}),
    location: {pathname: options.pathname || "/", href: options.href || "https://chatgpt.com/c/test"},
    HTMLTextAreaElement: Textarea, Event: class {}, SFFChatProtocol: protocol,
    Date: {now: () => now}, setTimeout: callback => callback(),
    browser: {runtime: {onMessage: {addListener: callback => {listener = callback;}}}}
  });
  return {
    call: message => listener(message), sends: () => sends,
    answer(text, time, streaming = false) {
      messages = [node(text)]; now = time;
      controls = [chat, work, send, ...(streaming ? [node("중지")] : [])];
    },
    intervene() {userMessages = [node(job.prompt), node("사용자 새 메시지")];},
    approve() {dialogs = [node("이 도구 호출을 승인하시겠습니까?")];}
  };
}
const job = {nonce: "test-nonce", prompt: "한 제품의 초안만 조사"};
const value = {nonce: job.nonce, outcome: "draft_reported", item_id: "work-1", draft_id: "draft-1", reason: ""};
const resultText = `SFFCHAT_RESULT_BEGIN\n${JSON.stringify(value)}\nSFFCHAT_RESULT_END`;

test("only a fresh confirmed Chat sends once", async () => {
  const page = fixture();
  assert.equal((await page.call({action: "inspect"})).ready, true);
  assert.equal((await page.call({action: "submit", job})).submitted, true);
  await assert.rejects(page.call({action: "submit", job}), /already/);
  assert.equal(page.sends(), 1);
});
test("an existing Chat with an unsent user draft cannot start", async () => {
  const page = fixture({pathname: "/c/existing", input: "사용자가 입력한 초안"});
  assert.equal((await page.call({action: "inspect_session"})).ready, false);
  assert.equal((await page.call({action: "inspect"})).ready, false);
  await assert.rejects(page.call({action: "submit", job}), /composer_not_empty/);
  assert.equal(page.sends(), 0);
});
test("an idle existing conversation can release its completed task", async () => {
  const page = fixture({pathname: "/c/existing"});
  assert.equal((await page.call({action: "inspect_session"})).ready, true);
  await page.call({action: "submit", job});
  assert.equal((await page.call({action: "release", nonce: "wrong"})).released, false);
  assert.equal((await page.call({action: "release", nonce: job.nonce})).released, true);
  assert.equal(page.sends(), 1);
});
for (const options of [{chat: false, work: true}, {missingMode: true},
  {input: "사용자가 입력한 초안"}, {noComposer: true}]) {
  if (options.missingMode) {
    test("ordinary Chat page without mode toggles is accepted", async () => {
      const page = fixture(options);
      assert.equal((await page.call({action: "inspect"})).ready, true);
      assert.equal(page.sends(), 0);
    });
  } else test(`unready page cannot send: ${JSON.stringify(options)}`, async () => {
    const page = fixture(options);
    assert.equal((await page.call({action: "inspect"})).ready, false);
    await assert.rejects(page.call({action: "submit", job}));
    assert.equal(page.sends(), 0);
  });
}
test("a Work route without mode toggles cannot send", async () => {
  const page = fixture({missingMode: true, pathname: "/work"});
  assert.equal((await page.call({action: "inspect"})).reason, "chat_mode_not_confirmed");
  assert.equal(page.sends(), 0);
});
test("result waits for streaming to finish; approvals and reload require user", async () => {
  const page = fixture();
  await page.call({action: "submit", job});
  page.answer(resultText, 0, true);
  assert.equal((await page.call({action: "poll", nonce: job.nonce})).result, null);
  page.answer(resultText, 5000, true);
  assert.equal((await page.call({action: "poll", nonce: job.nonce})).result, null);
  page.answer(resultText, 6000);
  assert.deepEqual((await page.call({action: "poll", nonce: job.nonce})).result, value);
  page.approve();
  assert.equal((await page.call({action: "poll", nonce: job.nonce})).blocked, "approval_required");
  assert.equal(page.sends(), 1);
  const reloaded = fixture();
  assert.equal((await reloaded.call({action: "poll", nonce: job.nonce})).blocked,
    "tab_reloaded_or_wrong_task");
});

test("additional user message stops polling before accepting or closing a result", async () => {
  const page = fixture();
  await page.call({action: "submit", job});
  page.answer(resultText, 10000); page.intervene();
  const state = await page.call({action: "poll", nonce: job.nonce});
  assert.equal(state.blocked, "worker_user_intervention");
  assert.equal(state.conversation_url, "https://chatgpt.com/c/test");
  assert.equal(page.sends(), 1);
});
