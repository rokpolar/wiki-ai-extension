"""Map extracted product values to Wiki template fields without an LLM; leave unknown values
empty. Reuse central schema mappings. Source values are not validated Product Records:
units, provenance and identity are checked separately when records are saved.
"""

from __future__ import annotations

from app.products.infobox import category_for_template, rendered_infobox, template_params
from app.products.schema import CATEGORIES
from app.products.values import wiki_safe


def _vendor(chipset: str | None) -> str | None:
    if not isinstance(chipset, str) or not chipset:
        return None
    for vendor in CATEGORIES["gpu"]["fields"]["chipset_vendor"]["choices"]:
        if chipset.startswith(vendor):
            return vendor
    return None


def _map_fields(product: dict, category: str) -> dict[str, str]:
    specs = product.get("specs") or {}
    rendered = {
        key: value
        for key, value in specs.items()
        if key in CATEGORIES[category]["fields"] and isinstance(value, str) and value.strip()
    }
    for key, value in (product.get("extra_specs") or {}).items():
        if key in CATEGORIES[category]["fields"] and isinstance(value, str) and value.strip():
            rendered.setdefault(key, value)
    if category == "gpu":
        if not rendered.get("memory_type") and isinstance(specs.get("memory"), str):
            rendered["memory_type"] = specs["memory"]
        if not rendered.get("boost_clock") and isinstance(specs.get("base_clock"), str):
            rendered["boost_clock"] = specs["base_clock"]
        if vendor := _vendor(specs.get("chipset")):
            rendered.setdefault("chipset_vendor", vendor)
    fields = rendered_infobox(category, rendered)
    if (
        category == "gpu"
        and isinstance(specs.get("power"), str)
        and specs["power"].strip()
        and not (rendered.get("board_power") or rendered.get("chip_tdp"))
    ):
        # A retailer's unlabeled "power" is not proof of board-power vs chip-TDP basis.
        fields[CATEGORIES[category]["fields"]["board_power"]["param"]] = specs["power"]
    if product.get("product_name"):
        fields["이름"] = product["product_name"]
    if product.get("manufacturer") and "제조사" in template_params(category):
        fields["제조사"] = product["manufacturer"]
    return {key: wiki_safe(value) for key, value in fields.items()}


def extra_facts(product: dict) -> list[dict[str, str]]:
    """Return confirmed facts without template fields; do not insert them into infoboxes
    automatically.
    """
    facts = []
    if product.get("model_number"):
        facts.append({"name": "모델번호", "value": product["model_number"]})
    extra = product.get("extra_specs") or {}
    for name, value in extra.items():
        if value:
            facts.append({"name": name, "value": value})
    return facts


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
    category = category_for_template(template_name or "")
    fields = _map_fields(product, category) if category else {}
    warnings = list(product.get("warnings") or [])
    if category is None:
        warnings.append(f"'{template_name}' 틀은 자동 매핑이 없습니다. fields는 비워 둡니다.")
        missing: list[str] = []
    else:
        missing = [
            name
            for name in template_params(category)
            if name not in {"사진", "버전"} and name not in fields
        ]
    if not any(key not in {"이름", "제조사"} for key in fields) and not extra_facts(product):
        warnings.append("no_mapped_specs: 이름 등 제품 식별 정보만 추출됨; 원문 사양을 확인하세요.")
    return {
        "title": product.get("product_name"),
        "template_name": template_name,
        "fields": fields,
        "facts": extra_facts(product),
        "missing_fields": missing,
        "warnings": warnings,
        "source_urls": [product.get("source_url")] if product.get("source_url") else [],
        "image_candidates": list(product.get("images") or []),
        "extraction_status": product.get("extraction_status", "partial"),
        "structured_extraction_status": product.get("structured_extraction_status", "unknown"),
        "spec_candidates": product.get("spec_candidates", []),
        "next_actions": product.get("next_actions", []),
    }
