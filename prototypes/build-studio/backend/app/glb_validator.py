"""Backwards-compatible alias for :mod:`app.domain.glb_validator`.

The module object itself is aliased so ``monkeypatch.setattr("app.glb_validator.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .domain import glb_validator as _impl

sys.modules[__name__] = _impl
