(function (scope) {
  "use strict";
  const begin = "SFFCHAT_RESULT_BEGIN", end = "SFFCHAT_RESULT_END";
  const outcomes = new Set(["draft_reported", "published", "review", "done", "empty", "blocked"]);
  function parseResult(text, nonce) {
    const start = text.indexOf(begin), finish = text.indexOf(end, start + begin.length);
    if (start < 0 || finish < 0) return null;
    if (text.indexOf(begin, start + begin.length) >= 0 || text.indexOf(end, finish + end.length) >= 0)
      throw Error("multiple_result_markers");
    const raw = text.slice(start + begin.length, finish).trim()
      .replace(/^```(?:json)?\s*/i, "").replace(/\s*```$/, "")
      .replace(/^json\s*(?=\{)/i, "");
    const value = JSON.parse(raw);
    const fields = ["draft_id", "item_id", "nonce", "outcome", "reason"];
    if (value?.outcome === "published") fields.push("revision_id");
    if (value && Object.hasOwn(value, "submission")) {
      fields.push("submission");
      const ref = value.submission;
      if (!ref || typeof ref !== "object" || Array.isArray(ref) || Object.keys(ref).sort().join(",") !== "idempotency_key,preparation_id,receipt_token" ||
          !Object.values(ref).every(v => typeof v === "string" && v.length > 0 && v.length <= 160)) throw Error("invalid_submission_reference");
    }
    const keys = fields.sort().join(",");
    if (!value || Array.isArray(value) || typeof value !== "object" ||
        Object.keys(value).sort().join(",") !== keys ||
        value.nonce !== nonce || !outcomes.has(value.outcome)) throw Error("invalid_result");
    for (const key of ["item_id", "draft_id", "reason"])
      if (typeof value[key] !== "string" || value[key].length > 2000) throw Error("invalid_result_value");
    if (["draft_reported", "published"].includes(value.outcome) && !(value.item_id && value.draft_id))
      throw Error("missing_draft_id");
    if (value.outcome === "published" && (!Number.isSafeInteger(value.revision_id) || value.revision_id <= 0))
      throw Error("missing_published_revision");
    if (["review", "done"].includes(value.outcome) && !value.item_id) throw Error("missing_item_id");
    return value;
  }
  function completion(previous, text, generating, now, nonce) {
    const stable = previous?.text === text ? previous.since : now;
    const state = {text, since: stable};
    if (generating || now - stable < 4000) return {state, result: null};
    return {state, result: parseResult(text, nonce)};
  }
  scope.SFFChatProtocol = {parseResult, completion};
  if (typeof module !== "undefined") module.exports = scope.SFFChatProtocol;
})(globalThis);
