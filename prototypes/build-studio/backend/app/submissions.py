"""Backwards-compatible alias for :mod:`app.adapters.submissions`.

The module object itself is aliased so ``monkeypatch.setattr("app.submissions.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .adapters import submissions as _impl

sys.modules[__name__] = _impl
