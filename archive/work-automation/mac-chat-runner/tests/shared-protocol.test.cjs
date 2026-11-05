const { test } = require("node:test");
const assert = require("node:assert/strict");
const cases = require("./protocol-cases.json");
const { parseResult } = require("../extension/protocol.js");
for (const fixture of cases) test(`shared protocol: ${fixture.name}`, () => {
  const packet = { nonce: "nonce", outcome: "draft_reported", item_id: "seed", draft_id: "draft", reason: "", ...fixture.changes };
  if (fixture.repeat) packet.reason = fixture.repeat.repeat(fixture.count);
  const parse = () => parseResult("SFFCHAT_RESULT_BEGIN\n" + JSON.stringify(packet) + "\nSFFCHAT_RESULT_END", "nonce");
  if (fixture.valid) assert.deepEqual(parse(), packet); else assert.throws(parse);
});
