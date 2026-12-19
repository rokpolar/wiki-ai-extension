"""Backwards-compatible alias for :mod:`app.api.submission_auth`.

The module object itself is aliased so ``monkeypatch.setattr("app.submission_auth.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .api import submission_auth as _impl

sys.modules[__name__] = _impl
