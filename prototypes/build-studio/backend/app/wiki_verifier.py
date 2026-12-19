"""Backwards-compatible alias for :mod:`app.adapters.wiki_verifier`.

The module object itself is aliased so ``monkeypatch.setattr("app.wiki_verifier.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .adapters import wiki_verifier as _impl

sys.modules[__name__] = _impl
