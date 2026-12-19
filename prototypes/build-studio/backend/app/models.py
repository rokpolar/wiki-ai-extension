"""Backwards-compatible alias for :mod:`app.domain.models`.

The module object itself is aliased so ``monkeypatch.setattr("app.models.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .domain import models as _impl

sys.modules[__name__] = _impl
