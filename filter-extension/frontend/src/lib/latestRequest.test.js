import { describe, expect, it } from "vitest";
import { createLatestRequest } from "./latestRequest.js";
const deferred = () => { let resolve, reject; const promise = new Promise((yes, no) => { resolve = yes; reject = no; }); return { promise, resolve, reject }; };
describe("latest selection", () => {
  it.each(["success", "error"])("ignores an obsolete %s and its finally", async (outcome) => {
    const request = createLatestRequest(), old = deferred(), current = deferred();
    const events = [];
    const handlers = (name) => ({ success: (data) => events.push([name, data]), error: () => events.push([name, "error"]), finish: () => events.push([name, "finish"]) });
    let previousSignal;
    const first = request.run((signal) => { previousSignal = signal; return old.promise; }, handlers("CPU"));
    const second = request.run(() => current.promise, handlers("Case"));
    expect(previousSignal.aborted).toBe(true);
    if (outcome === "success") old.resolve("obsolete"); else old.reject(new Error("obsolete"));
    await first;
    expect(events).toEqual([]);
    current.resolve("latest");
    await second;
    expect(events).toEqual([["Case", "latest"], ["Case", "finish"]]);
  });
  it("cancellation protects every callback", async () => {
    const request = createLatestRequest(), pending = deferred(), events = [];
    const run = request.run(() => pending.promise, {success: () => events.push("success"), error: () => events.push("error"), finish: () => events.push("finish")});
    request.cancel(); pending.resolve({}); await run;
    expect(events).toEqual([]);
  });
});
