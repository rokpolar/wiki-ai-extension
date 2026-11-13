"""One parameter mapping for rendered Record values and unverified source extracts.

Callers own validation and escaping. This module never turns an extract into a Record.
"""

from app.core.titles import template_key
from app.products.schema import CATEGORIES
from app.products.values import render

GPU_COMPOSITE_PARAMS = ("크기", "메모리")
# These parameters are identities, an image action, or generated filter metadata.
# They are not specifications to search for on a manufacturer's product page.
NON_SPEC_PARAMS = frozenset({"이름", "제조사", "사진", "SKU 사양", "정규화 사양", "문서 상태"})


def category_for_template(template_name: str) -> str | None:
    name = template_key(template_name)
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
    params.extend(["정규화 사양", "문서 상태"])
    return params


def research_targets(category: str) -> list[dict]:
    """Map every displayed specification to supported Record inputs, including composites."""
    schema = CATEGORIES[category]
    paths = {param: [] for param in template_params(category) if param not in NON_SPEC_PARAMS}

    def add(param, *inputs):
        paths[param].extend(path for path in inputs if path not in paths[param])

    for container in ("fields", "configurations"):
        prefix = "fields." if container == "fields" else "configurations[]."
        for key, spec in schema.get(container, {}).items():
            if spec.get("param") in paths:
                add(spec["param"], prefix + key)
    if category == "gpu":
        add("크기", *("fields." + key for key in ("length", "height", "thickness", "slot_width")))
        add("메모리", "fields.memory_size", "fields.memory_type")
        add("TDP", "fields.chip_tdp")
    elif category == "cpu":
        add("코어/스레드", "fields.cores", "fields.threads")
    elif category == "ssd":
        add("읽기/쓰기 속도", "fields.read_speed", "fields.write_speed")
    elif category == "ram":
        for param, key in (
            ("용량", "capacity_gb"),
            ("동작 클럭", "speed_mts"),
            ("램 타이밍", "timings"),
            ("동작 전압", "voltage_v"),
        ):
            add(param, "skus[]." + key)
    return [{"param": param, "record_paths": inputs} for param, inputs in paths.items()]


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


_VOLUME_METHOD = {
    "external_box": "외형 기준",
    "internal": "내부 기준",
    "manufacturer_stated": "제조사 표기",
}


def _configuration_text(configs: list[dict], keys: tuple[str, ...], labels: dict) -> str | None:
    rows = []
    for config in configs:
        values = [
            f"{labels[key]} {render({'kind':'quantity','unit':config[key]['unit']}, config[key])}"
            for key in keys
            if isinstance(config.get(key), dict) and "value" in config[key]
        ]
        if values:
            context = f" ({config['condition']})" if config.get("condition") else ""
            rows.append(f"{config['name']}{context}: {', '.join(values)}")
    return "; ".join(rows) or None


def conditional_infobox_fields(category: str, fields: dict, configs: list[dict]) -> dict[str, str]:
    out: dict[str, str] = {}
    if category == "case":
        if isinstance(fields.get("volume"), dict) and "value" in fields["volume"]:
            method = (fields.get("volume_method") or {}).get("value")
            text = render({"kind": "quantity", "unit": "L"}, fields["volume"])
            out["부피"] = f"{text} ({_VOLUME_METHOD[method]})" if method in _VOLUME_METHOD else text
        if cpu := _configuration_text(
            configs, ("cpu_cooler_max_height",), {"cpu_cooler_max_height": "최대"}
        ):
            out["CPU 높이"] = cpu
        gpu = _configuration_text(
            configs,
            ("gpu_max_length", "gpu_max_thickness"),
            {"gpu_max_length": "길이", "gpu_max_thickness": "두께"},
        )
        if gpu:
            out["GPU 크기"] = gpu
    return out
