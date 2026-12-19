"""Backwards-compatible alias for :mod:`app.adapters.case_appearance`.

The module object itself is aliased so ``monkeypatch.setattr("app.case_appearance.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .adapters import case_appearance as _impl

sys.modules[__name__] = _impl
