"""Backwards-compatible alias for :mod:`app.adapters.glb_optimizer`.

The module object itself is aliased so ``monkeypatch.setattr("app.glb_optimizer.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .adapters import glb_optimizer as _impl

sys.modules[__name__] = _impl
