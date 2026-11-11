"""Patch the former acquisition bindings at their new owning modules."""

import importlib

OWNERS = {
    "ensure": ["app.images.jobs"],
    "judge_product_match": ["app.images.judgment"],
    "default_file_lookup": ["app.images.upload"],
    "default_html_fetcher": ["app.images.acquisition"],
    "apply_photo_field": ["app.images.photo_field"],
    "connect": [
        "app.images.acquisition",
        "app.images.backfill_apply",
        "app.images.backfill_manifest",
        "app.images.backfill_view",
        "app.images.jobs",
        "app.images.views",
    ],
    "_now": [
        "app.images.acquisition",
        "app.images.backfill_apply",
        "app.images.backfill_manifest",
        "app.images.backfill_view",
        "app.images.jobs",
    ],
}


def patch_photo_dependency(monkeypatch, name, value):
    for module in OWNERS[name]:
        monkeypatch.setattr(importlib.import_module(module), name, value)
