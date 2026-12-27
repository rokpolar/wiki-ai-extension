"""Choose the Cycles render device inside Blender: a GPU when there is one, the CPU otherwise.

``STUDIO_RENDER_DEVICE`` is ``auto`` (default), ``cpu``, or one GPU backend: ``optix``, ``cuda``,
``hip``, ``metal`` or ``oneapi``.

The CPU fallback covers choosing the device: a backend that is missing from the Blender build, has no
device, has a broken driver, or raises while its devices are being enabled. It does not cover the render
itself: a GPU that fails later, such as by running out of memory, fails that job. The log says which
device was chosen and why.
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


def _error(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"


def _activate(scene: Any, prefs: Any, backend: str) -> list[str]:
    """Render on every device of ``backend`` and no other; returns their names, empty if that failed."""
    try:
        prefs.compute_device_type = backend
    except TypeError:
        _log(f"{backend} unavailable (not in this Blender build)")
        return []
    except Exception as exc:
        _log(f"{backend} unavailable ({_error(exc)})")
        return []
    try:
        refresh = getattr(prefs, "refresh_devices", None) or prefs.get_devices  # before Blender 3.0
        refresh()
        devices = list(prefs.devices)
        names = [str(device.name) for device in devices if device.type == backend]
    except Exception as exc:
        _log(f"{backend} unavailable ({_error(exc)})")
        return []
    if not names:
        _log(f"{backend} unavailable (no device)")
        return []
    try:
        for device in devices:
            device.use = device.type == backend
        scene.cycles.device = "GPU"
    except Exception as exc:
        _log(f"{backend} could not be activated ({_error(exc)})")
        return []
    return names


def _use_cpu(scene: Any, prefs: Any | None) -> None:
    scene.cycles.device = CPU
    if prefs is not None:
        try:
            prefs.compute_device_type = "NONE"  # leave no half-enabled GPU behind
        except Exception as exc:  # the scene setting above already selects the CPU
            _log(f"could not reset the Cycles preferences ({_error(exc)})")


def configure_cycles_device(scene: Any, preference: str | None = None) -> str:
    """Set ``scene.cycles.device``; returns the backend in use, or ``"CPU"``.

    ``preference`` overrides ``STUDIO_RENDER_DEVICE``. Call it after selecting the Cycles engine. ``auto``
    moves on to the next backend when one cannot be activated; a named backend goes straight to the CPU.
    """
    requested = _requested(preference)
    if requested == CPU:
        _use_cpu(scene, None)
        _log("Cycles device: CPU (requested)")
        return CPU
    prefs = _cycles_preferences()
    if prefs is None:
        _log("Cycles preferences unavailable")
    else:
        for backend in GPU_BACKENDS if requested == AUTO else (requested,):
            if names := _activate(scene, prefs, backend):
                _log(f"Cycles device: GPU {backend} ({', '.join(names)})")
                return backend
    _use_cpu(scene, prefs)
    _log(f"Cycles device: CPU (fallback, no usable GPU for {requested.lower()})")
    return CPU
