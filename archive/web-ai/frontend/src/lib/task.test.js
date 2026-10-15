import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { POLL_INTERVAL_MS, runTask, task, trackTask } from "./task.svelte.js";

function jsonResponse(status, body) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

/** /api/tasks 폴링 응답을 순서대로 돌려주는 fetch 대역 */
function stubStatuses(...bodies) {
  const fetch = vi.fn();
  for (const body of bodies) {
    fetch.mockImplementationOnce(async () => (body instanceof Error ? Promise.reject(body) : jsonResponse(200, body)));
  }
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("trackTask", () => {
  it("polls until success and calls onSuccess once", async () => {
    const fetch = stubStatuses(
      { status: "PROGRESS", step: "ai_extract" },
      { status: "SUCCESS", result: { url: "https://wiki/x", draft: false } }
    );
    const onSuccess = vi.fn();

    trackTask("t1", { failureMessage: "실패", onSuccess });
    await vi.advanceTimersByTimeAsync(0);
    expect(task.progress).toBe(66);
    expect(task.busy).toBe(true);

    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS);
    expect(onSuccess).toHaveBeenCalledTimes(1);
    expect(task.wikiUrl).toBe("https://wiki/x");
    expect(task.busy).toBe(false);
    expect(fetch.mock.calls[0][0]).toBe("/api/tasks/t1");
  });

  it("retries transient poll errors before giving up", async () => {
    stubStatuses(new TypeError("offline"), { status: "SUCCESS", result: {} });
    const onSuccess = vi.fn();

    trackTask("t2", { failureMessage: "실패", onSuccess });
    await vi.advanceTimersByTimeAsync(0);
    expect(task.failure).toBe("");
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS);
    expect(onSuccess).toHaveBeenCalled();
  });

  it("shows the screen failure message and hints draft saving", async () => {
    stubStatuses({ status: "FAILURE" });
    const before = task.blinkDraftSave;

    trackTask("t3", { failureMessage: "문서 생성에 실패했습니다." });
    await vi.advanceTimersByTimeAsync(0);

    expect(task.failure).toBe("문서 생성에 실패했습니다.");
    expect(task.level).toBe("error");
    expect(task.blinkDraftSave).toBe(before + 1);
  });

  it("stops the previous poll when a new task starts", async () => {
    const fetch = stubStatuses({ status: "PROGRESS", step: "start" }, { status: "PROGRESS", step: "start" });
    trackTask("old", { failureMessage: "" });
    await vi.advanceTimersByTimeAsync(0);
    trackTask("new", { failureMessage: "" });
    await vi.advanceTimersByTimeAsync(0);
    fetch.mockResolvedValue(jsonResponse(200, { status: "PROGRESS", step: "start" }));
    await vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS);

    const polled = fetch.mock.calls.map(([url]) => url);
    expect(polled.filter((url) => url.endsWith("/old"))).toHaveLength(1);
  });
});

describe("runTask", () => {
  it("shows the server error when submission fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(jsonResponse(400, { error: "틀을 선택하세요.", code: "EMPTY_TEMPLATE" }))
    );
    const ok = await runTask(() => import("./api.js").then(({ api }) => api.post("/generate")), {
      busyMessage: "전송 중",
      failureMessage: "실패"
    });
    expect(ok).toBe(false);
    expect(task.failure).toBe("틀을 선택하세요.");
    expect(task.busy).toBe(false);
  });
});
