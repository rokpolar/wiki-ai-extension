"""Backwards-compatible alias for :mod:`app.adapters.converter`.

The module object itself is aliased so ``monkeypatch.setattr("app.converter.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .adapters import converter as _impl

sys.modules[__name__] = _impl
