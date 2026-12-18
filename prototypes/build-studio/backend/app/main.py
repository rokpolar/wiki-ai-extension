"""Backwards-compatible alias for :mod:`app.api.main`.

The module object itself is aliased so ``monkeypatch.setattr("app.main.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .api import main as _impl

sys.modules[__name__] = _impl
