"""Backwards-compatible alias for :mod:`app.adapters.wiki_auth`.

The module object itself is aliased so ``monkeypatch.setattr("app.wiki_auth.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .adapters import wiki_auth as _impl

sys.modules[__name__] = _impl
