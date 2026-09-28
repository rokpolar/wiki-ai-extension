"""위키 적합성 휴리스틱 테스트."""

from app.bot.quality import is_wiki_worthy_candidate, is_wiki_worthy_draft


def test_motherboard_candidate_ok():
    ok, reason = is_wiki_worthy_candidate(
        page_title="MSI MAG B850M 박격포 WIFI",
        source_specs_text="AMD(소켓AM5) / AMD B850 / DDR5 / M-ATX",
        template="Motherboard",
    )
    assert ok, reason


def test_junk_candidate_rejected():
    ok, reason = is_wiki_worthy_candidate(
        page_title="[중고] 조립PC RTX 5070",
        source_specs_text="완제품 데스크탑",
        template="GPU",
    )
    assert not ok
    assert reason == "junk_keyword"


def test_gpu_candidate_ok():
    ok, reason = is_wiki_worthy_candidate(
        page_title="MSI 지포스 RTX 5070 게이밍 트리오 OC D7 12GB",
        source_specs_text="GDDR7 / CUDA / PCIe5.0",
        template="GPU",
    )
    assert ok, reason


def test_low_quality_draft_rejected():
    ok, reason = is_wiki_worthy_draft(
        fields={},
        body_wikitext="",
        coverage={"coverage_pct": 0, "required_filled": 0, "required_total": 5},
        template="GPU",
    )
    assert not ok
    assert reason == "no_required_fields"
