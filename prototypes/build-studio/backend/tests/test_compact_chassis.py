from types import SimpleNamespace

from app.adapters.sffwiki_adapter import SffwikiAdapter


def profile(title, *nodes):
    metrics = SimpleNamespace(dimensionsMm=[194, 321.5, 443], detectedNodes=[
        "socket_mobo_itx", "socket_psu_sfx", *nodes,
    ])
    sub = SimpleNamespace(wikiTitle=title, validation=SimpleNamespace(metrics=metrics))
    common = dict(id="test-case", name=title, brand=title.split()[0], subtitle="Community")
    return SffwikiAdapter._community_case(sub, {}, common)


def test_velka_3_uses_flex_only_despite_legacy_socket_name():
    case = profile("Velkase Velka 3")
    assert case.layout == "sandwich"
    assert case.supportedPsuFormFactors == ["Flex ATX"]
    assert case.supportedPsuInterfaces == ["psu.flex_atx.v1"]
    assert profile("Other").supportedPsuFormFactors == ["SFX"]


def test_a3_profiles_use_installed_mounts():
    for title in ("LIAN LI A3-mATX", "LIAN LI A3-mATX Wood Edition"):
        case = profile(title, "socket_mobo_matx", "socket_psu_atx", "socket_rad_top",
                       "socket_rad_side", "socket_fan_side_1", "socket_fan_side_2", "socket_fan_side_3")
        assert case.supportedMotherboards == ["Mini-ITX", "Micro-ATX"]
        assert set(case.supportedPsuFormFactors) == {"ATX", "SFX", "SFX-L"}
        assert case.radSupportMm == [240, 280, 360]
        assert case.fanSupport["side"] == [[120, 140], [120, 140], 120]
    assert profile("LIAN LI A3-mATX", "socket_rad_top").radSupportMm == [240, 360]


def test_nr200p_and_meshroom_published_configurations():
    nr = profile("Cooler Master MasterBox NR200P")
    mesh = profile("SSUPD Meshroom S V2")
    assert nr.layout == "direct" and nr.fanSupport["rear"] == [92]
    assert mesh.layout == "sandwich" and mesh.maxCoolerHeightMm == 74
    for case in (nr, mesh):
        assert case.supportedPsuFormFactors == ["SFX", "SFX-L"]
        assert case.radSupportMm == [240, 280]


def test_era_2_factory_spine():
    case = profile("Fractal Design Era 2", "socket_rad_top")
    assert case.layout == "sandwich"
    assert (case.maxGpuLengthMm, case.maxGpuThicknessMm, case.maxCoolerHeightMm) == (326, 63, 55)
    assert case.supportedPsuFormFactors == ["SFX", "SFX-L"]
    assert case.fanSupport["top"] == [[120, 140], [120, 140]]
    assert case.radSupportMm == [240, 280]
