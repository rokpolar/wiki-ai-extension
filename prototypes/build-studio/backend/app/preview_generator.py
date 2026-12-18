"""Backwards-compatible alias for :mod:`app.adapters.preview_generator`.

The module object itself is aliased so ``monkeypatch.setattr("app.preview_generator.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .adapters import preview_generator as _impl

sys.modules[__name__] = _impl
