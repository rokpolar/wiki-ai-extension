import os, unittest, tempfile
from unittest.mock import patch
import hw_profile as hw

# OS, adapters, capacity, expected backend, RT, state cap in Mi states, tile
M, W, L = "Darwin", "Windows", "Linux"
cases = [
    (M, "Apple M1", 8, "metal", False, 2, 2048),
    (M, "Apple M2", 16, "metal", False, 4, 2048),
    (M, "Apple M3 Pro", 32, "metal", True, 4, 2048),
    (W, "Intel UHD Graphics", 16, "cpu", False, 0, 0),
    (L, "Intel Iris Xe", 16, "cpu", False, 0, 0),
    (W, "Intel Arc Graphics Meteor Lake", 16, "oneapi", True, 0, 2048),
    (L, "Intel Arc 140V Lunar Lake", 32, "oneapi", True, 0, 2048),
    (W, "Intel Arc A770", 16, "oneapi", True, 0, 2048),
    (L, "Radeon Vega 8", 16, "cpu", False, 0, 0),
    (W, "AMD Radeon 680M", 8, "cpu", False, 0, 0),
    (W, "AMD Radeon 780M", 16, "cpu", False, 0, 0),
    (L, "AMD Radeon 890M", 32, "cpu", False, 0, 0),
    (L, "AMD Radeon RX 5700", 8, "hip", False, 0, 2048),
    (W, "Radeon RX 6600", 8, "hip", True, 0, 2048),
    (L, "AMD Radeon RX 7800 XT", 16, "hip", True, 0, 2048),
    (W, "Radeon RX 9070", 16, "hip", True, 0, 2048),
    (W, "NVIDIA GTX 1660", 6, "cuda", False, 0, 2048),
    (L, "NVIDIA RTX 3060", 12, "optix", True, 0, 2048),
    (W, "NVIDIA RTX 4060", 8, "optix", True, 0, 2048),
    (L, "NVIDIA RTX 4090", 24, "optix", True, 0, 2048),
    (W, "Intel Arc Graphics+NVIDIA RTX 4060", 8, "optix", True, 0, 2048),
    (L, "Radeon 780M+NVIDIA RTX 3060", 12, "optix", True, 0, 2048),
    (L, "", 16, "cpu", False, 0, 0),
    (L, "NVIDIA L4", 16, "optix", True, 0, 2048),
    (L, "Tesla T4", 16, "optix", True, 0, 2048),
    (L, "NVIDIA A10", 16, "optix", True, 0, 2048),
    (L, "NVIDIA A100-SXM4-40GB", 16, "optix", True, 0, 2048),
    (L, "NVIDIA L40", 16, "optix", True, 0, 2048),
    (L, "NVIDIA H100", 16, "optix", True, 0, 2048),
    (L, "NVIDIA Quadro RTX 5000", 16, "optix", True, 0, 2048),
    (L, "NVIDIA RTX A6000", 16, "optix", True, 0, 2048),
    (L, "NVIDIA GeForce MX450", 16, "cuda", False, 0, 2048),
    (L, "Quadro P4000", 16, "cuda", False, 0, 2048),
    (L, "Tesla P100", 16, "cuda", False, 0, 2048),
    (L, "AMD Radeon PRO W7900", 16, "hip", True, 0, 2048),
    (L, "Radeon PRO W7800", 16, "hip", True, 0, 2048),
    (L, "Radeon PRO W6800", 16, "hip", True, 0, 2048),
    (L, "Radeon 8040S", 16, "hip", True, 0, 2048),
    (L, "Radeon 8050S", 16, "hip", True, 0, 2048),
    (L, "Radeon 8060S", 16, "hip", True, 0, 2048),
    (L, "Radeon 8065S", 16, "hip", True, 0, 2048),
    (L, "Intel(R) Arc(TM) B390 GPU", 16, "oneapi", True, 0, 2048),
    (L, "Intel(R) Graphics", 16, "oneapi", True, 0, 2048),
    (L, "AMD Radeon 610M", 16, "cpu", False, 0, 0),
    (M, "Radeon Pro 5500M", 16, "cpu", False, 0, 0),
]


class Profiles(unittest.TestCase):
    def setUp(self):
        # Linux probes are simulated even on Windows.
        fake = patch.object(os, "sysconf", return_value=131072, create=True)
        fake.start()
        self.addCleanup(fake.stop)

    def test_linux_permissions(self):
        with (
            patch.object(hw.platform, "system", return_value=L),
            patch.object(hw.os, "access", return_value=False),
            patch.object(
                hw,
                "output",
                side_effect=lambda *a: (
                    "0000:03:00.0 VGA Radeon RX 7800 XT" if a[0] == "lspci" else ""
                ),
            ),
        ):
            self.assertEqual(hw.detect()["backend"], "cpu")

    def test_failed_rocminfo(self):
        def probe(*cmd):
            return {
                "lspci": "0000:03:00.0 VGA Radeon RX 7800 XT",
                "rocminfo": "HSA runtime unavailable",
            }.get(cmd[0], "")

        with (
            patch.object(hw.platform, "system", return_value=L),
            patch.object(hw.os, "access", return_value=True),
            patch.object(hw.Path, "glob", return_value=["renderD128"]),
            patch.object(hw.shutil, "which", return_value="/usr/bin/rocminfo"),
            patch.object(hw, "output", side_effect=probe),
        ):
            self.assertEqual(hw.detect()["backend"], "cpu")

    def test_guiding(self):
        self.assertFalse(hw.guiding_enabled("CPU", True, "auto", 40))
        self.assertFalse(hw.guiding_enabled("CPU", True, "auto", 64))
        self.assertTrue(hw.guiding_enabled("CPU", True, "on", 24))
        self.assertFalse(hw.guiding_enabled("CPU", False, "auto", 64))
        self.assertFalse(hw.guiding_enabled("METAL", True, "auto", 64))

    def test_mac(self):
        with (
            patch.object(hw.platform, "system", return_value=M),
            patch.object(hw, "output", side_effect=["17179869184", "8", "Apple M2"]),
        ):
            p = hw.detect()
            self.assertEqual(
                (p["backend"], p["states"], p["threads"]), ("metal", 4194304, 7)
            )

    def test_windows(self):
        with (
            patch.object(hw.platform, "system", return_value=W),
            patch.object(
                hw,
                "output",
                side_effect=[
                    '{"cores":8,"ram":17179869184,"cards":[{"Name":"Intel Iris Xe","AdapterRAM":0}]}',
                    "NVIDIA RTX 4060, 8192",
                ],
            ),
        ):
            self.assertEqual(hw.detect()["states"], 0)

    def test_env(self):
        with (
            tempfile.TemporaryDirectory() as root,
            patch.dict(os.environ, {"LOCALAPPDATA": root}, clear=True),
        ):
            p = hw.solve(M, [("Apple M2", 0)], 16, 8)
            env = hw.environment(p)
            self.assertEqual(env["CYCLES_CONCURRENT_STATES_MAX"], "4194304")
            self.assertEqual(env["SYCL_CACHE_PERSISTENT"], "1")
            self.assertNotIn("HIP_CACHE_DIR", env)
            for k in ["OPTIX_CACHE_PATH", "SYCL_CACHE_DIR"]:
                self.assertTrue(hw.Path(env[k]).is_dir())

    def test_state_triples(self):
        keys = ["CYCLES_CONCURRENT_STATES_" + x for x in ("BASELINE", "MIN", "MAX")]
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, dict.fromkeys(keys, "999"), clear=True):
            os.environ["LOCALAPPDATA"] = root
            for system, name, gb, retry, expected in [
                (M, "Apple M1", 8, False, "2097152"),
                (M, "Apple M2", 16, False, "4194304"),
                (W, "RTX 4060", 8, False, None),
                (L, "Radeon PRO W7900", 48, False, None),
                (L, "Intel Arc A770", 16, False, None),
                (W, "RTX 4060", 8, True, "1048576"),
                (L, "GeForce MX450", 2, True, "524288"),
                (W, "Intel UHD", 16, True, None),
            ]:
                env = hw.environment(hw.solve(system, [(name, gb)], gb, 8, retry=retry))
                self.assertEqual([env.get(k) for k in keys], [expected]*3, name)

    def test_shared(self):
        for name in ["Intel(R) Arc(TM) B390 GPU", "AMD Radeon 8060S"]:
            self.assertTrue(hw.solve(W, [(name, 0)], 32, 8)["shared"])
            pair = [(name, 0), ("Intel Arc B580", 12)]
            self.assertEqual(hw.solve(W, pair, 32, 8)["name"], "Intel Arc B580")

    def test_explicit_hip(self):
        p = hw.solve(W, [("AMD Radeon 780M", 0)], 16, 8, "hip")
        self.assertEqual((p["backend"], p["shared"], p["rt"]), ("hip", True, False))

    def test_driver_flag(self):
        for backend in ("ONEAPI", "OPTIX"):
            old = ("GPU", backend, "old", False, True, True, False, True, False)
            valid = ("GPU", backend, "ok", False, True, True, False, True, True)
            short = ("GPU", backend, "legacy")
            self.assertEqual(set(hw.usable_devices([old, valid, short], backend)), {"ok", "legacy"})

    def test_retry(self):
        p = hw.solve(W, [("RTX 4060", 8)], 16, 8, "cuda", retry=True)
        self.assertEqual((p["backend"], p["states"], p["tile"]), ("cuda", 1048576, 256))

    def test_error(self):
        for msg in ["GPU out of memory", "command buffer exited", "device lost", "TDR"]:
            self.assertRegex(msg, hw.FAILURE)


def make_case(row):
    system, names, gb, backend, rt, states, tile = row

    def check(self):
        p = hw.solve(system, [(n, gb) for n in names.split("+") if n], gb, 8)
        self.assertEqual(
            (p["backend"], p["rt"], p["states"], p["tile"]),
            (backend, rt, states << 20, tile),
        )
        self.assertEqual(p["threads"], 7)
        if "+" in names:
            self.assertIn("NVIDIA", p["name"])

    return check


for i, row in enumerate(cases):
    setattr(Profiles, "test_%02d_" % i + row[1].replace(" ", "_"), make_case(row))


class Launcher(unittest.TestCase):
    def test_silent_failure_recovery(self):
        import render_xplat as launch
        from contextlib import nullcontext, redirect_stdout
        import io

        calls = []

        class Process(nullcontext):
            returncode = 0

            def __init__(self, cmd, env, **kwargs):
                super().__init__(self)
                self.pid = 42
                calls.append(hw.json.loads(env["XPLAT_PROFILE"]))
                self.stdout = ["RIG_REPORT {}"] + (
                    ["out of memory"] if len(calls) < 3 else []
                )

        def detect(device, retry=False):
            return hw.solve(W, [("RTX 4060", 8)], 16, 8, device, retry=retry)

        with (
            tempfile.TemporaryDirectory() as root,
            patch.dict(os.environ, {"LOCALAPPDATA": root}),
            patch.object(hw, "lock", return_value=nullcontext()),
            patch.object(hw, "detect", side_effect=detect),
            patch.object(hw, "blender", return_value=["blender"]),
            patch.object(launch.subprocess, "Popen", Process),
            patch.object(os, "setpriority", create=True),
            patch.object(launch.sys, "argv", ["launch"]),
            redirect_stdout(io.StringIO()),
        ):
            launch.main()
        self.assertEqual([p["backend"] for p in calls], ["optix", "cuda", "cpu"])
        self.assertEqual(calls[1]["tile"], 256)


if __name__ == "__main__":
    unittest.main()
