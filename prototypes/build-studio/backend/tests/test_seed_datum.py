"""The bundled models against the shared mounting rules: which ones fail, and why."""

import copy
from pathlib import Path

import pytest

from app.adapters.sffwiki_adapter import load_seed
from app.domain import glb_validator
from app.domain.glb_validator import RULES, _datum, validate_glb_bytes

PUBLIC = Path(__file__).resolve().parents[2] / "public"
# Models whose datum names a real variant of their mount, or an older name of it.
FIXED = {
    "ATX-X870E.glb": "mobo.atx.v1", "MATX-B850M.glb": "mobo.matx.v1", "TFX-500W.glb": "psu.tfx.v1",
    "NF-A14x25-G2.glb": "fan.140.v1", "AXP90-X53-Black.glb": "cooler.cpu.v1",
    "NH-L9a-AM5-chromax-black.glb": "cooler.cpu.v1", "ProArt-RTX-4080-SUPER.glb": "pcie.x16.v1",
}
# Known problems of the models themselves; the rules must keep reporting them.
STILL_FAILING = {
    **dict.fromkeys(("CH170-DIGITAL", "Dan-A4-H2O", "LP-P8", "M2-Round", "Mood", "Ridge", "T1", "Terra", "Z20"),
                    {"case-extras"}),
    **dict.fromkeys(("AXP90-X47", "B850-I", "NF-A12x25", "PA120", "ROG-Loki-1000W", "TCreate-Black", "TCreate-White",
                     "TridentZ5"), {"tris"}),
    "SF1000": {"tris", "size"},
}


def bundled_models():
    seed = load_seed()
    items = [(case["glbUrl"], "case") for case in seed["cases"] if case.get("glbUrl")]
    for part in seed["parts"]:
        if part.get("glbUrl"):
            aio = part["category"] == "cooler" and (part.get("specs") or {}).get("coolerStyle") == "aio"
            items.append((part["glbUrl"], "aio" if aio else part["category"]))
    return dict(items)


def check_all():
    failures, interfaces = {}, {}
    for url, category in bundled_models().items():
        path = PUBLIC / url.lstrip("/")
        result = validate_glb_bytes(path.read_bytes(), category, None, 1 << 30, path.name)
        interfaces[path.name] = result.metrics.mountInterface
        if failed := {check.id for check in result.checks if check.severity == "fail"}:
            failures[path.name] = failed
    return failures, interfaces


def test_seven_bundled_models_are_fixed_and_none_breaks(monkeypatch):
    assert len(bundled_models()) == 56
    failures, interfaces = check_all()
    assert failures == {f"{name}.glb": ids for name, ids in STILL_FAILING.items()} and len(failures) == 18
    assert {name: interfaces[name] for name in FIXED} == FIXED

    # The same models under the previous rules: the seven above failed for their datum alone.
    old = copy.deepcopy(RULES["categories"])
    for category in ("mobo", "fan_top", "fan_rear"):
        del old[category]["mountInterfaces"]
    old["psu"]["mountInterfaces"].remove("psu.tfx.v1")
    monkeypatch.setitem(RULES, "categories", old)
    monkeypatch.setattr(glb_validator, "MOUNT_INTERFACE_ALIASES", {})
    before, _ = check_all()
    assert len(before) == 25
    assert {name: ids for name, ids in before.items() if name not in failures} == dict.fromkeys(FIXED, {"datum"})


def test_interface_lists_and_defaults():
    categories = RULES["categories"]
    for fan in ("fan_top", "fan_rear"):
        assert categories[fan]["mountInterface"] == "fan.120.v1"
        assert categories[fan]["mountInterfaces"] == [f"fan.{mm}.v1" for mm in (80, 92, 120, 140, 180)]
    assert categories["mobo"]["mountInterface"] == "mobo.atx_family.v1"
    assert categories["mobo"]["mountInterfaces"] == ["mobo.atx_family.v1", "mobo.matx.v1", "mobo.atx.v1"]
    assert RULES["mountInterfaceAliases"] == {
        "gpu.pcie.v1": "pcie.x16.v1", "ram.ddr5.v1": "dimm.ddr5.v1", "cooler.am5.v1": "cooler.cpu.v1",
        "mobo.itx.v1": "mobo.atx_family.v1", "fan.91.v1": "fan.92.v1"}


@pytest.mark.parametrize("category,interface,accepted", [
    ("gpu", "gpu.pcie.v1", True), ("gpu", "gpu.vertical.v1", False), ("ram", "ram.ddr5.v1", True),
    ("cooler", "cooler.am5.v1", True), ("aio", "cooler.am5.v1", True), ("mobo", "mobo.itx.v1", True),
    ("mobo", "mobo.eatx.v1", False), ("fan_top", "fan.91.v1", True), ("fan_rear", "fan.180.v1", True),
    ("fan_rear", "fan.200.v1", False), ("psu", "psu.tfx.v1", True), ("psu", "fan.120.v1", False),
    ("cooler", "ram.ddr5.v1", False), ("case", "mobo.itx.v1", False), ("gpu", None, False), ("gpu", ["x"], False),
])
def test_datum_accepts_only_its_own_mounts(category, interface, accepted):
    identity = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    extras = {"mate_primary": {"mountInterface": interface, "assetSpecVersion": "2.0"}}
    severity, detail = _datum(RULES["categories"][category], {}, extras, {"mate_primary": identity})
    assert (severity == "pass") is accepted, detail


def test_socket_names_stay_a_separate_list():
    """An older name on a model's datum does not widen what a case socket may declare."""
    identity = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
    extras = {"mate_primary": {"mountInterface": "case.chassis.v1", "assetSpecVersion": "2.0"},
              "socket_fan_rear_1": {"mountInterface": "fan.91.v1"}}
    severity, detail = _datum(RULES["categories"]["case"], {}, extras, {"mate_primary": identity})
    assert severity == "warn" and "socket_fan_rear_1" in detail
