import { afterEach, expect, it, vi } from "vitest";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetModules();
});

it("returns to the wiki when the workspace has a different origin", async () => {
  vi.stubGlobal("window", { location: { origin: "https://workspace.test" } });
  vi.stubGlobal("WIKI_PUBLIC_URL", "https://wiki.test/w/");
  const { WIKI_HOME } = await import("./links.js");
  expect(WIKI_HOME).toBe("https://wiki.test/");
});

it("keeps the local development origin when no wiki URL is configured", async () => {
  vi.stubGlobal("window", { location: { origin: "http://localhost:5173" } });
  const { WIKI_HOME } = await import("./links.js");
  expect(WIKI_HOME).toBe("http://localhost:5173/");
});
