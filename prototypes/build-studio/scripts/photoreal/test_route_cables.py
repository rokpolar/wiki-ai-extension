"""Cross-check the photo adapter against the repository GLBs without Blender."""
import json
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


class Wiring(unittest.TestCase):
    def export(self, name, study=False, inspect=False, **overrides):
        build = json.loads((HERE / "examples" / name).read_text())
        build.update(overrides)
        self.assertEqual(build["cables"], "auto")
        public = HERE.parents[1] / "public"
        build["base"] = [str(public / build["base"])]
        for mount in build["mounts"]:
            mount["glb"] = str(public / mount["glb"])
        with tempfile.TemporaryDirectory() as out:
            path = Path(out) / "leads.glb"
            cmd = ["node", str(HERE / "route-cables.mjs"), str(path)]
            if inspect:
                cmd.append("--inspect-power")
            proc = subprocess.run(cmd,
                                  env={**os.environ, "VITE_CABLE_STUDY": "1" if study else "0"},
                                  input=json.dumps(build), text=True, capture_output=True, timeout=90)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout.strip().splitlines()[-1])
            data = path.read_bytes()
        magic, version, length, size, chunk = struct.unpack_from("<4sIII4s", data)
        self.assertEqual((magic, version, length, chunk), (b"glTF", 2, len(data), b"JSON"))
        doc = json.loads(data[20:20+size])
        self.assertTrue(doc["meshes"])
        self.assertIn("SFF_Sleeve", {m["name"] for m in doc["materials"]})
        return report

    def test_t1(self):
        report = self.export("t1.json")
        self.assertIn("cable_gpu_12v2x6", report["leads"])
        self.assertLess(report["leads"]["cable_atx_24pin"], 240)
        self.assertTrue(report["replace"])
        self.assertFalse(report["cableLengths"])
        self.assertFalse(report["powerReport"])

    def test_explicit_switch_wins_over_defaults_and_preserves_omissions(self):
        report = self.export("terra.json", cableStudy=True)
        rows = {row["connector"]: row for row in report["powerReport"]}
        self.assertEqual(rows["eps8"]["status"], "omitted")
        self.assertNotIn("routedMm", rows["eps8"])
        self.assertEqual(rows["atx24"]["status"], "matched")
        direct = self.export("t1.json", study=True, cableStudy=False, cableLengthsMm={"atx24": 315})
        self.assertFalse(direct["powerReport"])
        self.assertFalse(direct["folded"])

    def test_invalid_study_settings_fail_before_geometry_is_read(self):
        for config in ({"cableStudy": "false"}, {"cableLengthsMm": {"gpu": 130}},
                       {"cableLengthsMm": {"pcie8": 0}}, {"cableLengthsMm": {"atx24": True}}):
            proc = subprocess.run(["node", str(HERE / "route-cables.mjs")],
                                  input=json.dumps({"base": ["unread.glb"], **config}), text=True,
                                  capture_output=True, timeout=20)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(next(iter(config)), proc.stderr)
            self.assertNotIn("ENOENT", proc.stderr)

    def test_custom_lengths_leave_other_catalog_lengths_intact(self):
        report = self.export("t1.json", cableLengthsMm={"atx24": 50})
        lengths = report["cableLengths"]
        self.assertEqual(lengths["cable_atx_24pin"]["status"], "overrun")
        self.assertEqual(lengths["cable_atx_24pin"]["targetMm"], 50)
        self.assertNotIn("cable_atx_24pin", report["folded"])
        self.assertEqual(lengths["cable_gpu_12v2x6"]["targetMm"], 400)

    def test_stock_length_and_ties(self):
        report = self.export("t1.json", study=True)
        self.assertIn("cable_atx_24pin", report["folded"])
        self.assertEqual(report["cableLengths"]["cable_atx_24pin"]["status"], "matched")
        self.assertAlmostEqual(report["leads"]["cable_atx_24pin"], 300, delta=2)
        self.assertIn("cable_gpu_12v2x6", report["tied"])
        self.assertFalse(report["omitted"])

    def test_loki_inspection_routes_all_leads_before_isolation(self):
        report = self.export("z20-loki.json", study=True, inspect=True)
        self.assertIn("aux_cpu_fan", report["leads"])
        lengths = report["cableLengths"]
        self.assertEqual({k: v["targetMm"] for k, v in lengths.items()},
                         {"cable_atx_24pin": 450, "cable_gpu_12v2x6": 450, "cable_eps_8pin": 550})
        self.assertTrue(all(v["status"] == "matched" for v in lengths.values()))

    def test_long_atx_power_supply(self):
        report = self.export("z20-focus.json", inspect=True)
        self.assertEqual([r["targetMm"] for r in report["powerReport"]], [610, 700, 700])
        self.assertTrue(all(r["status"] == "matched" for r in report["powerReport"]))

    def test_terra_outlet_storage(self):
        report = self.export("terra.json", study=True)
        self.assertIn(report["storage"]["cable_atx_24pin"], ["serpentine", "edge"])
        self.assertAlmostEqual(report["leads"]["cable_atx_24pin"], 300, delta=3)
        self.assertIn("cable_gpu_12v2x6", report["leads"])

    def test_terra(self):
        report = self.export("terra.json")
        self.assertIn("aux_cpu_fan", report["leads"])
        self.assertIn("cable_eps_8pin", report["omitted"])
        self.assertNotIn("cable_eps_8pin", report["leads"])
