"""Structured product schemas and infobox mappings by category. Keep existing Wiki parameter
names from the October 2026 TemplateData. Return facts without fields as unmapped_facts; do
not discard them. Add new categories to CATEGORIES.

This is the one definition of every product field. Per category:
- "infobox": the template's parameters in TemplateData order
  (tests/fixtures/sffwiki_param_order.json, refreshed by scripts/check-infobox-order.py).
- "infobox_paths": record paths a composite parameter reads beyond the fields naming it.
- each field's "param" is its infobox row; a field with none but a "label" is filter-only.
product_projection.json is derived from this module (scripts/check-product-projection.py).
"""

from __future__ import annotations

from copy import deepcopy

from app.core.versions import PRODUCT_SCHEMA_VERSION


def quantity(unit: str, param: str | None = None, *, major: bool = True) -> dict:
    return {"kind": "quantity", "unit": unit, "param": param, "major": major}


def integer(unit: str = "", param: str | None = None, *, major: bool = True) -> dict:
    return {"kind": "integer", "unit": unit, "param": param, "major": major}


def text(param: str | None = None, *, major: bool = False) -> dict:
    return {"kind": "text", "param": param, "major": major}


def enumeration(
    choices: tuple, param: str | None = None, *, labels: dict | None = None, major: bool = True
) -> dict:
    return {
        "kind": "enum",
        "choices": choices,
        "labels": labels or {},
        "param": param,
        "major": major,
    }


def list_of(item: dict, param: str | None = None, *, major: bool = True) -> dict:
    return {"kind": "list", "item": item, "param": param, "major": major}


def number_set(unit: str, param: str | None, *, integer: bool = False) -> dict:
    return {"kind": "number_set", "unit": unit, "param": param, "major": True, "integer": integer}


def filter_only(label: str, spec: dict) -> dict:
    """A fact with no infobox row. The product filter lists it under this label."""
    return {**spec, "label": label}


# A board's form factor, for motherboards and MoDT boards alike.
BOARD_FORM_FACTOR = enumeration(
    ("mini_itx", "mini_dtx", "micro_atx", "atx", "thin_mini_itx"),
    "사이즈",
    labels={
        "mini_itx": "Mini-ITX",
        "mini_dtx": "Mini-DTX",
        "micro_atx": "Micro-ATX",
        "atx": "ATX",
        "thin_mini_itx": "Thin Mini-ITX",
    },
)

# A MoDT board's form factor: the board sizes, plus the compact 4X4 boards (10.4 × 10.2 cm)
# that only ever carry a soldered laptop processor. Intel NUC boards (UCFF, 4 × 4 in) are a
# different size and are not 4X4.
MODT_FORM_FACTOR = enumeration(
    (*BOARD_FORM_FACTOR["choices"], "4x4"),
    "사이즈",
    labels={**BOARD_FORM_FACTOR["labels"], "4x4": "4X4"},
)

# How a power supply form is shown wherever it appears: a PSU's own 폼팩터 and the forms a
# case takes. Stored values stay the keys.
PSU_FORM_LABELS = {
    "sfx": "SFX",
    "sfx_l": "SFX-L",
    "atx": "ATX",
    "flex": "Flex ATX",
    "tfx": "TFX",
    "external": "외장 전원 어댑터",
}


def psu_forms(choices: tuple, param: str | None = None) -> dict:
    return enumeration(choices, param, labels={c: PSU_FORM_LABELS[c] for c in choices})


DATE = {"kind": "date", "param": "출시일", "major": True}
PRICE = {"kind": "price", "param": "출시가격", "major": True}
# Device templates were added before the filter published a price basis.
LAUNCH_PRICE = {**PRICE, "price_kind": "launch"}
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
SOURCE_KINDS = (
    "user_provided",
    "wiki",
    "official",
    "measured",
    "user_report",
    "retailer",
    "distributor",
    "price_comparison",
    "review",
    "database",
    "community",
)

CATEGORIES: dict[str, dict] = {
    "case": {
        "template": "Case",
        "infobox": (
            "이름",
            "버전",
            "사진",
            "제조사",
            "사이즈",
            "부피",
            "재질",
            "출시일",
            "CPU 높이",
            "수냉",
            "GPU 크기",
            "PCIe 슬롯",
            "메인보드 호환",
            "파워서플라이 호환",
            "정규화 사양",
            "문서 상태",
        ),
        "fields": {
            "dimensions": {
                "kind": "dimensions",
                "axes": ("W", "D", "H"),
                "unit": "mm",
                "param": "사이즈",
                "major": True,
            },
            "volume": quantity("L", "부피"),
            "volume_method": enumeration(
                ("external_box", "internal", "manufacturer_stated"), None, major=False
            ),
            "material": list_of(text(), "재질", major=False),
            "release_date": DATE,
            "radiator_support": text("수냉"),
            "pcie_slots": integer("슬롯", "PCIe 슬롯"),
            "motherboard_support": list_of(
                enumeration(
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
            "psu_support": list_of(
                psu_forms(("sfx", "sfx_l", "atx", "flex", "external")), "파워서플라이 호환"
            ),
        },
        # Match placement-dependent clearances only within the same configuration.
        "configurations": {
            "cpu_cooler_max_height": quantity("mm", "CPU 높이"),
            "gpu_max_length": quantity("mm", "GPU 크기"),
            "gpu_max_thickness": {
                **quantity("mm", "GPU 크기"),
                "projection_param": "GPU 최대 두께",
            },
            "gpu_max_height": {**quantity("mm"), "projection_param": "GPU 최대 높이"},
            "psu_max_length": {**quantity("mm"), "projection_param": "PSU 최대 길이"},
            "dimensions": {
                "kind": "dimensions",
                "axes": ("W", "D", "H"),
                "unit": "mm",
                "param": None,
                "label": "크기",
                "major": True,
            },
            "volume": filter_only("부피", quantity("L")),
            "radiator_mounts": list_of(
                {"kind": "mount", "unit": "mm", "param": None, "major": True}
            ),
            "fan_mounts": list_of({"kind": "mount", "unit": "mm", "param": None, "major": True}),
        },
    },
    "motherboard": {
        "template": "Motherboard",
        "infobox": (
            "이름",
            "버전",
            "사진",
            "소켓",
            "칩셋",
            "DDR 버전",
            "메모리 슬롯",
            "최대 메모리 용량",
            "사이즈",
            "크기",
            "전원부",
            "M.2",
            "무선",
            "출시일",
            "가격",
            "정규화 사양",
            "문서 상태",
        ),
        "fields": {
            "socket": text("소켓", major=True),
            "chipset": text("칩셋", major=True),
            "memory_type": enumeration(("DDR4", "DDR5", "LPDDR5", "LPDDR5X"), "DDR 버전"),
            "memory_slots": integer("슬롯", "메모리 슬롯"),
            "memory_max_capacity": quantity("GB", "최대 메모리 용량"),
            "form_factor": BOARD_FORM_FACTOR,
            "dimensions": {
                "kind": "dimensions",
                "axes": ("W", "D"),
                "unit": "mm",
                "param": "크기",
                "major": True,
            },
            "vrm": text("전원부", major=True),
            "m2_slots": list_of(text(), "M.2"),
            # The Wi-Fi/Bluetooth module as the maker names it, e.g.
            # `Wi-Fi 7 (Realtek RTL8922AE), Bluetooth 5.4`; 해당 없음 for a board without one.
            # Boards whose hardware revisions differ only here need it as a row.
            "wireless": text("무선", major=True),
            "release_date": DATE,
            "price": {**PRICE, "param": "가격", "price_kind": "unspecified"},
        },
    },
    "modt": {
        # Mobile on Desktop: a desktop-style board with a soldered laptop processor.
        "template": "MoDT",
        "infobox": (
            "이름",
            "버전",
            "사진",
            "제조사",
            "프로세서",
            "코어/스레드",
            "최대클럭",
            "TDP",
            "내장그래픽",
            "DDR 버전",
            "메모리 슬롯",
            "최대 메모리 용량",
            "사이즈",
            "크기",
            "M.2",
            "PCIe 슬롯",
            "무선",
            "쿨러",
            "출시일",
            "가격",
            "정규화 사양",
            "문서 상태",
        ),
        "infobox_paths": {
            "코어/스레드": (
                "fields.cores",
                "fields.threads",
            ),
        },
        "fields": {
            "processor": text("프로세서", major=True),
            "cores": filter_only("코어 수", integer("코어")),
            "threads": filter_only("스레드 수", integer("스레드")),
            "boost_clock": quantity("GHz", "최대클럭"),
            "tdp": quantity("W", "TDP"),
            "integrated_graphics": text("내장그래픽", major=True),
            "memory_type": enumeration(("DDR4", "DDR5", "LPDDR5", "LPDDR5X"), "DDR 버전"),
            "memory_slots": integer("슬롯", "메모리 슬롯"),
            "memory_max_capacity": quantity("GB", "최대 메모리 용량"),
            "form_factor": MODT_FORM_FACTOR,
            "dimensions": {
                "kind": "dimensions",
                "axes": ("W", "D"),
                "unit": "mm",
                "param": "크기",
                "major": True,
            },
            "m2_slots": list_of(text(), "M.2"),
            "pcie_slots": list_of(text(), "PCIe 슬롯"),
            "wireless": text("무선", major=True),
            # A cooler sold with the board, as the maker names it; 해당 없음 without one.
            "cooler": text("쿨러"),
            "release_date": DATE,
            "price": {**PRICE, "param": "가격", "price_kind": "unspecified"},
        },
    },
    "cpu_cooler": {
        "template": "CPU쿨러",
        "infobox": (
            "이름",
            "버전",
            "사진",
            "제조사",
            "냉각 방식",
            "CPU소켓",
            "높이",
            "라디에이터크기",
            "팬 크기/개수",
            "최대 팬속",
            "TDP",
            "보증기간",
            "출시일",
            "출시가격",
            "정규화 사양",
            "문서 상태",
        ),
        "fields": {
            "cooling_type": enumeration(
                ("air", "aio", "custom_loop"),
                "냉각 방식",
                labels={"air": "공랭", "aio": "일체형 수랭", "custom_loop": "커스텀 수랭"},
            ),
            "sockets": list_of(text(), "CPU소켓"),
            "total_height": quantity("mm", "높이"),
            "heatsink_height": filter_only("방열판 높이", quantity("mm", None)),
            "fan_thickness": filter_only("팬 두께", quantity("mm", None)),
            "fan_size": filter_only("팬 크기", quantity("mm")),
            "fan_count": filter_only("팬 수", integer()),
            "heatpipe_count": filter_only("히트파이프 수", integer()),
            "heatpipe_diameter": filter_only("히트파이프 지름", quantity("mm")),
            "radiator_size": quantity("mm", "라디에이터크기"),
            "fans": text("팬 크기/개수", major=True),
            "max_fan_speed": quantity("RPM", "최대 팬속"),
            "rated_tdp": quantity("W", "TDP"),
            "warranty": WARRANTY,
            "release_date": DATE,
            "price": LAUNCH_PRICE,
        },
    },
    "fan": {
        "template": "Fan",
        "infobox": (
            "이름",
            "버전",
            "사진",
            "제조사",
            "팬 크기",
            "베어링",
            "팬속도",
            "최대풍량",
            "최대풍압",
            "최대 소음도",
            "커넥터 핀",
            "LED 지원",
            "팬 연결 방식",
            "보증기간",
            "출시일",
            "출시가격",
            "정규화 사양",
            "문서 상태",
        ),
        "fields": {
            "size": quantity("mm", "팬 크기"),
            "thickness": filter_only("두께", quantity("mm", None)),
            "bearing": text("베어링", major=True),
            "speed_modes": list_of(quantity("RPM"), "팬속도"),
            "max_airflow": list_of(quantity("CFM"), "최대풍량"),
            "max_pressure": list_of(quantity("mmH2O"), "최대풍압"),
            "max_noise": list_of(quantity("dBA"), "최대 소음도"),
            "connector": enumeration(
                ("3pin", "4pin_pwm"), "커넥터 핀", labels={"3pin": "3핀", "4pin_pwm": "4핀 PWM"}
            ),
            "rgb": {"kind": "bool", "param": "LED 지원", "major": True},
            "daisy_chain": text("팬 연결 방식"),
            "warranty": WARRANTY,
            "release_date": DATE,
            "price": LAUNCH_PRICE,
        },
    },
    "psu": {
        "template": "PSU",
        "infobox": (
            "이름",
            "버전",
            "사진",
            "제조사",
            "정격 출력",
            "폼팩터",
            "크기",
            "80PLUS",
            "케이블 방식",
            "커넥터",
            "냉각팬/베어링",
            "보증기간",
            "출시일",
            "출시가격",
            "정규화 사양",
            "문서 상태",
        ),
        "fields": {
            "rated_output": quantity("W", "정격 출력"),
            "form_factor": psu_forms(("sfx", "sfx_l", "atx", "flex", "tfx"), "폼팩터"),
            "dimensions": {
                "kind": "dimensions",
                "axes": ("W", "D", "H"),
                "unit": "mm",
                "param": "크기",
                "major": True,
            },
            "efficiency": enumeration(
                ("standard", "bronze", "silver", "gold", "platinum", "titanium"),
                "80PLUS",
                # Shown as the certification names are written, never as the stored keys.
                labels={
                    "standard": "Standard",
                    "bronze": "Bronze",
                    "silver": "Silver",
                    "gold": "Gold",
                    "platinum": "Platinum",
                    "titanium": "Titanium",
                },
            ),
            "modularity": enumeration(
                ("non_modular", "semi_modular", "full_modular"),
                "케이블 방식",
                labels={
                    "non_modular": "일체형",
                    "semi_modular": "세미 모듈러",
                    "full_modular": "풀 모듈러",
                },
            ),
            "connectors": list_of(text(), "커넥터"),
            "fan": text("냉각팬/베어링", major=True),
            "warranty": WARRANTY,
            "release_date": DATE,
            "price": LAUNCH_PRICE,
        },
    },
    "gpu": {
        "template": "GPU",
        "infobox": (
            "이름",
            "버전",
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
            "정규화 사양",
            "문서 상태",
        ),
        "infobox_paths": {
            "크기": (
                "fields.length",
                "fields.height",
                "fields.thickness",
                "fields.slot_width",
            ),
            "메모리": (
                "fields.memory_size",
                "fields.memory_type",
            ),
            "TDP": ("fields.chip_tdp",),
        },
        "fields": {
            "chipset_vendor": enumeration(("NVIDIA", "AMD", "Intel"), "칩셋제조사"),
            "chipset": text("칩셋명", major=True),
            "boost_clock": quantity("MHz", "클럭"),
            "cores": integer("개", "코어 수"),
            "memory_type": text(None, major=True),
            "memory_size": filter_only("메모리 용량", quantity("GB", None)),
            "memory_bus": integer("bit", "메모리 버스"),
            "interface": text("인터페이스", major=True),
            "length": {**quantity("mm", None), "projection_param": "크기.length"},
            "height": {**quantity("mm", None), "projection_param": "크기.height"},
            "thickness": {**quantity("mm", None), "projection_param": "크기.thickness"},
            "slot_width": filter_only("슬롯 두께", quantity("슬롯", None)),
            "board_power": quantity("W", "TDP"),
            "chip_tdp": filter_only("칩 TDP", quantity("W", None)),
            "recommended_psu": quantity("W", "권장 파워"),
            "release_date": DATE,
            "price": LAUNCH_PRICE,
        },
    },
    "cpu": {
        "template": "CPU",
        "infobox": (
            "이름",
            "버전",
            "사진",
            "제조사",
            "소켓 규격",
            "코어/스레드",
            "기본클럭",
            "최대클럭",
            "L3캐시",
            "TDP",
            "공정",
            "내장그래픽",
            "메모리 호환",
            "출시일",
            "출시가격",
            "정규화 사양",
            "문서 상태",
        ),
        "infobox_paths": {
            "코어/스레드": (
                "fields.cores",
                "fields.threads",
            ),
        },
        "fields": {
            "socket": text("소켓 규격", major=True),
            "cores": filter_only("코어 수", integer("코어")),
            "threads": filter_only("스레드 수", integer("스레드")),
            "base_clock": quantity("GHz", "기본클럭"),
            "boost_clock": quantity("GHz", "최대클럭"),
            "l3_cache": quantity("MB", "L3캐시"),
            "rated_tdp": quantity("W", "TDP"),
            "process": text("공정", major=True),
            "integrated_graphics": text("내장그래픽", major=True),
            "memory_support": list_of(text(), "메모리 호환"),
            "release_date": DATE,
            "price": LAUNCH_PRICE,
        },
    },
    "ram": {
        "template": "DRAM",
        "infobox": (
            "이름",
            "버전",
            "사진",
            "제조사",
            "메모리 규격",
            "폼팩터",
            "용량",
            "동작 클럭",
            "램 타이밍",
            "동작 전압",
            "오버클럭 지원",
            "방열판",
            "출시일",
            "출시가격",
            "SKU 사양",
            "정규화 사양",
            "문서 상태",
        ),
        "infobox_paths": {
            "용량": ("skus[].capacity_gb",),
            "동작 클럭": ("skus[].speed_mts",),
            "램 타이밍": ("skus[].timings",),
            "동작 전압": ("skus[].voltage_v",),
        },
        "fields": {
            "memory_type": enumeration(
                ("DDR3", "DDR4", "DDR5", "LPDDR4X", "LPDDR5", "LPDDR5X"), "메모리 규격"
            ),
            "form_factor": text("폼팩터", major=True),
            "capacity": quantity("GB", "용량"),
            "module_count": filter_only("모듈 수", integer("개")),
            "capacity_per_module": filter_only("모듈당 용량", quantity("GB")),
            "speed": quantity("MT/s", "동작 클럭"),
            "capacity_gb": number_set("GB", "용량"),
            "speed_mts": number_set("MT/s", "동작 클럭", integer=True),
            "timings": text("램 타이밍", major=True),
            "voltage": quantity("V", "동작 전압"),
            "overclock_profiles": list_of(text(), "오버클럭 지원"),
            "heatsink": {"kind": "bool", "param": "방열판", "major": True},
            "release_date": DATE,
            "price": LAUNCH_PRICE,
        },
    },
    "ssd": {
        "template": "SSD",
        "infobox": (
            "이름",
            "버전",
            "사진",
            "제조사",
            "용량",
            "폼팩터",
            "인터페이스",
            "프로토콜",
            "컨트롤러",
            "DRAM 여부",
            "읽기/쓰기 속도",
            "방열판 여부",
            "내구성",
            "보증기간",
            "출시일",
            "출시가격",
            "SKU 사양",
            "정규화 사양",
            "문서 상태",
        ),
        "infobox_paths": {
            "용량": ("skus[].capacity_gb",),
            "읽기/쓰기 속도": (
                "fields.read_speed",
                "fields.write_speed",
                "fields.read_speeds",
                "fields.write_speeds",
                "skus[].read_mbs",
                "skus[].write_mbs",
            ),
            "내구성": ("skus[].endurance_tbw",),
            "방열판 여부": ("skus[].heatsink",),
            "출시가격": ("skus[].price_amount",),
        },
        "fields": {
            "capacity": quantity("GB", "용량"),
            # A family sold in several capacities lists them, one SKU each, as on RAM.
            "capacity_gb": number_set("GB", "용량"),
            "form_factor": text("폼팩터", major=True),
            "interface": text("인터페이스", major=True),
            "protocol": text("프로토콜", major=True),
            "controller": text("컨트롤러", major=True),
            "dram": {"kind": "bool", "param": "DRAM 여부", "major": True},
            "read_speed": filter_only("읽기 속도", quantity("MB/s")),
            "write_speed": filter_only("쓰기 속도", quantity("MB/s")),
            # A family's speeds share the filter's one speed field with a single value.
            "read_speeds": {
                **filter_only("읽기 속도", number_set("MB/s", None)),
                "projection_param": "@read_speed",
            },
            "write_speeds": {
                **filter_only("쓰기 속도", number_set("MB/s", None)),
                "projection_param": "@write_speed",
            },
            "heatsink": {"kind": "bool", "param": "방열판 여부", "major": True},
            "endurance": quantity("TBW", "내구성"),
            "endurance_tbw": number_set("TBW", "내구성"),
            "nand": text(None, major=True),
            "warranty": WARRANTY,
            "release_date": DATE,
            "price": LAUNCH_PRICE,
        },
    },
    "hdd": {
        "template": "HDD",
        "infobox": (
            "이름",
            "버전",
            "사진",
            "용량",
            "폼팩터",
            "인터페이스",
            "회전 속도",
            "캐시",
            "기록 방식",
            "전송 속도",
            "연간 작업 부하",
            "보증기간",
            "출시일",
            "출시가격",
            "제조사",
            "정규화 사양",
            "문서 상태",
        ),
        "fields": {
            # Drives are sold in TB: 1 TB = 1000 GB, exactly, as their makers define it.
            "capacity": {**quantity("GB", "용량"), "larger_unit": ("TB", 1000)},
            "form_factor": text("폼팩터", major=True),
            "interface": text("인터페이스", major=True),
            "rotation_speed": integer("RPM", "회전 속도"),
            "cache": quantity("MB", "캐시"),
            "recording_method": enumeration(("CMR", "SMR", "HAMR", "MAMR"), "기록 방식"),
            "read_speed": quantity("MB/s", "전송 속도"),
            "workload": quantity("TB/year", "연간 작업 부하"),
            "warranty": WARRANTY,
            "release_date": DATE,
            "price": LAUNCH_PRICE,
        },
    },
    "accessory": {
        "template": "잡템",
        "infobox": (
            "이름",
            "버전",
            "제조사",
            "종류",
            "설명1",
            "설명2",
            "정규화 사양",
            "문서 상태",
        ),
        "fields": {
            "accessory_type": text("종류", major=True),
            "interface": text("설명1", major=True),
            "compatibility": list_of(text(), "설명2"),
            "length": filter_only("길이", quantity("mm")),
            "dimensions": {
                "kind": "dimensions",
                "axes": ("W", "D", "H"),
                "unit": "mm",
                "label": "크기",
                "major": True,
            },
            "connector_orientation": text(None, major=True),
            "contents": list_of(text()),
            "material": list_of(text()),
            "release_date": {**DATE, "param": None},
            "price": {**PRICE, "param": None, "price_kind": "unspecified"},
        },
    },
    "laptop": {
        "template": "Laptop",
        "infobox": (
            "이름",
            "버전",
            "사진",
            "제조사",
            "프로세서",
            "메모리 용량",
            "그래픽",
            "저장장치",
            "디스플레이",
            "밝기",
            "배터리 용량",
            "충전 전력",
            "크기",
            "무게",
            "출시일",
            "출시가격",
            "정규화 사양",
            "문서 상태",
        ),
        "fields": {
            "processor": text("프로세서", major=True),
            "memory": quantity("GB", "메모리 용량"),
            "graphics": text("그래픽", major=True),
            "storage": text("저장장치", major=True),
            "display": text("디스플레이", major=True),
            "brightness": quantity("cd/m²", "밝기"),
            "battery_wh": quantity("Wh", "배터리 용량"),
            "charge_power": quantity("W", "충전 전력"),
            "dimensions": {
                "kind": "dimensions",
                "axes": ("W", "D", "H"),
                "unit": "mm",
                "param": "크기",
                "major": True,
            },
            "weight": quantity("kg", "무게"),
            "release_date": DATE,
            "price": PRICE,
        },
    },
    "minipc": {
        "template": "MiniPC",
        "infobox": (
            "이름",
            "버전",
            "사진",
            "제조사",
            "프로세서",
            "메모리 용량",
            "그래픽",
            "저장장치",
            "TDP",
            "크기",
            "무게",
            "출시일",
            "출시가격",
            "정규화 사양",
            "문서 상태",
        ),
        "fields": {
            "processor": text("프로세서", major=True),
            "memory": quantity("GB", "메모리 용량"),
            "graphics": text("그래픽", major=True),
            "storage": text("저장장치", major=True),
            "tdp": quantity("W", "TDP"),
            "dimensions": {
                "kind": "dimensions",
                "axes": ("W", "D", "H"),
                "unit": "mm",
                "param": "크기",
                "major": True,
            },
            "weight": quantity("kg", "무게"),
            "release_date": DATE,
            "price": PRICE,
        },
    },
    "monitor": {
        "template": "Monitor",
        "infobox": (
            "이름",
            "버전",
            "사진",
            "제조사",
            "화면 크기",
            "화면 비율",
            "패널 종류",
            "해상도",
            "최대 주사율",
            "응답 속도",
            "밝기",
            "명암비",
            "색상 영역",
            "입력 단자",
            "스탠드 기능",
            "VESA 규격",
            "소비 전력",
            "출시일",
            "출시가격",
            "정규화 사양",
            "문서 상태",
        ),
        "fields": {
            "screen_size": quantity("in", "화면 크기"),
            "aspect_ratio": text("화면 비율", major=True),
            "panel": text("패널 종류", major=True),
            "resolution": text("해상도", major=True),
            "refresh_rate": quantity("Hz", "최대 주사율"),
            "response_time": quantity("ms", "응답 속도"),
            "brightness": quantity("cd/m²", "밝기"),
            "contrast": text("명암비", major=True),
            "color_gamut": text("색상 영역", major=True),
            "inputs": text("입력 단자", major=True),
            "stand": text("스탠드 기능"),
            "vesa": text("VESA 규격"),
            "power": quantity("W", "소비 전력"),
            "release_date": DATE,
            "price": PRICE,
        },
    },
    "tablet_pc": {
        "template": "TabletPC",
        "infobox": (
            "이름",
            "버전",
            "사진",
            "제조사",
            "프로세서",
            "메모리 용량",
            "저장장치",
            "그래픽",
            "운영체제",
            "디스플레이",
            "해상도",
            "화면 비율",
            "밝기",
            "주사율",
            "터치·펜",
            "연결",
            "배터리 용량",
            "충전 전력",
            "크기",
            "무게",
            "출시일",
            "출시가격",
            "정규화 사양",
            "문서 상태",
        ),
        "fields": {
            "processor": text("프로세서", major=True),
            "memory": quantity("GB", "메모리 용량"),
            "storage": text("저장장치", major=True),
            "graphics": text("그래픽", major=True),
            "os": text("운영체제", major=True),
            "display": text("디스플레이", major=True),
            "resolution": text("해상도", major=True),
            "aspect_ratio": text("화면 비율"),
            "brightness": quantity("cd/m²", "밝기"),
            "refresh_rate": quantity("Hz", "주사율"),
            "pen": text("터치·펜"),
            "connectivity": text("연결"),
            "battery": text("배터리 용량", major=True),
            "charge_power": quantity("W", "충전 전력"),
            "dimensions": {
                "kind": "dimensions",
                "axes": ("W", "D", "H"),
                "unit": "mm",
                "param": "크기",
                "major": True,
            },
            "weight": quantity("g", "무게"),
            "release_date": DATE,
            "price": PRICE,
        },
    },
}
PLANNED = ()


def _projected_spec(key: str, spec: dict) -> dict:
    out = {"kind": spec["kind"]}
    if "axes" in spec:
        out["axes"] = list(spec["axes"])
    if "unit" in spec:
        out["unit"] = spec["unit"]
    if spec["kind"] == "enum":
        out["labels"] = dict(spec["labels"])
    param = spec.get("projection_param", spec.get("param"))
    if param is None and "label" in spec:
        param = "@" + key
    out["param"] = param
    for name in ("label", "price_kind"):
        if name in spec:
            out[name] = spec[name]
    return out


def contract_categories() -> dict:
    """The categories section of product_projection.json, derived from schema.CATEGORIES.

    The published key is the field's "projection_param", else its infobox "param", else
    "@<field>" when it has a filter "label"; a field with none of these publishes null.
    """
    return {
        category: {
            "template": schema["template"],
            **{
                section: {
                    key: _projected_spec(key, spec) for key, spec in schema.get(section, {}).items()
                }
                for section in ("fields", "configurations")
            },
        }
        for category, schema in CATEGORIES.items()
    }


def schema_document(category: str | None = None) -> dict:
    from app.products.contract import (
        example_record,
        ram_family_example,
        record_schema,
        ssd_family_example,
    )
    from app.products.infobox import research_targets

    def describe(name: str) -> dict:
        spec = CATEGORIES[name]
        return {
            "template": spec["template"],
            "fields": deepcopy(spec["fields"]),
            "configurations": deepcopy(spec.get("configurations", {})),
            "infobox_research": {
                "goal": "maximize_sourced_coverage",
                "targets": research_targets(name),
                "instructions": (
                    "1) 모든 적용 가능한 칸을 조사한다. record_paths가 가리키는 fields, configurations 항목이 major=true인 칸이 우선 조사 대상이다. 빈 칸은 우선 칸이라도 충돌이 아니며 제출을 막지 않는다. "
                    "2) 해당 모델의 공식 사양 페이지를 먼저 읽고, 거기 적힌 칸은 모두 채운다. 공식 페이지는 첫 출처일 뿐 유일한 출처가 아니다. 공식 사양에 없는 칸은 제조사 매뉴얼/데이터시트, 쇼핑몰/유통사, 가격비교, 전문 리뷰, 제품 데이터베이스/커뮤니티에서 모델명+항목명으로 검색하고, 시리즈, 범위, 다른 변형 기준으로만 적힌 값은 교차 확인한다. 공식 자료나 일률적인 복수 출처는 필수가 아니며 모델 일치와 주장별 근거를 확인한다. "
                    "3) 출시일과 출시가는 비워 두기 전에 제조사 보도자료/뉴스룸과 출시 기사를 검색한다. 제조사 보도자료는 official, 제3자 기사는 review, database, community 출처다. 현재 가격을 출시가로 쓰지 않는다. "
                    "4) 제품에 해당할 수 없는 칸(공랭 쿨러의 라디에이터, 패시브 쿨러의 팬)은 비우지 않고 해당 없음으로 적는다. 출처가 밝히지 않은 값은 비워 둔다. 문서마다 조사 기록을 두고, 조사했지만 찾지 못한 칸(실제로 연 출처 포함)과 조사하지 않은 칸을 나눠 사용자에게 보고한다. 여러 문서를 처리하면 문서마다 같은 구분을 보고한다. 위키에는 둘 다 빈 칸으로 남으므로 조사하지 않은 칸을 '정보 없음'이라고 하지 않고, 열지 않은 출처를 적지 않으며, 우선 칸은 조사한 뒤에만 미확인으로 보고한다. "
                    "5) 제출 전 validate_document가 돌려주는 coverage의 칸(core 먼저, 그다음 recommended)을 한 번 더 조사하고, 해당하지 않는 칸은 해당 없음으로 적는다. coverage는 제출을 막지 않는다. 사용자 자료가 아닌 출처마다 실제로 읽은 표, 절, 문단을 locator에 적는다(빈 locator나 '본문 근거'는 검증에서 거부된다). 게시 후 audit_wiki_pages로 그 문서를 검사할 수 있지만, 감사는 빈 칸, 사진, 출처, 정규화 사양 같은 품질 문제를 알려 줄 뿐 무엇을 조사했는지는 모르므로, 빈 칸의 구분은 감사가 아니라 자신의 조사 기록으로 정한다. "
                    "record_paths는 같은 칸의 입력 경로이며 전부 필수라는 뜻이 아니다. 리비전별 값은 revisions[].fields/configurations에(리비전마다 인포박스 하나), "
                    "메모리 조합은 출처가 있는 skus에 구분한다. 여러 용량으로 팔리는 SSD는 용량(및 방열판 유무)마다 SKU 하나를 skus에 두고 capacity_gb, read_mbs, write_mbs, endurance_tbw, heatsink, price_amount 등을 적는다(family_example 참고). 용량, 속도, 내구성 칸은 SKU로 생성되므로 용량별 표를 본문에만 두지 않는다. 누락만으로 제출을 중단하지 않는다. "
                    "대표사진 한 장을 기본으로 조사하고 검증된 파일을 포함한다. 사진 미확보는 게시 차단 사유가 아니며 보완 작업을 남긴다. SKU 사양은 자동 생성 데이터이다."
                ),
            },
            "json_schema": record_schema(name),
            "example": example_record(name),
            **(
                {"family_example": ram_family_example()}
                if name == "ram"
                else {"family_example": ssd_family_example()}
                if name == "ssd"
                else {}
            ),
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
            "revisions": "출처가 하드웨어 리비전을 명시한 모델은 하나의 Record/문서에서 관리하고 리비전마다 `버전`을 붙인 인포박스를 하나씩 둔다. 루트 fields/configurations는 모든 리비전에 같은 사양만, revisions[]에는 name(`버전`), hardware_revision(필수), 그 리비전에만 있는 fields/configurations를 기록한다. 같은 사양을 공통과 리비전에 함께 쓰지 않는다. 리비전은 하드웨어 리비전이다: 색상, 옵션은 skus에, 따로 판매되는 모델은 별도 문서에 둔다. 리비전 ID는 <product_id>@<리비전>으로 파생되며 저장하지 않는다. 인포박스를 하나라도 고친 편집은 모든 칸을 다시 읽으므로 칸마다 근거(infobox:<칸>@<버전>)를 다시 붙인다",
            "source_conflicts": "같은 버전, 조건의 사양 충돌은 field, source_ids, details, severity(core|optional), alternatives로 보존. 핵심 사양 충돌은 게시 차단, 선택 사양 충돌은 해당 확정값을 제외하고 게시",
            "source_applies_to": "model은 Record의 전체 모델명으로 유지하고, hardware_revision/variant는 해당 리비전, SKU의 적용 범위로 기록. 한 리비전의 출처는 그 리비전의 사양에만 연결할 수 있다. SKU의 variant 또는 color/option과 해당 출처의 범위를 맞춘다.",
            "ram_skus": "메모리 제품군의 서로 다른 조합은 skus에 sku, capacity_gb(숫자), speed_mts(정수 배열), timings(문자열), voltage_v(숫자), source_ids로 함께 기록. 독립 배열의 순서로 조합을 추측하지 않는다. fields.speed_mts/capacity_gb는 {items:[숫자,...],source_ids:[...]}로 저장하고 infobox는 /로 구분해 표시한다.",
            "fields": "각 필드 값은 객체. 수치/문자열/enum은 value, 목록은 items 키 사용",
            "sources": "sources의 source_id를 주요 필드 객체의 source_ids 배열에서 참조",
            "unsupported_fields": "지원되지 않는 사실은 초안 본문에 출처와 함께 기록",
        },
        "categories": {name: describe(name) for name in names},
        "planned": list(PLANNED),
    }
