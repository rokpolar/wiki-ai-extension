"""Backwards-compatible alias for :mod:`app.adapters.r2`.

The module object itself is aliased so ``monkeypatch.setattr("app.r2.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .adapters import r2 as _impl

sys.modules[__name__] = _impl
