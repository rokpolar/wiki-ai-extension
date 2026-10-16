import { describe, expect, it } from "vitest";

import { addFiles, imagesOnly } from "./imageFiles.js";
import {
  ROUTE_ADMIN_QUEUE,
  ROUTE_APPEND,
  ROUTE_DCIMPORT,
  ROUTE_HOME,
  ROUTE_MCP_DRAFTS,
  safeReturnPath,
  isAdminOnlyRoute,
  navItemsFor,
  normalizeRoute,
  routeFromPathname,
  slideDirection
} from "./routes.js";
import { swipeDirection } from "./swipe.js";
import { createEmptyStatus, progressFor, statusFromResponse, statusText } from "./taskStatus.js";
import {
  CUSTOM_TEMPLATE_VALUE,
  isBlockedTemplateName,
  resolveSelectedTemplate,
  templateSelection
} from "./templates.js";

const file = (name, type = "image/png", size = 10) => new File([new Uint8Array(size)], name, { type, lastModified: 1 });

describe("routes", () => {
  it("normalizes paths and falls back to home", () => {
    expect(normalizeRoute("/append/")).toBe(ROUTE_APPEND);
    expect(normalizeRoute("")).toBe(ROUTE_HOME);
    expect(normalizeRoute("/unknown")).toBe(ROUTE_HOME);
    expect(routeFromPathname("/ai-extension/admin/queue", "/ai-extension")).toBe(ROUTE_ADMIN_QUEUE);
    expect(routeFromPathname("/ai-extension", "/ai-extension")).toBe(ROUTE_HOME);
  });

  it("only offers admin screens to admins", () => {
    expect(navItemsFor(false).map((item) => item.path)).toEqual([ROUTE_HOME, ROUTE_APPEND, ROUTE_MCP_DRAFTS]);
    expect(navItemsFor(true).map((item) => item.path)).toContain(ROUTE_DCIMPORT);
    expect(isAdminOnlyRoute(ROUTE_DCIMPORT)).toBe(true);
    expect(isAdminOnlyRoute(ROUTE_APPEND)).toBe(false);
  });

  it("computes slide direction", () => {
    expect(slideDirection(ROUTE_HOME, ROUTE_APPEND)).toBe(1);
    expect(slideDirection(ROUTE_APPEND, ROUTE_HOME)).toBe(-1);
  });

  it("preserves a private draft link after login and rejects external redirects", () => {
    const target = "/ai-extension/mcp-drafts?draft_id=drf_1&approval_request_id=apr_1";
    expect(safeReturnPath(target, "/ai-extension")).toBe("/mcp-drafts?draft_id=drf_1&approval_request_id=apr_1");
    expect(safeReturnPath("https://evil.test", "/ai-extension")).toBe(ROUTE_HOME);
    expect(safeReturnPath("//evil.test", "/ai-extension")).toBe(ROUTE_HOME);
    expect(safeReturnPath("/ai-extension/login", "/ai-extension")).toBe(ROUTE_HOME);
  });
});

describe("taskStatus", () => {
  it("maps progress by step", () => {
    expect(progressFor({ status: "PROGRESS", step: "ai_extract" })).toBe(66);
    expect(progressFor({ status: "PENDING" })).toBe(4);
    expect(progressFor({ status: "FAILURE" })).toBe(100);
  });

  it("uses the screen failure message", () => {
    expect(statusText({ status: "FAILURE" }, "실패했습니다")).toBe("실패했습니다");
    expect(statusText({ status: "PROGRESS", step: "model_switch" }, "")).toBe("모델을 변경합니다");
  });

  it("builds success links for drafts and saved pages", () => {
    const saved = statusFromResponse({ status: "SUCCESS", result: { url: "u", draft: false } }, "");
    expect(saved).toMatchObject({ level: "success", wikiUrl: "u", wikiLabel: "문서 보러가기" });
    const draft = statusFromResponse({ status: "SUCCESS", result: { url: "e", draft: true, source_url: "s" } }, "");
    expect(draft).toMatchObject({ wikiLabel: "위키 편집 화면 열기", sourceUrl: "s" });
    expect(createEmptyStatus().visible).toBe(false);
  });
});

describe("templates", () => {
  const templates = [{ name: "GPU" }, { name: "Case" }];

  it("blocks the review template in any namespace", () => {
    expect(isBlockedTemplateName("틀:후기")).toBe(true);
    expect(isBlockedTemplateName("GPU")).toBe(false);
  });

  it("restores saved template selections", () => {
    expect(templateSelection(templates, "GPU")).toEqual({ templateName: "GPU", templateCustom: "" });
    expect(templateSelection(templates, "Mine", "Mine")).toEqual({
      templateName: CUSTOM_TEMPLATE_VALUE,
      templateCustom: "Mine"
    });
    expect(templateSelection(templates, "후기")).toEqual({ templateName: "", templateCustom: "" });
    expect(resolveSelectedTemplate(CUSTOM_TEMPLATE_VALUE, " Mine ")).toBe("Mine");
  });
});

describe("imageFiles", () => {
  it("keeps images only and removes duplicates up to the limit", () => {
    const a = file("a.png");
    const b = file("b.png");
    expect(imagesOnly([a, file("doc.pdf", "application/pdf")])).toEqual([a]);
    expect(addFiles([a], [a, b, file("c.png"), file("d.png")], 3).map((f) => f.name)).toEqual(["a.png", "b.png", "c.png"]);
  });

  it("replaces the single representative image", () => {
    const a = file("a.png");
    const b = file("b.png");
    expect(addFiles([a], [b], 1)).toEqual([b]);
    expect(addFiles([a], [], 1)).toEqual([a]);
  });
});

describe("swipe", () => {
  it("requires a mostly horizontal gesture", () => {
    expect(swipeDirection(200, 0, 100, 10)).toBe(1);
    expect(swipeDirection(100, 0, 200, 10)).toBe(-1);
    expect(swipeDirection(100, 0, 130, 0)).toBe(0);
    expect(swipeDirection(100, 0, 200, 120)).toBe(0);
  });
});

describe("theme", () => {
  it("follows the wiki skin-theme cookie", async () => {
    const { wikiThemeFromCookie } = await import("../theme.js");
    const cookie = (value) => `a=1; mwclientpreferences=${encodeURIComponent(value)}; b=2`;
    expect(wikiThemeFromCookie(cookie("vector-feature-limited-width-clientpref~1!skin-theme~night"))).toBe("dark");
    expect(wikiThemeFromCookie(cookie("skin-theme~day"))).toBe("light");
    expect(wikiThemeFromCookie(cookie("skin-theme~os"))).toBe(null);
    expect(wikiThemeFromCookie("a=1")).toBe(null);
  });
});
