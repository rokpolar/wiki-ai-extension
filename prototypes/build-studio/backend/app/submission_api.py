"""Backwards-compatible alias for :mod:`app.api.submission_api`.

The module object itself is aliased so ``monkeypatch.setattr("app.submission_api.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .api import submission_api as _impl

sys.modules[__name__] = _impl
