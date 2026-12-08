"""Visibility gates at retrieval, provider dispatch and response publication."""

import asyncio
from contextlib import contextmanager
from contextvars import ContextVar

from fastapi.responses import JSONResponse

_VIEW = ContextVar("rag_visibility", default=None)


def current_view():
    return _VIEW.get()


@contextmanager
def visibility_scope(pin):
    pin.check()
    token = _VIEW.set(pin)
    try:
        yield pin
    finally:
        _VIEW.reset(token)


class GuardedJSONResponse(JSONResponse):
    def __init__(self, content, pin, error_factory, **kwargs):
        super().__init__(content, **kwargs)
        self.headers["Cache-Control"] = "no-store"
        self.pin, self.error_factory = pin, error_factory

    async def __call__(self, scope, receive, send):
        from sffwiki_rag.generations import SourceUnavailable

        try:
            acquiring = asyncio.create_task(asyncio.to_thread(self.pin.lease))
            try:
                lease = await asyncio.shield(acquiring)
            except asyncio.CancelledError:

                def cleanup(done):
                    if not done.cancelled() and done.exception() is None:
                        done.result().close()

                acquiring.add_done_callback(cleanup)
                raise
            except SourceUnavailable as exc:
                await self.error_factory(exc.code)(scope, receive, send)
                return
            try:
                # DELETE-journal read lease linearizes emission before revocation commit.
                # A slow receiver may hold this lease for at most five seconds.
                async with asyncio.timeout(5):
                    await super().__call__(scope, receive, send)
            finally:
                lease.close()
        finally:
            self.pin.close()
