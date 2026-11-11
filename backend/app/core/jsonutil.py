"""Typed fallback JSON reads and bounded numeric inputs."""

import json


def loads(value, fallback):
    try:
        loaded = json.loads(value or "")
    except (TypeError, json.JSONDecodeError):
        return fallback
    return loaded if isinstance(loaded, type(fallback)) else fallback


def clamp(value, low, high):
    return max(low, min(value, high))
