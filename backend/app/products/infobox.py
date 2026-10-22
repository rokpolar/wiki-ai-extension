"""One parameter mapping for rendered Record values and unverified source extracts.

Callers own validation and escaping. This module never turns an extract into a Record.
"""

from app.products.schema import CATEGORIES

GPU_COMPOSITE_PARAMS = ("크기", "메모리")


def category_for_template(template_name: str) -> str | None:
    name = template_name.replace("_", " ").strip().casefold()
    return next(
        (
            key
            for key, spec in CATEGORIES.items()
            if name in {key.replace("_", " "), spec["template"].casefold()}
        ),
        None,
    )


def template_params(category: str) -> list[str]:
    schema = CATEGORIES[category]
    params = ["이름"] + (["사진"] if schema.get("photo", True) else [])
    for spec in (*schema["fields"].values(), *schema.get("configurations", {}).values()):
        if spec.get("param") and spec["param"] not in params:
            params.append(spec["param"])
    if category != "motherboard":
        params.insert(2, "제조사")
    if category == "gpu":
        params.extend(param for param in GPU_COMPOSITE_PARAMS if param not in params)
    if category == "cpu":
        params.append("코어/스레드")
    if category == "ssd":
        params.append("읽기/쓰기 속도")
    if category == "ram":
        params.append("SKU 사양")
    return params


def rendered_infobox(category: str, fields: dict[str, str]) -> dict[str, str]:
    schema = CATEGORIES[category]["fields"]

    def has_value(key):
        return bool(fields.get(key)) and fields[key] != "해당 없음"

    result = {
        spec["param"]: fields[key]
        for key, spec in schema.items()
        if spec.get("param") and fields.get(key)
    }
    if category == "gpu":
        size = [
            f"{label} {fields[key]}"
            for key, label in (("length", "길이"), ("height", "높이"), ("thickness", "두께"))
            if has_value(key)
        ]
        if has_value("slot_width"):
            size.append(fields["slot_width"].replace(" 슬롯", "슬롯", 1))
        if size:
            result[GPU_COMPOSITE_PARAMS[0]] = ", ".join(size)
        memory = " ".join(fields[key] for key in ("memory_size", "memory_type") if has_value(key))
        if memory:
            result[GPU_COMPOSITE_PARAMS[1]] = memory
        power_param = schema["board_power"]["param"]
        if has_value("board_power"):
            result[power_param] = "보드 전력 " + fields["board_power"]
        elif has_value("chip_tdp"):
            result[power_param] = "칩 TDP " + fields["chip_tdp"]
    if category == "cpu_cooler" and has_value("total_height"):
        result[schema["total_height"]["param"]] = "전체 " + fields["total_height"]
    if category == "cpu":
        counts = [fields[key] for key in ("cores", "threads") if has_value(key)]
        if counts:
            result["코어/스레드"] = " / ".join(counts)
    if category == "ssd":
        speeds = [
            f"{label} {fields[key]}"
            for key, label in (("read_speed", "읽기"), ("write_speed", "쓰기"))
            if has_value(key)
        ]
        if speeds:
            result["읽기/쓰기 속도"] = " / ".join(speeds)
    return result
