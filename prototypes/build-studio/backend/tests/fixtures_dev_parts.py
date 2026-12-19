"""Development parts for compatibility and submission regression tests."""

DEV_PARTS = [
    {
        "id": "asrock-b850i",
        "category": "mobo",
        "brand": "ASRock",
        "name": "B850I Lightning WiFi (간이)",
        "subtitle": "Mini-ITX · AM5 · 파라미터 간이 모델",
        "modelTier": "parametric",
        "socketId": "socket_mobo_itx",
        "specs": {
            "widthMm": 170,
            "heightMm": 170,
            "formFactor": "Mini-ITX"
        },
        "accentColor": "#a855f7",
        "mountInterface": "mobo.atx_family.v1"
    },
    {
        "id": "msi-b650i-edge",
        "category": "mobo",
        "brand": "MSI",
        "name": "MPG B650I Edge WiFi (간이)",
        "subtitle": "Mini-ITX · AM5 · 파라미터 간이 모델",
        "modelTier": "parametric",
        "socketId": "socket_mobo_itx",
        "specs": {
            "widthMm": 170,
            "heightMm": 170,
            "formFactor": "Mini-ITX"
        },
        "accentColor": "#ef4444",
        "mountInterface": "mobo.atx_family.v1"
    },
    {
        "id": "gigabyte-b850i-aorus",
        "category": "mobo",
        "brand": "GIGABYTE",
        "name": "B850I AORUS Pro (간이)",
        "subtitle": "Mini-ITX · AM5 · 파라미터 간이 모델",
        "modelTier": "parametric",
        "socketId": "socket_mobo_itx",
        "specs": {
            "widthMm": 170,
            "heightMm": 170,
            "formFactor": "Mini-ITX"
        },
        "accentColor": "#f97316",
        "mountInterface": "mobo.atx_family.v1"
    },
    {
        "id": "ripjaws-s5-lp",
        "category": "ram",
        "brand": "G.SKILL",
        "name": "Ripjaws S5 DDR5 (32GB×2) 로우프로파일",
        "subtitle": "높이 33mm · 로우프로파일 · 간이 모델",
        "modelTier": "parametric",
        "socketId": "socket_ram_ddr5",
        "specs": {
            "lengthMm": 133.4,
            "heightMm": 33
        },
        "accentColor": "#64748b",
        "mountInterface": "dimm.ddr5.v1"
    },
    {
        "id": "vengeance-ddr5-white",
        "category": "ram",
        "brand": "Corsair",
        "name": "Vengeance DDR5 White (32GB×2)",
        "subtitle": "높이 35mm · 화이트 · 간이 모델",
        "modelTier": "parametric",
        "socketId": "socket_ram_ddr5",
        "specs": {
            "lengthMm": 133.4,
            "heightMm": 35
        },
        "accentColor": "#e5e7eb",
        "mountInterface": "dimm.ddr5.v1"
    },
    {
        "id": "rtx-5080-fe",
        "category": "gpu",
        "brand": "NVIDIA",
        "name": "GeForce RTX 5080 Founders Edition",
        "subtitle": "304mm · 2.0슬롯 · 간이 모델",
        "modelTier": "parametric",
        "socketId": "socket_gpu_pcie",
        "specs": {
            "lengthMm": 304,
            "widthMm": 137,
            "heightMm": 40,
            "slots": 2,
            "tdpW": 360,
            "recommendedPsuW": 850
        },
        "accentColor": "#cbd5e1",
        "mountInterface": "pcie.x16.v1"
    },
    {
        "id": "inno3d-5070ti-x3",
        "category": "gpu",
        "brand": "INNO3D",
        "name": "RTX 5070 Ti X3 (간이)",
        "subtitle": "300mm · 2.0슬롯 · 간이 모델",
        "modelTier": "parametric",
        "socketId": "socket_gpu_pcie",
        "specs": {
            "lengthMm": 300,
            "widthMm": 120,
            "heightMm": 40,
            "slots": 2,
            "tdpW": 300,
            "recommendedPsuW": 750
        },
        "accentColor": "#22c55e",
        "mountInterface": "pcie.x16.v1"
    },
    {
        "id": "custom-5080-320",
        "category": "gpu",
        "brand": "Custom AIB",
        "name": "RTX 5080 Gaming OC (320mm 경고 테스트)",
        "subtitle": "320mm · 3.0슬롯 · 길이 초과 경고 테스트용",
        "modelTier": "parametric",
        "socketId": "socket_gpu_pcie",
        "specs": {
            "lengthMm": 320,
            "widthMm": 136,
            "heightMm": 60,
            "slots": 3,
            "tdpW": 360,
            "recommendedPsuW": 850
        },
        "accentColor": "#f97316",
        "mountInterface": "pcie.x16.v1"
    },
    {
        "id": "sf850",
        "category": "psu",
        "brand": "Corsair",
        "name": "SF850 Platinum (간이)",
        "subtitle": "SFX · 850W · 파라미터 간이 모델",
        "modelTier": "parametric",
        "socketId": "socket_psu_sfx",
        "specs": {
            "lengthMm": 100,
            "widthMm": 125,
            "heightMm": 63.5,
            "wattage": 850,
            "formFactor": "SFX"
        },
        "accentColor": "#fbbf24",
        "mountInterface": "psu.sfx.v1"
    },
    {
        "id": "sf750-silver",
        "category": "psu",
        "brand": "Corsair",
        "name": "SF750 Platinum Special (간이)",
        "subtitle": "SFX · 750W · 파라미터 간이 모델",
        "modelTier": "parametric",
        "socketId": "socket_psu_sfx",
        "specs": {
            "lengthMm": 100,
            "widthMm": 125,
            "heightMm": 63.5,
            "wattage": 750,
            "formFactor": "SFX"
        },
        "accentColor": "#94a3b8",
        "mountInterface": "psu.sfx.v1"
    },
    {
        "id": "phanteks-glacier-240",
        "category": "cooler",
        "brand": "Phanteks",
        "name": "Glacier One 240M25 (초저상 펌프 AIO)",
        "subtitle": "240mm 일체형 수랭 · 펌프 41mm · 라디 27mm (T1 3.25슬롯 가능)",
        "modelTier": "parametric",
        "socketId": "socket_cooler_cpu",
        "specs": {
            "widthMm": 78,
            "lengthMm": 78,
            "heightMm": 41,
            "radiatorSizeMm": 240,
            "radiatorThicknessMm": 27,
            "tdpW": 240,
            "coolerStyle": "aio"
        },
        "accentColor": "#94a3b8",
        "mountInterface": "cooler.cpu.v1"
    },
    {
        "id": "arctic-lf3-240",
        "category": "cooler",
        "brand": "ARCTIC",
        "name": "Liquid Freezer III 240 (38mm 두꺼운 라디 테스트)",
        "subtitle": "240mm 일체형 수랭 · 펌프 68.5mm · 라디 38mm (스택 초과 테스트)",
        "modelTier": "parametric",
        "socketId": "socket_cooler_cpu",
        "specs": {
            "widthMm": 91,
            "lengthMm": 91,
            "heightMm": 68.5,
            "radiatorSizeMm": 240,
            "radiatorThicknessMm": 38,
            "tdpW": 280,
            "coolerStyle": "aio"
        },
        "accentColor": "#60a5fa",
        "mountInterface": "cooler.cpu.v1"
    },
    {
        "id": "ek-nucleus-120",
        "category": "cooler",
        "brand": "EKWB",
        "name": "EK-Nucleus AIO CR120 (120mm AIO)",
        "subtitle": "120mm 일체형 수랭 · 펌프 52mm · 라디 27mm (LP-P8 상단 호환)",
        "modelTier": "parametric",
        "socketId": "socket_cooler_cpu",
        "specs": {
            "widthMm": 82,
            "lengthMm": 82,
            "heightMm": 52,
            "radiatorSizeMm": 120,
            "radiatorThicknessMm": 27,
            "tdpW": 180,
            "coolerStyle": "aio"
        },
        "accentColor": "#f97316",
        "mountInterface": "cooler.cpu.v1"
    },
    {
        "id": "nf-a12x25-black",
        "category": "fan_top",
        "brand": "Noctua",
        "name": "NF-A12x25 PWM chromax.black",
        "subtitle": "120×25mm · 상단 배기/흡기",
        "modelTier": "parametric",
        "socketId": "socket_fan_top_1",
        "specs": {
            "fanSizeMm": 120,
            "heightMm": 25
        },
        "accentColor": "#1f242c",
        "mountInterface": "fan.120.v1"
    },
    {
        "id": "nf-a9x14-black",
        "category": "fan_rear",
        "brand": "Noctua",
        "name": "NF-A9x14 HS-PWM chromax.black",
        "subtitle": "92×14mm 슬림 · 후면 하단 1개 장착",
        "modelTier": "parametric",
        "socketId": "socket_fan_rear_1",
        "specs": {
            "fanSizeMm": 92,
            "heightMm": 14
        },
        "accentColor": "#1f242c",
        "mountInterface": "fan.120.v1"
    },
    {
        "id": "dual-nf-a9x25",
        "category": "fan_rear",
        "brand": "Noctua",
        "name": "Dual NF-A9x25 PWM (92×25mm ×2)",
        "subtitle": "92×25mm 듀얼 · 상단 레일 간섭 경고 테스트",
        "modelTier": "parametric",
        "socketId": "socket_fan_rear_1",
        "specs": {
            "fanSizeMm": 92,
            "heightMm": 25
        },
        "accentColor": "#784830",
        "mountInterface": "fan.120.v1"
    }
]
