"""Backwards-compatible alias for :mod:`app.adapters.sffwiki_merge`.

The module object itself is aliased so ``monkeypatch.setattr("app.sffwiki_merge.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .adapters import sffwiki_merge as _impl

sys.modules[__name__] = _impl
