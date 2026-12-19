"""Backwards-compatible alias for :mod:`app.adapters.model_jobs`.

The module object itself is aliased so ``monkeypatch.setattr("app.model_jobs.X", ...)``
patches the implementation module that callers actually use.
"""
import sys

from .adapters import model_jobs as _impl

if __name__ == "__main__":
    from .config import get_settings

    _impl.run_worker(get_settings().STUDIO_JOBS_DIR)
else:
    sys.modules[__name__] = _impl
