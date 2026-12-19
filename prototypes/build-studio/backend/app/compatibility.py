"""Backwards-compatible alias for :mod:`app.domain.compatibility`.

The module object itself is aliased so ``monkeypatch.setattr("app.compatibility.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .domain import compatibility as _impl

sys.modules[__name__] = _impl
