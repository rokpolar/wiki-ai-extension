from app.mcp_server.instructions import INSTRUCTIONS
from app.mcp_server.tools.studio import _case_design_error


def test_case_motion_from_first_render():
    assert "panelRole" in INSTRUCTIONS and "travelSpace" in INSTRUCTIONS
    left = dict(kind="box", name="L", extras=dict(part=1, label="L", panelRole="left",
                travelSpace="gltf", travel=[-100, 0, 0]))
    right = dict(kind="box", name="R", extras=dict(part=2, label="R", panelRole="right",
                 travelSpace="gltf", travel=[100, 0, 0]))
    assert not _case_design_error([left, right, dict(left, name="trim"), dict(kind="marker")])
    assert _case_design_error([left])
    for changes in [dict(part=1), dict(travel=[0, 100, 0]), dict(travelSpace=""), dict(part=True)]:
        assert _case_design_error([left, dict(right, extras={**right["extras"], **changes})])
