"""제품 범주별 구조화 스키마와 인포박스 매핑.

위키 틀의 기존 칸 이름은 바꾸지 않는다(2026-10 TemplateData 기준). 틀에 칸이 없는 값은
unmapped_facts로 돌려주고 버리지 않는다. 범주를 늘릴 때는 CATEGORIES에 추가한다.
"""

from __future__ import annotations

from copy import deepcopy

from app.plugin.diagnostics import PRODUCT_SCHEMA_VERSION


def q(unit: str, param: str | None = None, *, major: bool = True) -> dict:
    return {"kind": "quantity", "unit": unit, "param": param, "major": major}


def i(unit: str = "", param: str | None = None, *, major: bool = True) -> dict:
    return {"kind": "integer", "unit": unit, "param": param, "major": major}


def t(param: str | None = None, *, major: bool = False) -> dict:
    return {"kind": "text", "param": param, "major": major}


def e(
    choices: tuple, param: str | None = None, *, labels: dict | None = None, major: bool = True
) -> dict:
    return {
        "kind": "enum",
        "choices": choices,
        "labels": labels or {},
        "param": param,
        "major": major,
    }


def lst(item: dict, param: str | None = None, *, major: bool = True) -> dict:
    return {"kind": "list", "item": item, "param": param, "major": major}


DATE = {"kind": "date", "param": "출시일", "major": True}
PRICE = {"kind": "price", "param": "출시가격", "major": True}
WARRANTY = {"kind": "warranty", "param": "보증기간", "major": True}

IDENTITY = (
    "product_id",
    "category",
    "manufacturer",
    "model",
    "variant",
    "hardware_revision",
    "model_number",
    "aliases",
)
SOURCE_KINDS = ("official", "measured", "user_report", "retailer")

CATEGORIES: dict[str, dict] = {
    "case": {
        "template": "Case",
        "fields": {
            "dimensions": {
                "kind": "dimensions",
                "axes": ("W", "D", "H"),
                "unit": "mm",
                "param": "사이즈",
                "major": True,
            },
            "volume": q("L", "부피"),
            "volume_method": e(
                ("external_box", "internal", "manufacturer_stated"), None, major=False
            ),
            "material": lst(t(), "재질", major=False),
            "release_date": DATE,
            "radiator_support": t("수냉"),
            "pcie_slots": i("슬롯", "PCIe 슬롯"),
            "motherboard_support": lst(
                e(
                    ("mini_itx", "mini_dtx", "micro_atx", "atx"),
                    labels={
                        "mini_itx": "Mini-ITX",
                        "mini_dtx": "Mini-DTX",
                        "micro_atx": "Micro-ATX",
                        "atx": "ATX",
                    },
                ),
                "메인보드 호환",
            ),
            "psu_support": lst(e(("sfx", "sfx_l", "atx", "flex", "external")), "파워서플라이 호환"),
        },
        # 배치별 허용 공간은 같은 configuration 안에서만 짝을 맞춘다
        "configurations": {
            "cpu_cooler_max_height": q("mm", "CPU 높이"),
            "gpu_max_length": q("mm", "GPU 크기"),
            "gpu_max_thickness": q("mm", "GPU 크기"),
            "gpu_max_height": q("mm"),
            "psu_max_length": q("mm"),
            "dimensions": {
                "kind": "dimensions",
                "axes": ("W", "D", "H"),
                "unit": "mm",
                "param": None,
                "major": True,
            },
            "volume": q("L"),
            "radiator_mounts": lst({"kind": "mount", "unit": "mm", "param": None, "major": True}),
            "fan_mounts": lst({"kind": "mount", "unit": "mm", "param": None, "major": True}),
        },
    },
    "motherboard": {
        "template": "Motherboard",
        "fields": {
            "socket": t("소켓", major=True),
            "chipset": t("칩셋", major=True),
            "memory_type": e(("DDR4", "DDR5", "LPDDR5", "LPDDR5X"), "DDR 버전"),
            "memory_slots": i("슬롯", None),
            "memory_max_capacity": q("GB", None),
            "form_factor": e(
                ("mini_itx", "mini_dtx", "micro_atx", "atx", "thin_mini_itx"),
                "사이즈",
                labels={
                    "mini_itx": "Mini-ITX",
                    "mini_dtx": "Mini-DTX",
                    "micro_atx": "Micro-ATX",
                    "atx": "ATX",
                    "thin_mini_itx": "Thin Mini-ITX",
                },
            ),
            "dimensions": {
                "kind": "dimensions",
                "axes": ("W", "D"),
                "unit": "mm",
                "param": None,
                "major": True,
            },
            "vrm": t("전원부", major=True),
            "m2_slots": lst(t(), "M.2"),
            "release_date": DATE,
            "price": {**PRICE, "param": "가격"},
        },
    },
    "cpu_cooler": {
        "template": "CPU쿨러",
        "fields": {
            "cooling_type": e(
                ("air", "aio", "custom_loop"),
                "냉각 방식",
                labels={"air": "공랭", "aio": "일체형 수랭", "custom_loop": "커스텀 수랭"},
            ),
            "sockets": lst(t(), "CPU소켓"),
            "total_height": q("mm", "높이"),
            "heatsink_height": q("mm", None),
            "fan_thickness": q("mm", None),
            "fan_size": q("mm"),
            "fan_count": i(),
            "heatpipe_count": i(),
            "heatpipe_diameter": q("mm"),
            "radiator_size": q("mm", "라디에이터크기"),
            "fans": t("팬 크기/개수", major=True),
            "max_fan_speed": q("RPM", "최대 팬속"),
            "rated_tdp": q("W", "TDP"),
            "warranty": WARRANTY,
            "release_date": DATE,
            "price": PRICE,
        },
    },
    "fan": {
        "template": "Fan",
        "fields": {
            "size": q("mm", "팬 크기"),
            "thickness": q("mm", None),
            "bearing": t("베어링", major=True),
            "speed_modes": lst(q("RPM"), "팬속도"),
            "max_airflow": lst(q("CFM"), "최대풍량"),
            "max_pressure": lst(q("mmH2O"), "최대풍압"),
            "max_noise": lst(q("dBA"), "최대 소음도"),
            "connector": e(
                ("3pin", "4pin_pwm"), "커넥터 핀", labels={"3pin": "3핀", "4pin_pwm": "4핀 PWM"}
            ),
            "rgb": {"kind": "bool", "param": "LED 지원", "major": True},
            "daisy_chain": t("팬 연결 방식"),
            "warranty": WARRANTY,
            "release_date": DATE,
            "price": PRICE,
        },
    },
    "psu": {
        "template": "PSU",
        "fields": {
            "rated_output": q("W", "정격 출력"),
            "form_factor": e(
                ("sfx", "sfx_l", "atx", "flex", "tfx"),
                "폼팩터",
                labels={
                    "sfx": "SFX",
                    "sfx_l": "SFX-L",
                    "atx": "ATX",
                    "flex": "Flex ATX",
                    "tfx": "TFX",
                },
            ),
            "dimensions": {
                "kind": "dimensions",
                "axes": ("W", "D", "H"),
                "unit": "mm",
                "param": "크기",
                "major": True,
            },
            "efficiency": e(
                ("standard", "bronze", "silver", "gold", "platinum", "titanium"), "80PLUS"
            ),
            "modularity": e(
                ("non_modular", "semi_modular", "full_modular"),
                "케이블 방식",
                labels={
                    "non_modular": "일체형",
                    "semi_modular": "세미 모듈러",
                    "full_modular": "풀 모듈러",
                },
            ),
            "connectors": lst(t(), "커넥터"),
            "fan": t("냉각팬/베어링", major=True),
            "warranty": WARRANTY,
            "release_date": DATE,
            "price": PRICE,
        },
    },
    "gpu": {
        "template": "GPU",
        "fields": {
            "chipset_vendor": e(("NVIDIA", "AMD", "Intel"), "칩셋제조사"),
            "chipset": t("칩셋명", major=True),
            "boost_clock": q("MHz", "클럭"),
            "cores": i("개", "코어 수"),
            "memory_type": t(None, major=True),
            "memory_size": q("GB", None),
            "memory_bus": i("bit", "메모리 버스"),
            "interface": t("인터페이스", major=True),
            "length": q("mm", None),
            "height": q("mm", None),
            "thickness": q("mm", None),
            "slot_width": q("슬롯", None),
            "board_power": q("W", "TDP"),
            "chip_tdp": q("W", None),
            "recommended_psu": q("W", "권장 파워"),
            "release_date": DATE,
            "price": PRICE,
        },
    },
}
# 아직 스키마가 없는 범주. 정의를 추가하면 같은 흐름에 들어온다.
PLANNED = ("ram", "ssd", "cpu", "accessory")


def schema_document(category: str | None = None) -> dict:
    from app.products.contract import example_record, record_schema

    def describe(name: str) -> dict:
        spec = CATEGORIES[name]
        return {
            "template": spec["template"],
            "fields": deepcopy(spec["fields"]),
            "configurations": deepcopy(spec.get("configurations", {})),
            "json_schema": record_schema(name),
            "example": example_record(name),
        }

    names = [category] if category else list(CATEGORIES)
    unknown = [name for name in names if name not in CATEGORIES]
    if unknown:
        raise ValueError(f"스키마가 없는 범주: {', '.join(unknown)}. 지원: {', '.join(CATEGORIES)}")
    return {
        "product_schema_version": PRODUCT_SCHEMA_VERSION,
        "identity": list(IDENTITY),
        "source_kinds": list(SOURCE_KINDS),
        "value_states": ["unknown", "not_applicable"],
        "record_shape": {
            "identity_location": "top_level",
            "hardware_revision": "선택 값. 공식 자료에 별도 revision 표기가 없으면 null로 두며, 미기재만으로 보류하지 않음",
            "fields": "각 필드 값은 객체. 수치/문자열/enum은 value, 목록은 items 키 사용",
            "sources": "sources의 source_id를 주요 필드 객체의 source_ids 배열에서 참조",
            "unsupported_fields": "지원되지 않는 사실은 초안 본문에 출처와 함께 기록",
        },
        "categories": {name: describe(name) for name in names},
        "planned": list(PLANNED),
    }
