const {test} = require("node:test");
const assert = require("node:assert/strict");
const {parseResult, completion} = require("../extension/protocol.js");
const nonce = "unit-nonce";
const value = {nonce, outcome: "draft_reported", item_id: "item-1", draft_id: "draft-1", reason: ""};
const wrap = v => `SFFCHAT_RESULT_BEGIN\n${JSON.stringify(v)}\nSFFCHAT_RESULT_END`;

test("nonce-bound result is extracted only from a complete marker", () => {
  assert.deepEqual(parseResult(wrap(value), nonce), value);
  assert.equal(parseResult("SFFCHAT_RESULT_BEGIN partial", nonce), null);
  assert.throws(() => parseResult(wrap({...value, nonce: "other"}), nonce));
  assert.throws(() => parseResult(wrap({...value, outcome: "published"}), nonce));
  assert.throws(() => parseResult(wrap({...value, draft_id: ""}), nonce));
  assert.throws(() => parseResult(wrap(value) + wrap(value), nonce));
  assert.throws(() => parseResult(wrap({...value, extra: true}), nonce));
});
test("result is withheld during streaming and until stable for four seconds", () => {
  const text = wrap(value);
  let step = completion(null, text, true, 0, nonce);
  assert.equal(step.result, null);
  step = completion(step.state, text, true, 5000, nonce);
  assert.equal(step.result, null);
  step = completion(step.state, text, false, 5001, nonce);
  assert.deepEqual(step.result, value);
  step = completion(step.state, text + "\nmore", false, 5002, nonce);
  assert.equal(step.result, null);
});
