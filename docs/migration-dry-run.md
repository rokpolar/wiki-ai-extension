# 기존 문서·틀 마이그레이션 dry-run

읽기 전용으로 만든 보고서이다. 위키 문서와 틀은 고치지 않았다.
현재 정책에서는 문체·구성 탐지는 신규/기존 문서 모두 참고 경고이다. 아래 읽은 revision은 보존하며, 표시된 문체 항목의 심각도는 현재 기준에 맞췄다. 실제 출처·분류·파일 삭제와 파일 값 오류는 계속 검사한다.

## FormD T1 V2.1

- 읽은 revision: 270 (2026-10-03T06:10:07Z)
- 틀: Case / 범주: case
- 칸 분류: {"composite": 9, "text": 1, "parsed": 1}
- 사진 칸: 비어 있거나 없음

| 칸 | 분류 | 값 또는 제안 |
|---|---|---|
| 이름 | composite | FormD T1 V2.1 (Sandwich) |
| 제조사 | text | FormD |
| 사이즈 | composite | 135 × 220 × 335 mm (너비 × 높이 × 깊이) |
| 부피 | parsed | {"kind": "quantity", "value": 9.95, "unit": "L"} |
| 재질 | composite | CNC 가공 알루미늄 / 패널 옵션에 따라 알루미늄 또는 강철 |
| CPU 높이 | composite | GPU 슬롯 배치에 따라 변경 (3.25슬롯 구성: 48 mm) |
| 수냉 | composite | 120 / 240 mm AIO, 라디에이터+팬 최대 46 mm |
| GPU 크기 | composite | 최대 140 × 325 × 65 mm (높이 × 길이 × 두께; 배치에 따라 변경) |
| PCIe 슬롯 | composite | 최대 3.25슬롯 GPU 배치 |
| 메인보드 호환 | composite | Mini-ITX / Deep-ITX |
| 파워서플라이 호환 | composite | SFX / SFX-L (AIO 구성에서는 SFX-L 비권장) |

새 문서 기준 정책 검증 (이 문서를 지금 새로 만든다면):

- 경고 `platform_section`: 출처 플랫폼만 다루는 문단: 'SFF 갤러리에서의 언급'
- 경고 `unsupported_related`: 관계 유형과 근거가 없는 관련 문서 링크
- 경고 `external_image_link`: 외부 이미지 링크가 본문에 있음

## MSI MPG B650I EDGE WIFI

- 읽은 revision: 267 (2026-10-03T06:08:55Z)
- 틀: Motherboard / 범주: motherboard
- 칸 분류: {"text": 3, "composite": 4}
- 사진 칸: 비어 있거나 없음

| 칸 | 분류 | 값 또는 제안 |
|---|---|---|
| 이름 | text | MSI MPG B650I EDGE WIFI |
| 소켓 | text | AMD AM5 |
| 칩셋 | text | AMD B650 |
| DDR 버전 | composite | DDR5 / DIMM 2개 / 최대 128 GB (공식 현행 사양) |
| 사이즈 | composite | Mini-ITX / 170 × 170 mm |
| 전원부 | composite | Direct 8+2+1 / 80 A Smart Power Stage |
| M.2 | composite | 2개 / PCIe 4.0 x4 / 2260·2280 |

새 문서 기준 정책 검증 (이 문서를 지금 새로 만든다면):

- 경고 `platform_section`: 출처 플랫폼만 다루는 문단: 'SFF 갤러리에서의 언급'
- 경고 `unsupported_related`: 관계 유형과 근거가 없는 관련 문서 링크
- 경고 `external_image_link`: 외부 이미지 링크가 본문에 있음

## Thermalright AXP90-X47 FULL

- 읽은 revision: 268 (2026-10-03T06:08:57Z)
- 틀: CPU쿨러 / 범주: cpu_cooler
- 칸 분류: {"text": 3, "composite": 4}
- 사진 칸: 비어 있거나 없음

| 칸 | 분류 | 값 또는 제안 |
|---|---|---|
| 이름 | text | Thermalright AXP90-X47 FULL |
| 제조사 | text | Thermalright |
| 냉각 방식 | composite | 공랭 / 저프로파일 탑플로우 |
| CPU소켓 | composite | Intel LGA115X·1200·1700·1851 / AMD AM4·AM5 (현행 공식 표기) |
| 높이 | composite | 47 mm (히트싱크 32 mm + 팬 15 mm) |
| 팬 크기/개수 | composite | TL-9015R / 92 × 92 × 15 mm / 1개 |
| 최대 팬속 | text | 2700 RPM ±10% |

새 문서 기준 정책 검증 (이 문서를 지금 새로 만든다면):

- 경고 `platform_section`: 출처 플랫폼만 다루는 문단: 'SFF 갤러리에서의 언급'
- 경고 `author_note`: 작성자 메모나 작업 과정이 본문에 있음
- 경고 `external_image_link`: 외부 이미지 링크가 본문에 있음

## Phanteks T30-120

- 읽은 revision: 269 (2026-10-03T06:08:59Z)
- 틀: Fan / 범주: fan
- 칸 분류: {"text": 6, "parsed": 1, "composite": 5}
- 사진 칸: 비어 있거나 없음

| 칸 | 분류 | 값 또는 제안 |
|---|---|---|
| 이름 | text | Phanteks T30-120 |
| 제조사 | text | Phanteks |
| 팬 크기 | parsed | {"kind": "dimensions", "values": [120.0, 120.0, 30.0], "unit": "mm", "axes": "확인 필요"} |
| 베어링 | text | VAPO bearing system |
| 팬속도 | composite | Hybrid 최대 1200 / Performance 최대 2000 / Advanced 최대 3000 RPM |
| 최대풍량 | composite | 100.9 CFM (Advanced 모드) |
| 최대풍압 | composite | 7.37 mm H₂O (Advanced 모드) |
| 최대 소음도 | composite | 39.7 dBA (Advanced 모드) |
| 커넥터 핀 | text | 4핀 PWM |
| LED 지원 | text | 없음 |
| 팬 연결 방식 | text | 데이지 체인 |
| 보증기간 | composite | 6년 (제조사 표기) |

새 문서 기준 정책 검증 (이 문서를 지금 새로 만든다면):

- 경고 `platform_section`: 출처 플랫폼만 다루는 문단: 'SFF 갤러리에서의 언급'
- 경고 `external_image_link`: 외부 이미지 링크가 본문에 있음

# TemplateData 개선안

기존 칸 이름은 그대로 두고 설명·자료형·예시만 채운다. 적용은 별도 승인 후 한다.

## Case

```json
{
  "이름": {
    "label": "이름",
    "type": "string",
    "description": "제조사, 모델, 리비전을 포함한 제품명"
  },
  "사진": {
    "label": "사진",
    "type": "wiki-file-name",
    "description": "위키에 올린 파일명만. URL이나 [[파일:]] 문법은 넣지 않는다."
  },
  "사이즈": {
    "label": "사이즈",
    "type": "string",
    "description": "dimensions (dimensions, 단위 mm). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "135 × 335 × 220 mm (W×D×H)"
  },
  "부피": {
    "label": "부피",
    "type": "string",
    "description": "volume (quantity, 단위 L). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "<숫자> L"
  },
  "재질": {
    "label": "재질",
    "type": "string",
    "description": "material (list). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "출시일": {
    "label": "출시일",
    "type": "date",
    "description": "release_date (date). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "2024년 5월"
  },
  "수냉": {
    "label": "수냉",
    "type": "string",
    "description": "radiator_support (text). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "PCIe 슬롯": {
    "label": "PCIe 슬롯",
    "type": "number",
    "description": "pcie_slots (integer, 단위 슬롯). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "<숫자> 슬롯"
  },
  "메인보드 호환": {
    "label": "메인보드 호환",
    "type": "string",
    "description": "motherboard_support (list). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "파워서플라이 호환": {
    "label": "파워서플라이 호환",
    "type": "string",
    "description": "psu_support (list). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  }
}
```

## Motherboard

```json
{
  "이름": {
    "label": "이름",
    "type": "string",
    "description": "제조사, 모델, 리비전을 포함한 제품명"
  },
  "사진": {
    "label": "사진",
    "type": "wiki-file-name",
    "description": "위키에 올린 파일명만. URL이나 [[파일:]] 문법은 넣지 않는다."
  },
  "소켓": {
    "label": "소켓",
    "type": "string",
    "description": "socket (text). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "칩셋": {
    "label": "칩셋",
    "type": "string",
    "description": "chipset (text). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "DDR 버전": {
    "label": "DDR 버전",
    "type": "string",
    "description": "memory_type (enum). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "DDR4, DDR5, LPDDR5"
  },
  "사이즈": {
    "label": "사이즈",
    "type": "string",
    "description": "form_factor (enum). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "Mini-ITX, Mini-DTX, Micro-ATX"
  },
  "전원부": {
    "label": "전원부",
    "type": "string",
    "description": "vrm (text). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "M.2": {
    "label": "M.2",
    "type": "string",
    "description": "m2_slots (list). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "출시일": {
    "label": "출시일",
    "type": "date",
    "description": "release_date (date). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "2024년 5월"
  },
  "가격": {
    "label": "가격",
    "type": "string",
    "description": "price (price). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "1,590,000 KRW (KR, 2024년 1월, 출시가)"
  }
}
```

## CPU쿨러

```json
{
  "이름": {
    "label": "이름",
    "type": "string",
    "description": "제조사, 모델, 리비전을 포함한 제품명"
  },
  "사진": {
    "label": "사진",
    "type": "wiki-file-name",
    "description": "위키에 올린 파일명만. URL이나 [[파일:]] 문법은 넣지 않는다."
  },
  "냉각 방식": {
    "label": "냉각 방식",
    "type": "string",
    "description": "cooling_type (enum). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "공랭, 일체형 수랭, 커스텀 수랭"
  },
  "CPU소켓": {
    "label": "CPU소켓",
    "type": "string",
    "description": "sockets (list). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "높이": {
    "label": "높이",
    "type": "string",
    "description": "total_height (quantity, 단위 mm). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "<숫자> mm"
  },
  "라디에이터크기": {
    "label": "라디에이터크기",
    "type": "string",
    "description": "radiator_size (quantity, 단위 mm). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "<숫자> mm"
  },
  "팬 크기/개수": {
    "label": "팬 크기/개수",
    "type": "string",
    "description": "fans (text). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "최대 팬속": {
    "label": "최대 팬속",
    "type": "string",
    "description": "max_fan_speed (quantity, 단위 RPM). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "<숫자> RPM"
  },
  "TDP": {
    "label": "TDP",
    "type": "string",
    "description": "rated_tdp (quantity, 단위 W). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "<숫자> W"
  },
  "보증기간": {
    "label": "보증기간",
    "type": "string",
    "description": "warranty (warranty). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "3년 (KR)"
  },
  "출시일": {
    "label": "출시일",
    "type": "date",
    "description": "release_date (date). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "2024년 5월"
  },
  "출시가격": {
    "label": "출시가격",
    "type": "string",
    "description": "price (price). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "1,590,000 KRW (KR, 2024년 1월, 출시가)"
  }
}
```

## Fan

```json
{
  "이름": {
    "label": "이름",
    "type": "string",
    "description": "제조사, 모델, 리비전을 포함한 제품명"
  },
  "사진": {
    "label": "사진",
    "type": "wiki-file-name",
    "description": "위키에 올린 파일명만. URL이나 [[파일:]] 문법은 넣지 않는다."
  },
  "팬 크기": {
    "label": "팬 크기",
    "type": "string",
    "description": "size (quantity, 단위 mm). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "<숫자> mm"
  },
  "베어링": {
    "label": "베어링",
    "type": "string",
    "description": "bearing (text). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "팬속도": {
    "label": "팬속도",
    "type": "string",
    "description": "speed_modes (list). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "최대풍량": {
    "label": "최대풍량",
    "type": "string",
    "description": "max_airflow (list). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "최대풍압": {
    "label": "최대풍압",
    "type": "string",
    "description": "max_pressure (list). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "최대 소음도": {
    "label": "최대 소음도",
    "type": "string",
    "description": "max_noise (list). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "커넥터 핀": {
    "label": "커넥터 핀",
    "type": "string",
    "description": "connector (enum). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "3핀, 4핀 PWM"
  },
  "LED 지원": {
    "label": "LED 지원",
    "type": "boolean",
    "description": "rgb (bool). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "예"
  },
  "팬 연결 방식": {
    "label": "팬 연결 방식",
    "type": "string",
    "description": "daisy_chain (text). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "보증기간": {
    "label": "보증기간",
    "type": "string",
    "description": "warranty (warranty). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "3년 (KR)"
  },
  "출시일": {
    "label": "출시일",
    "type": "date",
    "description": "release_date (date). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "2024년 5월"
  },
  "출시가격": {
    "label": "출시가격",
    "type": "string",
    "description": "price (price). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "1,590,000 KRW (KR, 2024년 1월, 출시가)"
  }
}
```

## PSU

```json
{
  "이름": {
    "label": "이름",
    "type": "string",
    "description": "제조사, 모델, 리비전을 포함한 제품명"
  },
  "사진": {
    "label": "사진",
    "type": "wiki-file-name",
    "description": "위키에 올린 파일명만. URL이나 [[파일:]] 문법은 넣지 않는다."
  },
  "정격 출력": {
    "label": "정격 출력",
    "type": "string",
    "description": "rated_output (quantity, 단위 W). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "<숫자> W"
  },
  "폼팩터": {
    "label": "폼팩터",
    "type": "string",
    "description": "form_factor (enum). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "SFX, SFX-L, ATX"
  },
  "크기": {
    "label": "크기",
    "type": "string",
    "description": "dimensions (dimensions, 단위 mm). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "135 × 335 × 220 mm (W×D×H)"
  },
  "80PLUS": {
    "label": "80PLUS",
    "type": "string",
    "description": "efficiency (enum). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "standard, bronze, silver"
  },
  "케이블 방식": {
    "label": "케이블 방식",
    "type": "string",
    "description": "modularity (enum). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "일체형, 세미 모듈러, 풀 모듈러"
  },
  "커넥터": {
    "label": "커넥터",
    "type": "string",
    "description": "connectors (list). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "냉각팬/베어링": {
    "label": "냉각팬/베어링",
    "type": "string",
    "description": "fan (text). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "보증기간": {
    "label": "보증기간",
    "type": "string",
    "description": "warranty (warranty). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "3년 (KR)"
  },
  "출시일": {
    "label": "출시일",
    "type": "date",
    "description": "release_date (date). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "2024년 5월"
  },
  "출시가격": {
    "label": "출시가격",
    "type": "string",
    "description": "price (price). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "1,590,000 KRW (KR, 2024년 1월, 출시가)"
  }
}
```

## GPU

```json
{
  "이름": {
    "label": "이름",
    "type": "string",
    "description": "제조사, 모델, 리비전을 포함한 제품명"
  },
  "사진": {
    "label": "사진",
    "type": "wiki-file-name",
    "description": "위키에 올린 파일명만. URL이나 [[파일:]] 문법은 넣지 않는다."
  },
  "칩셋제조사": {
    "label": "칩셋제조사",
    "type": "string",
    "description": "chipset_vendor (enum). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "NVIDIA, AMD, Intel"
  },
  "칩셋명": {
    "label": "칩셋명",
    "type": "string",
    "description": "chipset (text). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "클럭": {
    "label": "클럭",
    "type": "string",
    "description": "boost_clock (quantity, 단위 MHz). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "<숫자> MHz"
  },
  "코어 수": {
    "label": "코어 수",
    "type": "number",
    "description": "cores (integer, 단위 개). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "<숫자> 개"
  },
  "메모리 버스": {
    "label": "메모리 버스",
    "type": "number",
    "description": "memory_bus (integer, 단위 bit). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "<숫자> bit"
  },
  "인터페이스": {
    "label": "인터페이스",
    "type": "string",
    "description": "interface (text). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": ""
  },
  "TDP": {
    "label": "TDP",
    "type": "string",
    "description": "board_power (quantity, 단위 W). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "<숫자> W"
  },
  "권장 파워": {
    "label": "권장 파워",
    "type": "string",
    "description": "recommended_psu (quantity, 단위 W). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "<숫자> W"
  },
  "출시일": {
    "label": "출시일",
    "type": "date",
    "description": "release_date (date). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "2024년 5월"
  },
  "출시가격": {
    "label": "출시가격",
    "type": "string",
    "description": "price (price). 출처에 있는 값만, 조건·허용 오차는 괄호로 남긴다.",
    "example": "1,590,000 KRW (KR, 2024년 1월, 출시가)"
  }
}
```

