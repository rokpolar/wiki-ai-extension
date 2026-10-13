import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, api, isTransient, onUnauthorized, queryString } from "./api.js";

function jsonResponse(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" }
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
  onUnauthorized(null);
});

describe("queryString", () => {
  it("skips empty values", () => {
    expect(queryString({ a: "x", b: "", c: null, d: undefined, e: 0 })).toBe("?a=x&e=0");
    expect(queryString({})).toBe("");
  });
});

describe("api", () => {
  it("prefixes /api and sends JSON", async () => {
    const fetch = vi.fn().mockResolvedValue(jsonResponse(200, { ok: true }));
    vi.stubGlobal("fetch", fetch);

    await expect(api.post("/dcimport", { json: { url: "u" }, query: { a: 1 }, headers: {"X-CSRF-Token":"browser-only"} })).resolves.toEqual({ ok: true });

    const [url, init] = fetch.mock.calls[0];
    expect(url).toBe("/api/dcimport?a=1");
    expect(init.method).toBe("POST");
    expect(init.headers["Content-Type"]).toBe("application/json");
    expect(init.headers["X-CSRF-Token"]).toBe("browser-only");
    expect(init.body).toBe('{"url":"u"}');
  });

  it("turns error bodies into ApiError", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse(400, { error: "틀을 선택하세요.", code: "EMPTY_TEMPLATE" })));
    const error = await api.get("/x").catch((err) => err);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(400);
    expect(error.code).toBe("EMPTY_TEMPLATE");
    expect(error.message).toBe("틀을 선택하세요.");
  });

  it("reports 401 unless allowed", async () => {
    const handler = vi.fn();
    onUnauthorized(handler);
    vi.stubGlobal("fetch", vi.fn().mockImplementation(async () => jsonResponse(401, { error: "로그인", code: "LOGIN_REQUIRED" })));

    await api.get("/drafts").catch(() => {});
    expect(handler).toHaveBeenCalledTimes(1);

    await api.get("/auth/me", { allow401: true }).catch(() => {});
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("maps network failures to a transient error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const error = await api.get("/x").catch((err) => err);
    expect(error.code).toBe("NETWORK_ERROR");
    expect(isTransient(error)).toBe(true);
    expect(isTransient(new ApiError(400, "X", "x"))).toBe(false);
    expect(isTransient(new ApiError(503, "X", "x"))).toBe(true);
  });

  it("keeps a readable message for non-JSON errors", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>bad gateway</html>", { status: 502 })));
    const error = await api.get("/x").catch((err) => err);
    expect(error.message).toContain("HTTP 502");
  });
});
