#!/usr/bin/env python3
"""The rig's develop() as a streaming process outside Blender: EXR -> lens, exposure, grain -> AgX PNG.

    /Applications/Blender.app/Contents/Resources/5.3/python/bin/python3.13 develop_stream.py IN.exr OUT.png
        [--tint cool] [--exposure 0] [--look "AgX - High Contrast"] [--paper 1] [--saturation X] [--no-grain] [--no-finish]

Same maths as cycles_studio_rig.develop, but float32 and in strips: besides the 8-bit result only a small glow copy
and one strip are alive. It needs no bpy, so it can run on the CPU while the warm worker starts the next GPU render.
"""
import argparse
import math
from pathlib import Path

import numpy as np
import OpenImageIO as oiio
import PyOpenColorIO as ocio

CONFIG = next(Path(oiio.__file__).parents[5].glob("datafiles/colormanagement/config.ocio"), None)
LUMA = np.array((0.2126, 0.7152, 0.0722), np.float32)
TINTS = {"neutral": ((1.0, 1.0, 1.0), 1.08, 0.0), "cool": ((0.94, 0.985, 1.12), 1.12, 0.0), "reference": ((0.88, 0.85, 1.9), 1.30, 0.15)}


def kernel(sigma):
    reach = max(1, int(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-reach, reach + 1) / sigma) ** 2)
    return (k / k.sum()).astype(np.float32)


def convolve(image, k, axis):
    """1-D convolution without padding: the result is shorter by len(k) - 1 along `axis`."""
    n = image.shape[axis] - len(k) + 1
    out = np.zeros([n if a == axis else s for a, s in enumerate(image.shape)], np.float32)
    for i, weight in enumerate(k):
        out += image[tuple(slice(i, i + n) if a == axis else slice(None) for a in range(3))] * weight
    return out


def blur_strip(strip, k):
    """`strip` carries len(k)//2 extra rows on both sides; columns are clamped."""
    r = len(k) // 2
    return convolve(np.pad(convolve(strip, k, 0), ((0, 0), (r, r), (0, 0)), mode="edge"), k, 1)


def axis_map(size, small, step):
    p = np.clip((np.arange(size) + 0.5) / step - 0.5, 0, small - 1.001)
    i = p.astype(int)
    return i, (p - i).astype(np.float32)


class Glow:
    def __init__(self, sigma, h, w):
        self.sigma, self.step = sigma, max(1, int(sigma / 3))
        self.small = np.zeros((h // self.step, w // self.step, 3), np.float32)
        self.h, self.w = h, w

    def add(self, y, rows):
        s = self.step
        for i in range(len(rows)):
            row = (y + i) // s
            if row < self.small.shape[0]:
                self.small[row] += rows[i, :self.small.shape[1] * s].reshape(-1, s, 3).sum(1) / (s * s)

    def finish(self):
        k = kernel(self.sigma / self.step)
        r = len(k) // 2
        self.small = blur_strip(np.pad(self.small, ((r, r), (0, 0), (0, 0)), mode="edge"), k)
        self.y, self.x = axis_map(self.h, self.small.shape[0], self.step), axis_map(self.w, self.small.shape[1], self.step)

    def rows(self, a, b):
        (yi, fy), (xi, fx) = (v[a:b] for v in self.y), self.x
        fy, fx = fy[:, None, None], fx[None, :, None]
        near, far = self.small[yi], self.small[yi + 1]
        near = near[:, xi] * (1 - fx) + near[:, xi + 1] * fx
        far = far[:, xi] * (1 - fx) + far[:, xi + 1] * fx
        return near * (1 - fy) + far * fy


def develop(source, out, tint="cool", exposure=0.0, paper=1.0, saturation=None, look="AgX - High Contrast", finish=True, grain=True, rows=128):
    reader = oiio.ImageInput.open(str(source))
    if not reader:
        raise OSError(f"cannot read {source}: {oiio.geterror()}")
    spec = reader.spec()
    w, h = spec.width, spec.height
    # The EXR is kept as half floats: 6 bytes per pixel, and a render never needs more.
    linear = np.empty((h, w, 3), np.float16)
    linear[:] = np.nan_to_num(np.asarray(reader.read_image(0, 0, 0, 3, oiio.FLOAT)).reshape(h, w, 3), posinf=64.0).clip(0, 64)
    reader.close()
    light = np.concatenate([linear[y:y + rows].astype(np.float32) @ LUMA for y in range(0, h, rows)]).ravel()
    metered = float(np.percentile(light, 88, overwrite_input=True))
    del light
    gains, default_saturation, lift = TINTS[tint]
    gains = np.array(gains, np.float32)
    scale = (paper / max(metered, 1e-6) * 2 ** (exposure + lift) / float(gains @ LUMA)) * gains
    saturation = np.float32(default_saturation if saturation is None else saturation)

    def graded(a, b):
        """Graded rows a..b, clamped at the frame, with the lens' lateral fringing."""
        zoom = 0.45 / (math.hypot(w, h) / 2) if finish else 0.0
        out = np.empty((b - a, w, 3), np.float32)
        lo, hi = max(min(a, h - 1) - 2, 0), min(max(b, 1) + 2, h)
        x = linear[lo:hi].astype(np.float32) * scale
        grey = (x @ LUMA)[:, :, None]
        x = np.maximum(grey + (x - grey) * saturation, 0)
        want = np.clip(np.arange(a, b), 0, h - 1)
        for c, z in enumerate((1 - zoom, 1, 1 + zoom)):
            if z == 1:
                out[:, :, c] = x[want - lo, :, c]
                continue
            py = np.clip((want - (h - 1) / 2) * z + (h - 1) / 2, 0, h - 1.001)
            px = np.clip((np.arange(w) - (w - 1) / 2) * z + (w - 1) / 2, 0, w - 1.001)
            yi, xi = py.astype(int), px.astype(int)
            fy, fx = (py - yi).astype(np.float32)[:, None], (px - xi).astype(np.float32)[None]
            near, far = x[yi - lo, :, c], x[yi + 1 - lo, :, c]
            out[:, :, c] = (near[:, xi] * (1 - fx) + near[:, xi + 1] * fx) * (1 - fy) + (far[:, xi] * (1 - fx) + far[:, xi + 1] * fx) * fy
        return out

    def noise(a, b):
        """White noise seeded per row, so strips agree where they overlap."""
        field = np.empty((b - a, w, 3), np.float32)
        for i, y in enumerate(range(a, b)):
            row = np.random.default_rng((1, y + 64)).standard_normal((w, 4), np.float32)
            field[i] = row[:, :1] * 0.75 + row[:, 1:] * 0.35
        return field

    config = ocio.Config.CreateFromFile(str(CONFIG))
    view = ocio.DisplayViewTransform(src="Linear Rec.709", display="sRGB", view="AgX")
    pipeline = ocio.LegacyViewingPipeline()
    pipeline.setDisplayViewTransform(view)
    if look:
        pipeline.setLooksOverrideEnabled(True)
        pipeline.setLooksOverride(look)
    cpu = pipeline.getProcessor(config).getDefaultCPUProcessor()

    soft = kernel(0.8 * w / 1700)
    r, g = len(soft) // 2, kernel(0.7)
    q = len(g) // 2
    glows = [Glow(0.008 * w, h, w), Glow(0.035 * w, h, w)] if finish else []
    softened = lambda a, b: 0.72 * (s := graded(a - r, b + r))[r:-r] + 0.28 * blur_strip(s, soft)
    for y in range(0, h, rows) if finish else ():
        strip = softened(y, min(y + rows, h))
        for glow in glows:
            glow.add(y, strip)
    for glow in glows:
        glow.finish()
    result = np.empty((h, w, 3), np.uint8)
    x2 = (np.arange(w, dtype=np.float32) - w / 2) ** 2
    for y in range(0, h, rows):
        end = min(y + rows, h)
        if finish:
            strip = 0.970 * softened(y, end) + 0.020 * glows[0].rows(y, end) + 0.010 * glows[1].rows(y, end)
            off = (x2[None] + (np.arange(y, end, dtype=np.float32) - h / 2)[:, None] ** 2) / (w * w / 4 + h * h / 4)
            strip *= (1 - 0.13 * off)[:, :, None]
            if grain:
                n = noise(y - q, end + q)
                n = 0.55 * n[q:-q] + 0.90 * blur_strip(n, g)
                strip += n * np.sqrt(strip * 6e-5 + 6e-7)
        else:
            strip = graded(y, end)
        strip = np.ascontiguousarray(np.maximum(strip, 0), np.float32)
        cpu.applyRGB(strip)
        result[y:end] = (strip.clip(0, 1) * 255 + 0.5).astype(np.uint8)
    writer = oiio.ImageOutput.create(str(out))
    spec = oiio.ImageSpec(w, h, 3, oiio.UINT8)
    spec.attribute("png:compressionLevel", 4)
    if not writer or not writer.open(str(out), spec) or not writer.write_image(result):
        raise OSError(f"cannot write {out}: {oiio.geterror()}")
    writer.close()
    return dict(paper=metered, size=(w, h))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("source"), p.add_argument("out")
    p.add_argument("--tint", choices=TINTS, default="cool")
    p.add_argument("--exposure", type=float, default=0.0), p.add_argument("--paper", type=float, default=1.0)
    p.add_argument("--saturation", type=float), p.add_argument("--look", default="AgX - High Contrast")
    p.add_argument("--no-grain", action="store_true"), p.add_argument("--no-finish", action="store_true")
    a = p.parse_args()
    print(develop(a.source, a.out, a.tint, a.exposure, a.paper, a.saturation, a.look, not a.no_finish, not a.no_grain))
