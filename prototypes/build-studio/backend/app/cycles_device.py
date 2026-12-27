"""Choose the Cycles render device inside Blender: a GPU when there is one, the CPU otherwise.

``STUDIO_RENDER_DEVICE`` is ``auto`` (default), ``cpu``, or one GPU backend: ``optix``, ``cuda``,
``hip``, ``metal`` or ``oneapi``. A missing driver, an unsupported Blender build or a host without
a GPU never fails a render job; the log says which device was used and why.
"""
from __future__ import annotations

import os
from typing import Any

RENDER_DEVICE_ENV = "STUDIO_RENDER_DEVICE"
GPU_BACKENDS = ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI")  # auto takes the first that has a device
CPU = "CPU"
AUTO = "AUTO"


def _log(message: str) -> None:
    print(f"[studio-render] {message}", flush=True)  # goes to the job's render.log


def _requested(preference: str | None) -> str:
    value = (preference if preference is not None else os.getenv(RENDER_DEVICE_ENV, "")).strip().upper()
    if value in ("", AUTO):
        return AUTO
    if value == CPU or value in GPU_BACKENDS:
        return value
    _log(f"unknown {RENDER_DEVICE_ENV}={value!r}; using auto")
    return AUTO


def _cycles_preferences() -> Any | None:
    try:
        import bpy

        return bpy.context.preferences.addons["cycles"].preferences
    except (ImportError, AttributeError, KeyError):
        return None


def _enable_backend(prefs: Any, backend: str) -> list[str]:
    """Use every device of ``backend`` and no other; returns their names, empty when there are none."""
    try:
        prefs.compute_device_type = backend  # TypeError: this Blender build does not have the backend
        refresh = getattr(prefs, "refresh_devices", None) or prefs.get_devices  # before Blender 3.0
        refresh()
        devices = list(prefs.devices)
    except Exception as exc:  # a broken driver must not fail the job
        reason = "not in this Blender build" if isinstance(exc, TypeError) else f"{type(exc).__name__}: {exc}"
        _log(f"{backend} unavailable ({reason})")
        return []
    names = [device.name for device in devices if device.type == backend]
    if not names:
        _log(f"{backend} unavailable (no device)")
        return []
    for device in devices:
        device.use = device.type == backend
    return names


def configure_cycles_device(scene: Any, preference: str | None = None) -> str:
    """Set ``scene.cycles.device``; returns the backend in use, or ``"CPU"``.

    ``preference`` overrides ``STUDIO_RENDER_DEVICE``. Call it after selecting the Cycles engine.
    """
    requested = _requested(preference)
    if requested == CPU:
        scene.cycles.device = CPU
        _log("Cycles device: CPU (requested)")
        return CPU
    prefs = _cycles_preferences()
    if prefs is None:
        _log("Cycles preferences unavailable")
    else:
        for backend in GPU_BACKENDS if requested == AUTO else (requested,):
            if names := _enable_backend(prefs, backend):
                scene.cycles.device = "GPU"
                _log(f"Cycles device: GPU {backend} ({', '.join(names)})")
                return backend
        try:
            prefs.compute_device_type = "NONE"
        except Exception:  # scene.cycles.device alone already selects the CPU
            pass
    scene.cycles.device = CPU
    _log(f"Cycles device: CPU (fallback, no usable GPU for {requested.lower()})")
    return CPU
