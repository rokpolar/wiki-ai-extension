"""Backwards-compatible alias for :mod:`app.services.submission_services`.

The module object itself is aliased so ``monkeypatch.setattr("app.submission_services.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .services import submission_services as _impl

sys.modules[__name__] = _impl
