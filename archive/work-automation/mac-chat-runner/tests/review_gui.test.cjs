const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"), vm = require("node:vm"), path = require("node:path");

class Element {
  constructor() {this.children = []; this.listeners = {}; this.attributes = {}; this.value = ""; this.text = ""; this.className = ""; this.classList = {add() {}, remove() {}};}
  append(...children) {this.children.push(...children);}
  replaceChildren(...children) {this.children = [...children]; this.text = "";}
  set textContent(value) {this.text = String(value); this.children = [];}
  get textContent() {return this.text + this.children.map(child => child.textContent).join("");}
  get childElementCount() {return this.children.length;}
  setAttribute(key, value) {this.attributes[key] = value;}
  addEventListener(type, callback) {this.listeners[type] = callback;}
  trigger(type) {return this.listeners[type]?.({key: "Enter", preventDefault() {}});}
}
async function fixture(initialJobs, intent = null) {
  const html = fs.readFileSync(path.join(__dirname, "../review_gui/index.html"), "utf8");
  const nodes = Object.fromEntries([...html.matchAll(/id="([^"]+)"/g)].map(match => [match[1], new Element()]));
  nodes.filter.value = "all";
  let jobs = initialJobs;
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../review_gui/app.js"), "utf8"), {
    document: {querySelector(selector) {assert.ok(nodes[selector.slice(1)], selector); return nodes[selector.slice(1)];}, createElement: () => new Element()},
    navigator: {clipboard: {writeText: async () => {}}}, Date, Intl,
    setInterval() {}, setTimeout() {}, clearTimeout() {},
    fetch: async () => ({ok: true, json: async () => ({paused: true, state_path: "fixture.json", intent, jobs: structuredClone(jobs)})}),
  });
  await new Promise(setImmediate);
  return {nodes, html,
    async refresh(next = jobs) {jobs = next; await nodes.refresh.trigger("click");},
    filter(value) {nodes.filter.value = value; nodes.filter.trigger("change");},
    rows: () => nodes["job-list"].children,
  };
}
const job = (id, outcome, extra = {}) => ({job_id: id, seed_id: "", state: "reported", outcome, product_name: id, draft_id: "", ...extra});

test("review counts separate private drafts and publications and expose blocked results", async () => {
  const view = await fixture([
    job("private", "draft_reported", {draft_id: "drf-private"}),
    job("published", "published", {draft_id: "drf-published", revision_id: 123}),
    job("review", "review", {draft_id: "drf-review"}),
    job("blocked", "blocked"), job("done", "done"),
    job("held", "", {state: "needs_review"}), job("pending", "", {state: "pending"}),
  ]);
  for (const id of ["drafts", "published", "review", "blocked", "done", "needs", "pending"])
    assert.equal(view.nodes[`count-${id}`]?.textContent, "1", id);
  for (const status of ["draft_reported", "blocked", "published", "review", "done", "needs_review", "pending"]) {
    assert.match(view.html, new RegExp(`option value="${status}"`));
    view.filter(status); assert.equal(view.rows().length, 1, status);
  }
  view.filter("blocked");
  assert.match(view.rows()[0].children[2].children[0].className, /blocked/);
  view.filter("has-draft"); assert.equal(view.rows().length, 3);
});

test("seedless rows keep one selected job and the correct details after refresh", async () => {
  const first = job("row-one", "review"), second = job("row-two", "blocked");
  const view = await fixture([first, second]);
  view.rows()[1].trigger("click");
  assert.equal(view.rows().filter(row => row.attributes["aria-selected"] === "true").length, 1);
  assert.ok(view.nodes.detail.textContent.includes("row-two"));
  await view.refresh([{...second, result_reason: "updated second"}, first]);
  assert.equal(view.rows().filter(row => row.attributes["aria-selected"] === "true").length, 1);
  assert.ok(view.nodes.detail.textContent.includes("updated second"));
  assert.ok(view.nodes.detail.textContent.includes("row-two"));
});

test("a removed or replaced selected attempt clears stale details", async () => {
  const view = await fixture([job("old-attempt", "review")]);
  view.rows()[0].trigger("click");
  await view.refresh([job("new-attempt", "review")]);
  assert.ok(!view.nodes.detail.textContent.includes("old-attempt"));
  assert.equal(view.rows().filter(row => row.attributes["aria-selected"] === "true").length, 0);
});


test("review displays frozen mode, account, wiki, policy/schema and prompt hash", async () => {
  const view = await fixture([job("draft-row", "draft_reported", {prompt_version: "prompt-1", prompt_sha256: "hash-123"})],
    {mode: "draft", account: "account-1", wiki: "https://wiki.test", policy_version: "policy-1", schema_version: "schema-1", prompt_version: "prompt-1"});
  for (const text of ["mode=draft", "account=account-1", "wiki=https://wiki.test", "policy=policy-1", "schema=schema-1", "prompt=prompt-1"])
    assert.ok(view.nodes["state-path"].textContent.includes(text), text);
  view.rows()[0].trigger("click");
  assert.ok(view.nodes.detail.textContent.includes("hash-123"));
});
