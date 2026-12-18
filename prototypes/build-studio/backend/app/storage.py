"""Backwards-compatible alias for :mod:`app.adapters.storage`.

The module object itself is aliased so ``monkeypatch.setattr("app.storage.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .adapters import storage as _impl

sys.modules[__name__] = _impl
