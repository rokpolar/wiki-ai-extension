"""Backwards-compatible alias for :mod:`app.adapters.model_jobs`.

The module object itself is aliased so ``monkeypatch.setattr("app.model_jobs.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .adapters import model_jobs as _impl

sys.modules[__name__] = _impl
