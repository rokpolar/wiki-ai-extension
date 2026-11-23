"""Audit vocabulary. A finding reports evidence for a reader; it never blocks publication."""

SEVERITY_WEIGHT = {"high": 8, "medium": 3, "low": 1, "info": 0}
GROUPS = (
    "identity",
    "infobox",
    "sources",
    "source_links",
    "body",
    "images",
    "image_model",
    "structure",
)
# Wiki category each product template is expected to carry.
EXPECTED_CATEGORY = {
    "case": "분류:Case",
    "motherboard": "분류:메인보드",
    "modt": "분류:MoDT",
    "cpu_cooler": "분류:CPU쿨러",
    "fan": "분류:Fan",
    "psu": "분류:PSU",
    "gpu": "분류:GPU",
    "cpu": "분류:CPU",
    "ram": "분류:DRAM",
    "ssd": "분류:SSD",
    "accessory": "분류:잡템",
    "monitor": "분류:Monitor",
}
CATEGORY_ALIASES = {"분류:파워서플라이": "분류:PSU"}
PSU_RECOMMENDED = ("dimensions", "efficiency", "modularity", "connectors", "fan", "warranty")
# Facts the PSU infobox has no field for. They belong in sourced body text.
PSU_BODY_TOPICS = {
    "+12V 출력": r"\+?12\s*V",
    "ATX 규격": r"ATX\s*\d\.\d",
    "PCIe 전원 규격": r"PCIe\s*\d\.\d|12V-2x6|12VHPWR",
    "팬 베어링·동작 방식": r"베어링|FDB|세미\s*팬리스|제로\s*RPM",
    "제품 번호·SKU": r"\b[A-Z]{2,}-[A-Z0-9-]{3,}\b",
    "출시 시점·출시가": r"출시",
    "제품군 버전 차이": r"이전\s*버전|전작|V\d",
}

ISSUES = {
    "MISSING_MANUFACTURER": ("high", "공식 자료로 제조사를 확인해 채운다."),
    "NAME_MISMATCH": ("medium", "문서 제목과 인포박스 이름 중 정확한 제품명을 확인해 맞춘다."),
    "PROJECTION_IDENTITY_MISMATCH": ("medium", "정규화 사양의 제조사·모델을 문서 제목과 맞춘다."),
    "SKU_IDENTITY_MISMATCH": ("medium", "모델 번호와 SKU가 같은 제품인지 출처로 확인한다."),
    "VERSION_SCOPE_UNCLEAR": (
        "medium",
        "버전별 사실을 공통 사양에서 분리해 `버전`을 붙인 인포박스를 버전마다 하나씩 쓴다.",
    ),
    "REVISION_INFOBOX_INVALID": (
        "high",
        "같은 이름·제조사에 서로 다른 `버전`을 붙인 인포박스를 버전마다 하나씩만 두고, 정규화 사양은 첫 인포박스에만 둔다.",
    ),
    "REVISION_INFOBOXES_MISSING": (
        "low",
        "정규화 사양 revisions에 있는 버전을 `버전`이 붙은 인포박스로 나눠 다시 쓴다.",
    ),
    "MISSING_CORE_SPEC": ("high", "해당 모델의 출처를 찾아 핵심 사양을 채운다."),
    "MISSING_RECOMMENDED_SPEC": ("low", "모델별 출처가 있으면 채우고, 없으면 비워 둔다."),
    "INFOBOX_VALUE_NONSTANDARD": ("low", "표준 표기로 고칠 수 있는지 값과 조건을 확인한다."),
    "INFOBOX_FORMAT_NORMALIZABLE": ("info", "다음 수정 때 표준 표기로 자동 정리된다."),
    "PROJECTION_MISSING": ("medium", "출처를 확인한 뒤 정규화 사양을 생성한다."),
    "PROJECTION_INVALID": ("high", "인포박스 표시값과 정규화 사양을 다시 생성해 맞춘다."),
    "DIMENSION_AXIS_INVALID": ("high", "공식 치수를 확인해 W×D×H 순서로 고친다."),
    "DIMENSION_AXIS_ORDER": ("low", "치수를 W×D×H 순서로 다시 적는다."),
    "INTERNAL_NOTE_EXPOSED": ("medium", "작성 과정의 메모나 지시문을 본문에서 제거한다."),
    "INJECTED_INSTRUCTION": ("high", "원자료의 지시문을 본문에서 제거한다."),
    "SOURCE_MISSING": ("high", "모델과 일치하는 출처를 찾아 연결한다."),
    "FIELD_SOURCE_DANGLING": ("high", "없는 출처를 가리키는 source_ids를 바로잡는다."),
    "FIELD_SOURCE_MISSING": ("medium", "수치에 실제 출처를 연결한다."),
    "SOURCE_MODEL_MISMATCH": ("medium", "해당 모델을 설명하는 출처로 교체한다."),
    "SOURCE_LOCATOR_PLACEHOLDER": ("low", "출처 안의 표나 문단 위치를 구체적으로 적는다."),
    "SOURCE_SHARED_ACROSS_MODELS": ("low", "가능하면 모델별 제품 페이지를 출처로 추가한다."),
    "SOURCE_UNREACHABLE": ("medium", "대체 출처를 찾거나 보관본을 확인한다."),
    "BODY_CITATION_MISSING": ("low", "주요 주장에 각주를 연결한다."),
    "BODY_EMPTY": ("high", "제품을 확인한 뒤 출처가 있는 본문을 작성한다."),
    "BODY_THIN": ("info", "길이는 참고 지표다. 제품별 내용이 있는지 확인한다."),
    "BODY_REPEATED_SKELETON": ("medium", "사양 나열 대신 제품별 특징을 조사해 다시 쓴다."),
    "BODY_LANGUAGE_MIX": ("medium", "언어가 섞인 표현과 기술 용어를 한국어로 바로잡는다."),
    "IMAGE_MISSING": ("medium", "권리가 확인된 대표 이미지를 찾는다."),
    "IMAGE_FILE_NOT_FOUND": ("high", "파일 이름을 고치거나 권리가 확인된 파일을 다시 지정한다."),
    "IMAGE_RIGHTS_EVIDENCE_INSUFFICIENT": (
        "medium",
        "파일 설명에 출처와 라이선스 근거를 기록한다. 권리가 없다는 판정은 아니다.",
    ),
    "CATEGORY_MISSING": ("medium", "틀에 맞는 분류가 붙도록 문서를 확인한다."),
    "CATEGORY_ALIAS_DUPLICATE": ("low", "같은 뜻의 분류 중 표준 분류만 남긴다."),
    "CATEGORY_TEMPLATE_MISMATCH": ("medium", "문서 범주와 인포박스 틀 중 틀린 쪽을 고친다."),
    "DUPLICATE_PAGE": ("high", "같은 제품 문서인지 확인하고 사람이 병합 여부를 정한다."),
    "TEST_PAGE": ("info", "삭제하지 않고 별도 정리 목록에서 처리한다."),
    "UNMARKED_TEST_PAGE": ("low", "테스트 문서인지 확인하고 표시 여부를 정한다."),
}
