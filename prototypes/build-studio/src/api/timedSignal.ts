/** Keep the timeout active through body consumption without aborting the caller's signal. */
export function timedSignal(parent: AbortSignal | undefined, timeoutMs: number) {
  const controller = new AbortController();
  const abort = () => controller.abort();
  if (parent?.aborted) abort();
  else parent?.addEventListener('abort', abort, { once: true });
  const timer = window.setTimeout(abort, timeoutMs);
  return {
    signal: controller.signal,
    dispose() {
      window.clearTimeout(timer);
      parent?.removeEventListener('abort', abort);
    },
  };
}
