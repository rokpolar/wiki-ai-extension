from app.mcp_server.instructions import INSTRUCTIONS
from app.mcp_server.tools.studio import _case_design_error


def test_case_motion_from_first_render():
    assert "panelRole" in INSTRUCTIONS and "travelSpace" in INSTRUCTIONS
    assert "socket_gpu_" in INSTRUCTIONS
    left = dict(
        kind="box",
        name="L",
        extras=dict(part=1, label="L", panelRole="left", travelSpace="gltf", travel=[-100, 0, 0]),
    )
    right = dict(
        kind="box",
        name="R",
        extras=dict(part=2, label="R", panelRole="right", travelSpace="gltf", travel=[100, 0, 0]),
    )
    gpu = dict(kind="marker", name="socket_gpu_pcie", extras=dict(mountInterface="pcie.x16.v1"))
    gpu2 = dict(
        kind="marker",
        name="socket_gpu_riser",
        extras=dict(mountInterface="pcie.x16.v1", label="후면 라이저"),
    )
    assert not _case_design_error([left, right, dict(left, name="trim"), gpu])
    assert not _case_design_error([left, right, gpu, gpu2])
    assert _case_design_error([left, right, dict(kind="marker")])  # missing socket_gpu_*
    assert _case_design_error(
        [
            left,
            right,
            dict(kind="marker", name="socket_gpu_pcie", extras=dict(mountInterface="bad")),
        ]
    )
    assert _case_design_error([left, gpu])
    for changes in [dict(part=1), dict(travel=[0, 100, 0]), dict(travelSpace=""), dict(part=True)]:
        assert _case_design_error([left, dict(right, extras={**right["extras"], **changes}), gpu])
