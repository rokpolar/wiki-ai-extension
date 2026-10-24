/** Only the latest selection may commit data, errors or loading state. */
export function createLatestRequest() {
  let generation = 0;
  let controller;
  return {
    async run(load, { success, error, finish }) {
      const id = ++generation;
      controller?.abort();
      controller = new AbortController();
      try {
        const data = await load(controller.signal);
        if (id === generation) success(data);
      } catch (cause) {
        if (id === generation && cause?.name !== "AbortError") error(cause);
      } finally {
        if (id === generation) finish();
      }
    },
    cancel() {
      generation++;
      controller?.abort();
    }
  };
}
