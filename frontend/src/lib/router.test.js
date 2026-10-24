import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

let entries, index, listener;
const settle = async () => { for (let n = 0; n < 12; n++) await Promise.resolve(); };
function location(url) {
  const parsed = new URL(url, "https://wiki.test");
  window.location = { pathname: parsed.pathname, search: parsed.search, href: parsed.href };
}
beforeEach(() => {
  vi.resetModules(); index = 0; entries = [{ url: "/mcp-drafts", state: null }];
  globalThis.window = { addEventListener: (_, fn) => { listener = fn; }, removeEventListener: () => {}, scrollTo: () => {} };
  location(entries[0].url);
  globalThis.history = {
    get state() { return entries[index].state; },
    replaceState(state, _, url) { entries[index] = { state, url: url || entries[index].url }; location(entries[index].url); },
    pushState(state, _, url) { entries.splice(++index); entries.push({ state, url }); location(url); },
    go(delta) {
      const next = index + delta;
      if (next < 0 || next >= entries.length) return;
      index = next; location(entries[index].url);
      queueMicrotask(() => listener?.({ state: entries[index].state }));
    }
  };
});
afterEach(() => { delete globalThis.window; delete globalThis.history; });

describe("dirty route transitions", () => {
  it("does not change URL or unmount route when canceled", async () => {
    const r = await import("./router.svelte.js"); r.startRouter();
    r.registerNavigationGuard(() => false);
    expect(await r.navigate("/admin/dashboard")).toBe(false);
    expect(window.location.pathname).toBe("/mcp-drafts");
    expect(r.router.route).toBe("/mcp-drafts");
    expect(entries).toHaveLength(1);
  });
  it("serializes overlapping navigation while a save/choice is pending", async () => {
    const r = await import("./router.svelte.js"); r.startRouter();
    let resolve;
    r.registerNavigationGuard(() => new Promise(done => { resolve = done; }));
    const first = r.navigate("/admin/dashboard");
    expect(await r.navigate("/login")).toBe(false);
    resolve(true); expect(await first).toBe(true);
    expect(r.router.route).toBe("/admin/dashboard");
  });
  it("restores back navigation before asking and preserves forward after cancel", async () => {
    const r = await import("./router.svelte.js"); r.startRouter();
    await r.navigate("/admin/dashboard"); await r.navigate("/mcp-drafts");
    let resolve;
    r.registerNavigationGuard(() => new Promise(done => { resolve = done; }));
    history.go(-1); await settle();
    expect(window.location.pathname).toBe("/mcp-drafts");
    resolve(false); await settle();
    expect(index).toBe(2); expect(r.router.route).toBe("/mcp-drafts");
    history.go(-1); await settle(); resolve(true); await settle();
    expect(index).toBe(1); expect(r.router.route).toBe("/admin/dashboard");
    history.go(1); await settle(); resolve(true); await settle();
    expect(index).toBe(2); expect(r.router.route).toBe("/mcp-drafts");
  });
});
