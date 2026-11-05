/* Visible UI only. No ChatGPT private endpoints, cookies, or page runtime internals. */
(() => {
  "use strict";
  let task = null, observation = null, initialUserCount = 0;
  const visible = node => !!node && node.getClientRects().length > 0 &&
    getComputedStyle(node).visibility !== "hidden";
  const label = node => (node.getAttribute("aria-label") || node.textContent || "").trim();
  const controls = () => [...document.querySelectorAll("button,[role=button],[role=tab],[role=switch]")].filter(visible);
  function named(names) { return controls().find(node => names.includes(label(node))); }
  function selected(node) {
    for (const attr of ["aria-pressed", "aria-selected", "aria-checked"])
      if (node?.hasAttribute(attr)) return node.getAttribute(attr) === "true";
    return null;
  }
  function composer() {
    return [...document.querySelectorAll('textarea,[contenteditable="true"][role="textbox"],[contenteditable="true"]')]
      .find(node => visible(node) && /ChatGPT|메시지|Message|의 새 채팅|new chat/i.test(node.getAttribute("aria-label") ||
        node.getAttribute("data-placeholder") || node.getAttribute("placeholder") || ""));
  }
  function composerText(input) {
    // innerText may add layout whitespace between contenteditable text nodes.
    return input?.tagName === "TEXTAREA" ? input.value : (input?.textContent ?? input?.innerText ?? "");
  }
  function comparableText(value) {
    return String(value || "").normalize("NFC")
      .replace(/("official_source_url"\s*:\s*")\s+(https?:\/\/)/g, "$1$2")
      .replace(/[\u200b-\u200f\u202a-\u202e\u2060\ufeff]/g, "")
      .replace(/\u00a0/g, " ").replace(/\s+/g, " ").trim();
  }
  function textMismatch(actual, expected) {
    const a = comparableText(actual), e = comparableText(expected);
    if (a === e) return null;
    let index = 0;
    while (index < a.length && index < e.length && a[index] === e[index]) index++;
    const code = (value) => index < value.length ? value.codePointAt(index).toString(16) : "eof";
    return `editor_text_mismatch actual_len=${a.length} expected_len=${e.length} first=${index} actual_u=${code(a)} expected_u=${code(e)}`;
  }
  function assistantMessages() {
    // Preferred public markup; heading fallback supports the currently observed Korean UI.
    const direct = [...document.querySelectorAll('[data-message-author-role="assistant"]')];
    if (direct.length) return direct;
    return [...document.querySelectorAll("h4,[role=heading]")]
      .filter(node => /^(ChatGPT 답변:|ChatGPT said:)$/i.test(node.textContent.trim()))
      .map(node => node.parentElement);
  }
  function userMessages() {
    const direct = [...document.querySelectorAll('[data-message-author-role="user"]')];
    if (direct.length) return direct;
    return [...document.querySelectorAll("h4,[role=heading]")]
      .filter(node => /^(내가 한 말:|You said:)$/i.test(node.textContent.trim()))
      .map(node => node.parentElement);
  }
  function generating() {
    return !!named(["중지", "응답 중지", "생성 중지", "Stop", "Stop generating", "Stop streaming"]);
  }
  function obstruction() {
    // Dialog-only scanning avoids matching quoted product/page text in an answer.
    const alerts = [...document.querySelectorAll('[role="dialog"],[role="alert"],iframe[title*="challenge"],iframe[title*="captcha"]')]
      .filter(visible).map(node => node.innerText || node.getAttribute("title") || "").join("\n");
    if (/captcha|verify you are human|사람인지|보안 확인/i.test(alerts)) return "captcha";
    if (/limit|한도|usage|사용량|try again later/i.test(alerts)) return "usage_limit";
    if (/approve|allow|confirm|승인|허용|확인/i.test(alerts)) return "approval_required";
    if (document.querySelector('[role="dialog"]') && alerts) return "dialog_requires_user";
    if (!composer()) return "login_or_ui_changed";
    // Tool approval cards can be inline, not modal. They are never clicked.
    if (named(["허용", "승인", "Allow", "Approve", "Confirm", "항상 허용", "Always allow"]))
      return "approval_required";
    return null;
  }
  function chatModeConfirmed() {
    if (/^\/work(?:\/|$)/i.test(location.pathname)) return false;
    const chat = named(["Chat"]), work = named(["Work"]);
    if (chat || work) return selected(chat) === true && selected(work) === false;
    // Current ChatGPT pages may not expose Chat/Work toggles. On the standard
    // chat host, absence of a Work route is enough; the worker still requires a composer.
    return /^https:\/\/chatgpt\.com(?:\/|$)/i.test(location.href);
  }
  function inspect(requireFresh = true) {
    const blocked = obstruction();
    if (blocked) return {ready: false, reason: blocked};
    if (!chatModeConfirmed())
      return {ready: false, reason: "chat_mode_not_confirmed"};
    if (generating()) return {ready: false, reason: "response_still_generating"};
    if (requireFresh && (generating() || assistantMessages().length || /\/c\//.test(location.pathname)))
      return {ready: false, reason: "fresh_chat_required"};
    const input = composer();
    if (composerText(input).trim()) return {ready: false, reason: "composer_not_empty"};
    return {ready: true};
  }
  async function start(job) {
    if (task) throw Error("task_already_present");
    // Each seed gets a distinct user message in the selected conversation.
    // The prior assistant messages stay in place; polling starts after their count.
    const check = inspect(false);
    if (!check.ready) throw Error(check.reason);
    const input = composer();
    // Reserve in memory before touching the composer. Never retry a send.
    initialUserCount = userMessages().length;
    observation = null;
    task = job;
    input.focus();
    if (input.tagName === "TEXTAREA") {
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
      setter.call(input, job.prompt);
      input.dispatchEvent(new Event("input", {bubbles: true}));
    } else {
      const selection = window.getSelection(), range = document.createRange();
      range.selectNodeContents(input); selection.removeAllRanges(); selection.addRange(range);
      if (!document.execCommand("insertText", false, job.prompt)) throw Error("editor_input_failed");
    }
    // Observe React's UI update, but time out without sending if the UI differs.
    let lastMismatch = null;
    // The visible composer can take several seconds to expose its enabled Send button.
    // Wait up to 20 seconds, but still require an exact text match before clicking.
    for (let i = 0; i < 200; i++) {
      await new Promise(resolve => setTimeout(resolve, 100));
      const send = named(["보내기", "Send", "Send message", "Send prompt"]);
      if (send && !send.disabled && send.getAttribute("aria-disabled") !== "true") {
        if (!chatModeConfirmed())
          throw Error("mode_changed_before_send");
        const mismatch = textMismatch(composerText(input), job.prompt);
        if (mismatch) {
          // ChatGPT's contenteditable may still be settling after it enables Send.
          // Keep waiting for an exact normalized match; never send partial text.
          lastMismatch = mismatch;
          continue;
        }
        send.click();
        return {submitted: true};
      }
    }
    if (lastMismatch) throw Error(lastMismatch);
    throw Error("send_button_not_found");
  }
  function poll(nonce) {
    if (!task || task.nonce !== nonce) return {blocked: "tab_reloaded_or_wrong_task"};
    if (userMessages().length > initialUserCount + 1)
      return {blocked: "worker_user_intervention", conversation_url: location.href};
    const blocked = obstruction();
    if (blocked) return {blocked, conversation_url: location.href};
    const work = named(["Work"]);
    if (selected(work) === true || /\/work(?:\/|$)/.test(location.pathname))
      return {blocked: "work_mode_detected"};
    const messages = assistantMessages();
    // ChatGPT may append an empty assistant shell after the completed message,
    // or virtualize earlier turns. Locate this job's unique result marker across
    // visible assistant messages instead of assuming the last node is the reply.
    let text = "";
    for (let i = messages.length - 1; i >= 0; i--) {
      const candidate = messages[i]?.innerText || "";
      if (candidate.includes("SFFCHAT_RESULT_BEGIN") && candidate.includes(nonce)) {
        text = candidate;
        break;
      }
    }
    if (!text) return {result: null, conversation_url: location.href};
    const next = SFFChatProtocol.completion(observation, text, generating(), Date.now(), nonce);
    observation = next.state;
    return {result: next.result, conversation_url: location.href};
  }
  browser.runtime.onMessage.addListener(message => {
    if (message.action === "inspect") return Promise.resolve(inspect());
    if (message.action === "inspect_session") return Promise.resolve(inspect(false));
    if (message.action === "submit") return start(message.job);
    if (message.action === "release") {
      if (!task || task.nonce !== message.nonce) return Promise.resolve({released: false});
      task = null; observation = null; initialUserCount = 0;
      return Promise.resolve({released: true});
    }
    if (message.action === "poll") {
      try { return Promise.resolve(poll(message.nonce)); }
      catch (error) { return Promise.resolve({blocked: `invalid_response: ${error.message}`}); }
    }
  });
})();
