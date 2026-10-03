"""추출된 제품 값을 위키 틀 필드로 옮긴다. LLM을 쓰지 않고, 없는 값은 비운다.

GPU 틀에 이미 있는 필드만 fields에 넣는다. SKU처럼 틀에 없는 값은 facts로만 돌려
인포박스에 없는 칸을 만들어 저장하지 않게 한다.
"""

from __future__ import annotations

# 현재 GPU 인포박스에 있는 칸. 위키 틀은 여기서 바꾸지 않는다.
GPU_FIELDS = (
    "이름",
    "사진",
    "제조사",
    "칩셋제조사",
    "칩셋명",
    "클럭",
    "코어 수",
    "메모리",
    "메모리 버스",
    "인터페이스",
    "크기",
    "TDP",
    "권장 파워",
    "출시일",
    "출시가격",
)

_CHIPSET_VENDORS = ("NVIDIA", "AMD", "Intel")


def _vendor(chipset: str | None) -> str | None:
    if not chipset:
        return None
    for vendor in _CHIPSET_VENDORS:
        if chipset.startswith(vendor):
            return vendor
    return None


def map_gpu(product: dict) -> dict[str, str]:
    specs = product.get("specs") or {}
    fields: dict[str, str] = {}
    if product.get("product_name"):
        fields["이름"] = product["product_name"]
    if product.get("manufacturer"):
        fields["제조사"] = product["manufacturer"]
    if vendor := _vendor(specs.get("chipset")):
        fields["칩셋제조사"] = vendor
    if specs.get("chipset"):
        fields["칩셋명"] = specs["chipset"]
    if specs.get("boost_clock") or specs.get("base_clock"):
        fields["클럭"] = specs.get("boost_clock") or specs.get("base_clock")
    if specs.get("cores"):
        fields["코어 수"] = specs["cores"]
    if specs.get("memory"):
        fields["메모리"] = specs["memory"]
    if specs.get("memory_bus"):
        fields["메모리 버스"] = specs["memory_bus"]
    if specs.get("interface"):
        fields["인터페이스"] = specs["interface"]
    if specs.get("length"):
        fields["크기"] = specs["length"]
    if specs.get("power"):
        fields["TDP"] = specs["power"]
    if specs.get("recommended_psu"):
        fields["권장 파워"] = specs["recommended_psu"]
    return fields


def extra_facts(product: dict) -> list[dict[str, str]]:
    """틀 칸이 없는 확인된 값. 자동으로 인포박스에 넣지 않는다."""
    facts = []
    if product.get("model_number"):
        facts.append({"name": "모델번호", "value": product["model_number"]})
    extra = product.get("extra_specs") or {}
    for name in ("power_connector", "outputs", "fans", "slot_width", "memory_clock", "thickness"):
        if extra.get(name):
            facts.append({"name": name, "value": extra[name]})
    return facts


_MAPPERS = {"gpu": map_gpu}


def map_product_to_template(product: dict, template_name: str) -> dict:
    if not product.get("success", True):
        return {
            "title": None,
            "template_name": template_name,
            "fields": {},
            "facts": [],
            "missing_fields": [],
            "warnings": [product.get("message") or "제품 정보를 가져오지 못했습니다."],
            "source_urls": [product.get("url") or product.get("source_url") or ""],
            "image_candidates": [],
        }
    mapper = _MAPPERS.get((template_name or "").casefold())
    fields = mapper(product) if mapper else {}
    warnings = list(product.get("warnings") or [])
    if mapper is None:
        warnings.append(f"'{template_name}' 틀은 자동 매핑이 없습니다. fields는 비워 둡니다.")
        missing: list[str] = []
    else:
        missing = [name for name in GPU_FIELDS if name != "사진" and name not in fields]
    return {
        "title": product.get("product_name"),
        "template_name": template_name,
        "fields": fields,
        "facts": extra_facts(product),
        "missing_fields": missing,
        "warnings": warnings,
        "source_urls": [product.get("source_url")] if product.get("source_url") else [],
        "image_candidates": list(product.get("images") or []),
    }
