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


def test_all_seed_case_glbs_pass_gpu_and_fan_socket_validation():
    from pathlib import Path
    from app.domain.glb_validator import validate_glb_bytes

    models_dir = Path(__file__).resolve().parents[2] / "public/models"
    case_files = [
        "CH170-DIGITAL.glb", "Dan-A4-H2O.glb", "Define-7.glb", "HYTE-X50.glb",
        "LP-P8.glb", "M2-Round.glb", "MCPRUE-Apollo-S-v5.glb", "MCPRUE-Apollo-SE-Air.glb",
        "Meshify-2.glb", "Mood.glb", "North-XL.glb", "North.glb",
        "Ridge.glb", "T1.glb", "Terra.glb", "Z20.glb",
    ]
    for fn in case_files:
        res = validate_glb_bytes((models_dir / fn).read_bytes(), "case", file_name=fn)
        by_id = {c.id: c for c in res.checks}
        assert by_id["datum"].severity == "pass", f"{fn}: {by_id['datum']}"
        assert by_id["nodes"].severity == "pass", f"{fn}: {by_id['nodes']}"
        assert by_id["gpu-sockets"].severity == "pass", f"{fn}: {by_id['gpu-sockets']}"
        assert by_id["fan-sockets"].severity == "pass", f"{fn}: {by_id['fan-sockets']}"


def test_mount_options_persists_gpu_socket_id():
    from app.domain.models import MountOptions

    opts = MountOptions.model_validate({"gpuSocketId": "socket_gpu_riser", "gpuMountMode": "horizontal"})
    stored = opts.to_storage()
    assert stored["gpuSocketId"] == "socket_gpu_riser"
    bad = MountOptions.model_validate({"gpuSocketId": "not_a_gpu_socket"})
    assert "gpuSocketId" not in bad.to_storage()
