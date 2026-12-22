import pytest

from app.domain.glb_validator import _case_motion_check


def panel(part, role, travel, space="blender"):
    return dict(part=part, panelRole=role, label=role, travelSpace=space, travel=travel)


def test_case_motion_rejects_swapped_axes_and_conflicting_groups():
    left = panel(6, "left", [-100, 0, 0])
    right = panel(7, "right", [100, 0, 0])
    front = panel(1, "front", [0, -85, 0])
    rear = panel(2, "rear", [0, 0, -65], "gltf")
    assert _case_motion_check([left, right, front, rear])[0] == "pass"
    assert _case_motion_check([left, dict(right, part=6)])[0] == "fail"
    assert _case_motion_check([front, dict(rear, travelSpace="blender")])[0] == "fail"
    assert _case_motion_check([panel(8, "fixed", [0, 0, 0])])[0] == "fail"


@pytest.mark.parametrize("travel", [[], [0, 0, 1], [0, 0, 0], [0, "1", 0], [0, float("nan"), 0]])
def test_bad_motion_never_passes_on_presence_alone(travel):
    assert _case_motion_check([panel(1, "front", travel)])[0] == "fail"


def test_missing_mesh_coverage_and_empty_panels_fail():
    from app.domain.glb_validator import _case_scene_check

    left = dict(mesh=0, extras=panel(1, "left", [-100, 0, 0]))
    right = dict(mesh=0, extras=panel(2, "right", [100, 0, 0]))
    doc = dict(scenes=[dict(nodes=[0, 1])], nodes=[left, right])
    assert _case_scene_check(doc)[0] == "pass"
    del right["mesh"]
    assert _case_scene_check(doc)[0] == "fail"
    right["children"] = [2]
    doc["nodes"].append(dict(mesh=0))
    assert _case_scene_check(doc)[0] == "pass"
    doc["nodes"].append(dict(mesh=0))
    doc["scenes"][0]["nodes"].append(3)
    assert _case_scene_check(doc)[0] == "fail"


def test_approval_fails_closed(monkeypatch):
    from pathlib import Path
    from app.adapters import case_motion

    data = (Path(__file__).resolve().parents[2] / "public/models/MCPRUE-Apollo-SE-Air.glb").read_bytes()
    assert case_motion.check_case_publication(b"invalid", None)

    def unavailable(*args, **kwargs):
        raise OSError

    monkeypatch.setattr(case_motion.subprocess, "run", unavailable)
    assert "실행" in case_motion.check_case_publication(data, None)
