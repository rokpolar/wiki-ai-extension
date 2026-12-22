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
    assert _case_motion_check([left, dict(right, part=6)])[0] == "warn"
    assert _case_motion_check([front, dict(rear, travelSpace="blender")])[0] == "warn"
    assert _case_motion_check([panel(8, "fixed", [0, 0, 0])])[0] == "info"


@pytest.mark.parametrize("travel", [[], [0, 0, 1], [0, 0, 0], [0, "1", 0], [0, float("nan"), 0]])
def test_bad_motion_never_passes_on_presence_alone(travel):
    assert _case_motion_check([panel(1, "front", travel)])[0] == "warn"
