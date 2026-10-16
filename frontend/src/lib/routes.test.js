import { expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { ALL_ROUTES, navItemsFor, safeReturnPath, isAdminOnlyRoute } from "./routes.js";

it("has matching server/client routes and no legacy web menu", () => {
  const source = readFileSync(new URL("../../../backend/app/api/spa.py", import.meta.url), "utf8");
  const paths = [...source.match(/SPA_ROUTES = \(([\s\S]*?)\)/)[1].matchAll(/"([^"]+)"/g)].map((m) => m[1]);
  expect(new Set(paths)).toEqual(new Set(ALL_ROUTES));
  expect(navItemsFor(false).map((v) => v.path)).toEqual(["/mcp-drafts"]);
  expect(navItemsFor(true).map((v) => v.path)).toEqual(["/mcp-drafts", "/admin/dashboard"]);
  expect(isAdminOnlyRoute("/admin/dashboard")).toBe(true);
});
it("preserves private draft login returns but rejects unknown/external targets", () => {
  expect(safeReturnPath("/ai-extension/mcp-drafts?draft_id=drf_1&approval_request_id=apr_1", "/ai-extension")).toBe("/mcp-drafts?draft_id=drf_1&approval_request_id=apr_1");
  for (const url of ["https://evil.test", "//evil.test", "/append", "/login"]) expect(safeReturnPath(url)).toBe("/");
});
