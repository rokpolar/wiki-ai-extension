"""Backwards-compatible alias for :mod:`app.api.http_guards`.

The module object itself is aliased so ``monkeypatch.setattr("app.http_guards.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .api import http_guards as _impl

sys.modules[__name__] = _impl
