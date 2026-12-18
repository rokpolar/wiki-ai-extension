"""Backwards-compatible alias for :mod:`app.adapters.sffwiki_adapter`.

The module object itself is aliased so ``monkeypatch.setattr("app.sffwiki_adapter.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .adapters import sffwiki_adapter as _impl

sys.modules[__name__] = _impl
