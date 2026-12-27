"""Cycles device selection with a fake ``bpy``: priority, explicit choices and CPU fallback."""
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.cycles_device import GPU_BACKENDS, RENDER_DEVICE_ENV, configure_cycles_device

ROOT = Path(__file__).resolve().parents[2]


class Preferences:
    """Cycles add-on preferences: ``built`` backends can be selected, ``devices`` are what it finds."""

    def __init__(self, built=GPU_BACKENDS, devices=(), broken=()):
        self.built, self.found, self.broken = built, devices, broken
        self.tried, self.devices, self._type = [], [], "NONE"

    @property
    def compute_device_type(self):
        return self._type

    @compute_device_type.setter
    def compute_device_type(self, value):
        if value != "NONE":
            self.tried.append(value)
            if value not in self.built:
                raise TypeError(f'enum "{value}" not found')
        self._type = value

    def refresh_devices(self):
        if self._type in self.broken:
            raise RuntimeError("driver error")
        # Blender lists the CPU, and keeps entries of backends it looked at before.
        self.devices = [SimpleNamespace(name=f"{kind} {n}", type=kind, use=kind == "CPU")
                        for n, kind in enumerate(("CPU", *self.found))]

    def used(self):
        return [device.type for device in self.devices if device.use]


@pytest.fixture
def blender(monkeypatch):
    monkeypatch.delenv(RENDER_DEVICE_ENV, raising=False)

    def install(prefs):
        addons = {"cycles": SimpleNamespace(preferences=prefs)} if prefs else {}
        monkeypatch.setitem(sys.modules, "bpy", SimpleNamespace(
            context=SimpleNamespace(preferences=SimpleNamespace(addons=addons))))
        return SimpleNamespace(cycles=SimpleNamespace(device="unset"))

    return install


@pytest.mark.parametrize("first", range(len(GPU_BACKENDS)))
def test_auto_takes_the_first_backend_with_a_device(blender, capsys, first):
    prefs = Preferences(devices=GPU_BACKENDS[first:][::-1])
    scene = blender(prefs)
    assert configure_cycles_device(scene) == GPU_BACKENDS[first]
    assert scene.cycles.device == "GPU" and prefs.compute_device_type == GPU_BACKENDS[first]
    assert prefs.tried == list(GPU_BACKENDS[:first + 1])
    assert prefs.used() == [GPU_BACKENDS[first]]
    assert f"Cycles device: GPU {GPU_BACKENDS[first]}" in capsys.readouterr().out


def test_priority_order():
    assert GPU_BACKENDS == ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI")


def test_auto_skips_backends_missing_from_the_build_and_broken_drivers(blender, capsys):
    prefs = Preferences(built=("CUDA", "HIP"), devices=("CUDA", "HIP"), broken=("CUDA",))
    scene = blender(prefs)
    assert configure_cycles_device(scene, "auto") == "HIP" and scene.cycles.device == "GPU"
    out = capsys.readouterr().out
    assert "OPTIX unavailable (not in this Blender build)" in out
    assert "CUDA unavailable (RuntimeError: driver error)" in out


def test_every_gpu_of_the_backend_is_used(blender):
    prefs = Preferences(devices=("CUDA", "OPTIX", "OPTIX"))
    configure_cycles_device(blender(prefs))
    assert prefs.used() == ["OPTIX", "OPTIX"]


@pytest.mark.parametrize("backend", GPU_BACKENDS)
def test_explicit_backend_is_the_only_one_tried(blender, monkeypatch, backend):
    prefs = Preferences(devices=GPU_BACKENDS)
    scene = blender(prefs)
    monkeypatch.setenv(RENDER_DEVICE_ENV, f" {backend.lower()} ")
    assert configure_cycles_device(scene) == backend
    assert prefs.tried == [backend] and prefs.used() == [backend]


def test_explicit_backend_without_a_device_falls_back_to_the_cpu(blender, capsys):
    prefs = Preferences(devices=("CUDA",))
    scene = blender(prefs)
    assert configure_cycles_device(scene, "optix") == "CPU"
    assert scene.cycles.device == "CPU" and prefs.compute_device_type == "NONE"
    assert prefs.tried == ["OPTIX"]  # never quietly another GPU backend
    assert "fallback, no usable GPU for optix" in capsys.readouterr().out


def test_cpu_does_not_look_for_a_gpu(blender, monkeypatch):
    prefs = Preferences(devices=GPU_BACKENDS)
    scene = blender(prefs)
    monkeypatch.setenv(RENDER_DEVICE_ENV, "cpu")
    assert configure_cycles_device(scene) == "CPU"
    assert scene.cycles.device == "CPU" and prefs.tried == []


def test_the_argument_overrides_the_environment(blender, monkeypatch):
    monkeypatch.setenv(RENDER_DEVICE_ENV, "cuda")
    assert configure_cycles_device(blender(Preferences(devices=("CUDA",))), "cpu") == "CPU"


@pytest.mark.parametrize("value", ["", "auto", "AUTO"])
def test_auto_spellings(blender, monkeypatch, value):
    monkeypatch.setenv(RENDER_DEVICE_ENV, value)
    assert configure_cycles_device(blender(Preferences(devices=("HIP",)))) == "HIP"


def test_unknown_value_means_auto(blender, capsys):
    assert configure_cycles_device(blender(Preferences(devices=("CUDA",))), "vulkan") == "CUDA"
    assert "unknown STUDIO_RENDER_DEVICE='VULKAN'; using auto" in capsys.readouterr().out


@pytest.mark.parametrize("prefs", [
    Preferences(), Preferences(built=()), Preferences(devices=GPU_BACKENDS, broken=GPU_BACKENDS), None])
def test_no_gpu_renders_on_the_cpu(blender, capsys, prefs):
    scene = blender(prefs)
    assert configure_cycles_device(scene) == "CPU"
    assert scene.cycles.device == "CPU"
    assert "Cycles device: CPU (fallback" in capsys.readouterr().out


class LockedDevice:
    """A device that is found but cannot be switched on."""

    def __init__(self, kind):
        self.name = self.type = kind

    @property
    def use(self):
        return False

    @use.setter
    def use(self, value):
        if value:
            raise RuntimeError("device lost")


def test_a_device_that_cannot_be_enabled_falls_back_to_the_cpu(blender, capsys):
    prefs = Preferences()
    prefs.refresh_devices = lambda: setattr(prefs, "devices", [LockedDevice("CUDA")])
    scene = blender(prefs)
    assert configure_cycles_device(scene, "cuda") == "CPU"
    assert scene.cycles.device == "CPU" and prefs.compute_device_type == "NONE"
    out = capsys.readouterr().out
    assert "CUDA could not be activated (RuntimeError: device lost)" in out
    assert "Cycles device: CPU (fallback" in out and "Cycles device: GPU" not in out


@pytest.mark.parametrize("error", [TypeError("enum GPU not found"), RuntimeError("no kernel"), AttributeError("x")])
def test_a_scene_that_refuses_the_gpu_falls_back_to_the_cpu(blender, capsys, error):
    class Cycles:
        device = "unset"

        def __setattr__(self, name, value):
            if value == "GPU":
                raise error
            super().__setattr__(name, value)

    prefs = Preferences(devices=("OPTIX", "CUDA"))
    scene = blender(prefs)
    scene.cycles = Cycles()
    assert configure_cycles_device(scene) == "CPU"
    assert scene.cycles.device == "CPU" and prefs.compute_device_type == "NONE"
    assert f"OPTIX could not be activated ({type(error).__name__}" in capsys.readouterr().out


def test_auto_tries_the_next_backend_when_activation_fails(blender):
    prefs = Preferences()

    def refresh():
        kind = prefs.compute_device_type
        prefs.devices = [LockedDevice("OPTIX")] if kind == "OPTIX" else [
            SimpleNamespace(name="GTX", type="CUDA", use=False)]

    prefs.refresh_devices = refresh
    scene = blender(prefs)
    assert configure_cycles_device(scene) == "CUDA"
    assert scene.cycles.device == "GPU" and prefs.used() == ["CUDA"]


def test_preferences_that_cannot_be_reset_still_give_the_cpu(blender, capsys):
    class Stuck(Preferences):
        def __setattr__(self, name, value):
            if name == "compute_device_type":
                raise RuntimeError("locked")
            super().__setattr__(name, value)

    scene = blender(Stuck())
    assert configure_cycles_device(scene) == "CPU" and scene.cycles.device == "CPU"
    assert "could not reset the Cycles preferences" in capsys.readouterr().out


def test_blender_without_refresh_devices(blender):
    prefs = Preferences(devices=("CUDA",))
    older = SimpleNamespace(compute_device_type="NONE", devices=[])

    def get_devices():
        prefs.refresh_devices()
        older.devices = prefs.devices

    older.get_devices = get_devices
    assert configure_cycles_device(blender(older), "cuda") == "CUDA"


# --- wiring -----------------------------------------------------------------------------------


@pytest.mark.parametrize("script", ["render_model.py", "render_glb_preview.py"])
def test_scripts_configure_the_device_before_rendering(script):
    source = (ROOT / "backend/app" / script).read_text()
    engine, device, render = (source.index(text) for text in (
        'scene.render.engine = "CYCLES"', "\nconfigure_cycles_device(scene)", "bpy.ops.render.render("))
    assert engine < device < render


def test_gpu_is_opt_in_for_deployments():
    base = (ROOT / "deploy/docker-compose.yml").read_text()
    override = (ROOT / "deploy/docker-compose.gpu.yml").read_text()
    setting = "STUDIO_RENDER_DEVICE: ${STUDIO_RENDER_DEVICE:-auto}"
    assert setting in base and setting in override
    assert "nvidia" not in base.lower() and "Dockerfile.renderer.gpu" not in base
    assert re.search(r"driver: nvidia\s+count: .*\s+capabilities: \[gpu\]", override)
    dockerfile = override.split("dockerfile:")[1].split()[0]
    assert (ROOT / "deploy" / dockerfile).is_file()
