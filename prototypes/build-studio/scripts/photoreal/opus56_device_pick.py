"""Reference device choice for Blender 5.3.1 Cycles: one device, driver checked, discrete before integrated.

In Blender: backend, name, why = activate(bpy.context.scene). Outside Blender: python3 opus56_device_pick.py runs the
checks at the bottom on made-up device lists. Only the Metal path has run on real hardware.
"""
import re

BACKENDS = ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL")
FAST_APU = re.compile(r"\b80[4-6]\dS\b")  # Strix Halo; other AMD iGPUs score below the CPU next to them
NO_RT = re.compile(r"\b(GTX|GT|MX) ?\d", re.I)


def integrated(info: str, name: str) -> bool:
    """Read the driver's own flag from _cycles.system_info(); names alone mistake Arc B390 for a card."""
    name = name.removesuffix(" (Display)")  # Cycles adds it to the device list only
    block = re.search(rf"^\t{re.escape(name)}\n((?:\t\t.*\n)*)", info, re.M)
    flag = block and re.search(r"(?:hipDeviceAttributeIntegrated|CU_DEVICE_ATTRIBUTE_INTEGRATED|host_unified_memory)\s+(\d)", block[1])
    if flag:
        return flag[1] == "1"
    return not re.search(r"NVIDIA|Tesla|\bRX\b|Radeon PRO [WV]|Arc\S* (Pro )?[AB](?:\d[1-8]0|\d[05])\b", name, re.I)


def choose(found: dict, info: str = "", allow_slow_apu: bool = False):
    """found: backend -> _cycles.available_devices(backend). Returns (backend, device tuple or None, reasons)."""
    reasons, usable = [], []
    for backend in BACKENDS:
        for device in found.get(backend, ()):
            name, kind, driver_ok = device[0], device[1], device[8]
            if kind != backend:
                continue
            shared = backend == "METAL" or integrated(info, name)
            if not driver_ok:
                reasons.append(f"{name}: driver too old for {backend}")  # Cycles would silently use the CPU
            elif backend == "HIP" and shared and not FAST_APU.search(name) and not allow_slow_apu:
                reasons.append(f"{name}: integrated Radeon, CPU expected to be faster")
            elif (backend == "OPTIX") == bool(NO_RT.search(name)) and backend in ("OPTIX", "CUDA"):
                continue  # RTX through OptiX, GTX through CUDA
            else:
                usable.append(((not shared, -BACKENDS.index(backend)), backend, device))
    if not usable:
        return "CPU", None, reasons or ["no supported GPU"]
    _, backend, device = max(usable, key=lambda u: u[0])
    return backend, device, reasons


def activate(scene, **options):
    import _cycles
    import bpy
    prefs = bpy.context.preferences.addons["cycles"].preferences
    built = [b for b, there in zip(("CUDA", "OPTIX", "HIP", "METAL", "ONEAPI"), _cycles.get_device_types()) if there]
    backend, device, reasons = choose({b: _cycles.available_devices(b) for b in built}, _cycles.system_info(), **options)
    if device is None:
        scene.cycles.device = "CPU"
        return "CPU", "CPU", reasons
    prefs.compute_device_type = backend
    prefs.refresh_devices()
    for entry in prefs.devices:
        entry.use = entry.type == backend and entry.id == device[2]
    prefs.metalrt, prefs.use_hiprt, prefs.use_oneapirt = "AUTO", True, True
    scene.cycles.device = "GPU"
    scene.cycles.denoising_use_gpu = bool(device[5])
    return backend, device[0], reasons


if __name__ == "__main__":
    def dev(name, kind, ok=True):
        return (name, kind, f"{kind}_{name}", False, True, True, False, True, ok, False)

    def hip(name, flag):
        return f"\t{name}\n\t\thipDeviceAttributeIntegrated\t\t\t{flag}\n\n"

    nv, old = dev("NVIDIA GeForce RTX 4060", "OPTIX"), dev("NVIDIA GeForce RTX 3060", "OPTIX", False)
    igpu, card = dev("AMD Radeon(TM) Graphics", "HIP"), dev("AMD Radeon RX 7900 XTX", "HIP")
    b580, b390 = dev("Intel(R) Arc(TM) B580 Graphics", "ONEAPI"), dev("Intel(R) Arc(TM) B390 GPU", "ONEAPI")
    info = hip(igpu[0], 1) + hip(card[0], 0)
    cases = [
        ("Ryzen iGPU + RTX", {"OPTIX": [nv], "HIP": [igpu]}, nv),
        ("Ryzen iGPU + Radeon card", {"HIP": [igpu, card]}, card),
        ("Ryzen iGPU + Arc card", {"HIP": [igpu], "ONEAPI": [b580]}, b580),
        ("Ryzen iGPU alone", {"HIP": [igpu]}, None),
        ("Ryzen iGPU driving a display", {"HIP": [dev(igpu[0] + " (Display)", "HIP")]}, None),
        ("Strix Halo", {"HIP": [s := dev("AMD Radeon 8060S Graphics", "HIP")]}, s),
        ("old NVIDIA driver", {"OPTIX": [old]}, None),
        ("Arc iGPU B390 + Arc B580", {"ONEAPI": [b390, b580]}, b580),
        ("GTX through CUDA", {"OPTIX": [dev("NVIDIA GeForce GTX 1660 SUPER", "OPTIX")], "CUDA": [g := dev("NVIDIA GeForce GTX 1660 SUPER", "CUDA")]}, g),
        ("data-centre card", {"OPTIX": [t := dev("NVIDIA L4", "OPTIX")], "CUDA": [dev("NVIDIA L4", "CUDA")]}, t),
        ("Mac", {"METAL": [m := dev("Apple M2 (GPU - 10 cores)", "METAL")]}, m),
    ]
    for label, found, want in cases:
        backend, device, why = choose(found, info)
        assert device == want, (label, backend, device)
        print(f"ok  {label:28} -> {backend:7} {device[0] if device else ''} {'; '.join(why) if device is None else ''}")
