"""Run a complete synchronous operation without holding up the ASGI event loop."""

from functools import partial

import anyio.to_thread


async def run_sync(function, *args, **kwargs):
    # Keep AnyIO's default cancellation shielding: a write must finish before its
    # caller is cancelled. Context variables (request diagnostics/auth) propagate.
    return await anyio.to_thread.run_sync(partial(function, *args, **kwargs))
