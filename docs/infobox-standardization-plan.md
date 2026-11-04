# 인포박스 데이터 표준화 실행 계획

sffwiki 인포박스(틀 + Page Forms 양식)의 입력 데이터를 표준화하기 위한 단계별 계획.
"사이즈를 사람마다 다르게 쓴다" 같은 표기 흔들림을 **입력 단계에서 차단**하고 **표시 단계에서 정규화**하는 것이 목표.

> 적용 전 검토용 문서. 실제 적용은 단계별로 진행하며, 각 단계는 되돌릴 수 있도록 편집 전 원본을 백업한다.

---

## 1. 표준화 3계층 모델

| 계층 | 위치 | 하는 일 | 도구 |
|------|------|---------|------|
| 1층. 입력 제약 | `Form:*` | 애초에 틀린 형식을 못 넣게 함 | Page Forms 입력 타입 (`number`, `datepicker`, `dropdown`, `combobox`, `tokens`, `regexp`) |
| 2층. 표시 정규화 | `틀:*` | 저장값을 일관된 형식으로 출력 | `{{#if}}`, `{{formatnum:}}`, 단위 자동 부착 |
| 3층. 저장·질의 | `틀:*` + Cargo | 타입 강제, 비교표/필터 | `#cargo_declare`, `#cargo_store` (선택, 후순위) |

**핵심 원칙**

1. **수치는 숫자만 저장하고 단위는 틀이 붙인다.** (`500` 저장 → 표에 `500 nit`)
2. **범주형은 드롭다운 고정 목록**에서 고른다. (자유 입력 금지)
3. **날짜는 ISO(YYYY-MM-DD)** 로 저장(datepicker).
4. **복합값(크기·해상도·읽기/쓰기)은 하위 필드로 분리**해 순서·구분자를 틀이 고정한다.
5. **가격은 숫자만 저장**하고 `{{formatnum:}}`로 천 단위 콤마 + "원" 부착.
6. 빈 값은 항상 `—`로 표시.

---

## 2. 입력 타입 카탈로그 (재사용 규칙)

| 코드 | 입력 타입(양식) | 저장 형태 | 표시(틀) | 적용 필드 예시 |
|------|----------------|-----------|----------|----------------|
| `TEXT` | text | 자유 텍스트 | 그대로 | 이름, 칩셋명, 전원부 |
| `IMG` | `uploadable|image preview` | 파일명 | `[[파일:...]]` | 사진 *(적용 완료)* |
| `ENUM` | `dropdown` (또는 다중값이면 `tokens`) | 고정 토큰 | 그대로 | 제조사, 소켓, 폼팩터, 패널 종류 … |
| `NUM` | `input type=number` | 숫자만 | `숫자 단위` | TDP, 밝기, 무게, 용량 … |
| `NUM2` | number ×2 | 숫자 2개 | `A / B 단위` | 코어/스레드, 읽기/쓰기 속도 |
| `DIM` | number ×3 | 숫자 3개 | `가로 × 세로 × 두께 mm` | 크기, 사이즈 |
| `RES` | number ×2 (또는 ENUM) | 숫자 2개 | `가로 × 세로` | 해상도 |
| `DATE` | `input type=datepicker` | `YYYY-MM-DD` | 그대로/`YYYY년 M월` | 출시일 |
| `PRICE` | `input type=number` | 숫자만(KRW) | `{{formatnum:}}원` | 출시가격, 가격 |
| `BOOL` | `dropdown (지원/미지원 등)` | 고정 토큰 | 그대로 | 오버클럭 지원, 방열판, 수냉 … |
| `LIST` | `tokens` (콤마 구분) | 콤마 목록 | 목록 | 입력 단자, 커넥터, 연결 |

---

## 3. 정의해야 할 통제 어휘 (드롭다운 목록)

양식의 `values=` 또는 `values from category=`에 쓸 고정 목록. (초안 — 운영하며 보강)

- **제조사(공통)**: ASUS, MSI, GIGABYTE, ASRock, Intel, AMD, NVIDIA, Samsung, SK하이닉스, Corsair, Seasonic, NZXT, Lian Li, Cooler Master, be quiet!, Noctua, 기타
- **CPU 소켓**: LGA1700, LGA1851, AM4, AM5, 기타
- **메인보드 폼팩터/사이즈**: ATX, Micro-ATX, Mini-ITX, E-ATX
- **칩셋(메인보드)**: Z790, B760, Z890, B850, X670E, B650, 기타
- **DDR 버전 / 메모리 규격**: DDR4, DDR5, LPDDR5, LPDDR5X
- **DRAM 폼팩터**: DIMM, SO-DIMM
- **SSD 폼팩터**: M.2 2280, M.2 2230, 2.5인치, mSATA
- **SSD 인터페이스**: PCIe 5.0 x4, PCIe 4.0 x4, PCIe 3.0 x4, SATA
- **SSD 프로토콜**: NVMe, AHCI(SATA)
- **GPU 인터페이스**: PCIe 5.0 x16, PCIe 4.0 x16
- **패널 종류(모니터)**: IPS, VA, TN, OLED, QD-OLED
- **화면 비율**: 16:9, 16:10, 21:9, 32:9, 3:2, 4:3
- **80PLUS**: Standard, White, Bronze, Silver, Gold, Platinum, Titanium
- **PSU 폼팩터**: ATX, SFX, SFX-L, TFX
- **냉각 방식(쿨러)**: 공랭, 수냉(AIO), 수냉(커스텀)
- **베어링(팬)**: 슬리브, 볼, 유체(FDB), 자기부상
- **BOOL 공통**: 지원 / 미지원  ·  유 / 무

---

## 4. 틀별 필드 매핑

각 필드에 권장 코드(§2)와 단위를 표기. **굵게** 표시된 필드가 현재 흔들림이 큰 우선 표준화 대상.

### 공통 필드 (모든 틀)
- 이름 → `TEXT` (기본값 `{{PAGENAME}}`)
- 사진 → `IMG` *(완료)*
- 제조사 → `ENUM`
- **출시일 → `DATE`**
- **출시가격 / 가격 → `PRICE` (원)**

### 틀:Case (13)
| 필드 | 코드 | 단위/목록 |
|------|------|-----------|
| 제조사 | ENUM | 제조사 목록 |
| **사이즈** | DIM | mm (가로×세로×높이) |
| 부피 | NUM | L |
| 재질 | LIST/ENUM | 강화유리, 알루미늄, 스틸, ABS … |
| CPU 높이 | NUM | mm (쿨러 최대높이) |
| 수냉 | BOOL/LIST | 지원 라디에이터 크기 목록 |
| GPU 크기 | NUM | mm (최대 길이) |
| PCIe 슬롯 | NUM | 개 |
| 메인보드 호환 | LIST(ENUM) | ATX, mATX, ITX … |
| 파워서플라이 호환 | LIST(ENUM) | ATX, SFX … |

### 틀:CPU (14)
- 소켓 규격 → ENUM · **코어/스레드 → NUM2 (개)** · 기본클럭/최대클럭 → NUM (GHz) · L3캐시 → NUM (MB) · TDP → NUM (W) · 공정 → NUM (nm) · 내장그래픽 → TEXT/BOOL · 메모리 호환 → LIST(ENUM, DDR4/DDR5)

### 틀:CPU쿨러 (13)
- 냉각 방식 → ENUM · CPU소켓 → LIST(ENUM) · 높이 → NUM (mm) · 라디에이터크기 → ENUM (240/280/360…) · **팬 크기/개수 → NUM2 (mm / 개)** · 최대 팬속 → NUM (RPM) · TDP → NUM (W) · 보증기간 → NUM (년)

### 틀:DRAM (13)
- 메모리 규격 → ENUM · 폼팩터 → ENUM · 용량 → NUM (GB) · 동작 클럭 → NUM (MT/s) · 램 타이밍 → `regexp` (CL##-##-##-##) · 동작 전압 → NUM (V) · 오버클럭 지원 → BOOL · 방열판 → BOOL

### 틀:Fan (15)
- 팬 크기 → NUM (mm) · 베어링 → ENUM · 팬속도 → NUM (RPM) · 최대풍량 → NUM (CFM) · 최대풍압 → NUM (mmH₂O) · 최대 소음도 → NUM (dBA) · 커넥터 핀 → ENUM (3핀/4핀PWM) · LED 지원 → BOOL · 팬 연결 방식 → ENUM · 보증기간 → NUM (년)

### 틀:GPU (15) — ★ 시범 후보
- 칩셋제조사 → ENUM (NVIDIA/AMD/Intel) · 칩셋명 → TEXT · 클럭 → NUM (MHz) · 코어 수 → NUM (개) · 메모리 → NUM (GB) · 메모리 버스 → NUM (bit) · 인터페이스 → ENUM · **크기 → DIM (mm)** · TDP → NUM (W) · 권장 파워 → NUM (W)

### 틀:Laptop (15)
- 프로세서 → TEXT · 메모리 용량 → NUM (GB) · 그래픽 → TEXT · 저장장치 → NUM (GB) · 디스플레이 → NUM (인치) · 밝기 → NUM (nit) · 배터리 용량 → NUM (Wh) · 충전 전력 → NUM (W) · **크기 → DIM (mm)** · 무게 → NUM (g)

### 틀:MiniPC (12)
- 프로세서 → TEXT · 메모리 용량 → NUM (GB) · 그래픽 → TEXT · 저장장치 → NUM (GB) · TDP → NUM (W) · **크기 → DIM (mm)** · 무게 → NUM (g)

### 틀:Monitor (18) — ★ 시범 후보(필드 많음)
- 화면 크기 → NUM (인치) · 화면 비율 → ENUM · 패널 종류 → ENUM · **해상도 → RES** · 최대 주사율 → NUM (Hz) · 응답 속도 → NUM (ms) · 밝기 → NUM (nit) · 명암비 → `regexp` (####:1) · 색상 영역 → TEXT/LIST · 입력 단자 → LIST · 스탠드 기능 → LIST · VESA 규격 → ENUM (75×75/100×100) · 소비 전력 → NUM (W)

### 틀:Motherboard (10)
- 소켓 → ENUM · 칩셋 → ENUM · DDR 버전 → ENUM · **사이즈 → ENUM (폼팩터)** · 전원부 → TEXT (예: 16+1+1) · M.2 → NUM (슬롯 수) · 가격 → PRICE

### 틀:PSU (13)
- 정격 출력 → NUM (W) · 폼팩터 → ENUM · **크기 → DIM (mm)** · 80PLUS → ENUM · 케이블 방식 → ENUM (풀모듈러/세미/논모듈러) · 커넥터 → LIST · 냉각팬/베어링 → ENUM · 보증기간 → NUM (년)

### 틀:SSD (15)
- 용량 → NUM (GB) · 폼팩터 → ENUM · 인터페이스 → ENUM · 프로토콜 → ENUM · 컨트롤러 → TEXT · DRAM 여부 → BOOL · **읽기/쓰기 속도 → NUM2 (MB/s)** · 방열판 여부 → BOOL · 내구성 → NUM (TBW) · 보증기간 → NUM (년)

### 틀:TabletPC (21) — ⚠ 인포박스 표 시작이 `{{|`로 깨져 있음 → 표준화 시 `{|`로 함께 수정
- 프로세서 → TEXT · 메모리 용량 → NUM (GB) · 저장장치 → NUM (GB) · 그래픽 → TEXT · 운영체제 → ENUM · 디스플레이 → NUM (인치) · **해상도 → RES** · 화면 비율 → ENUM · 밝기 → NUM (nit) · 주사율 → NUM (Hz) · 터치·펜 → BOOL/TEXT · 연결 → LIST · 배터리 용량 → NUM (mAh) · 충전 전력 → NUM (W) · **크기 → DIM (mm)** · 무게 → NUM (g)

### 틀:잡템 (7)
- 종류 → ENUM · 구매처 → TEXT · 설명1~3 → TEXT (표준화 대상 아님)

### 틀:후기 (14)
- 부품 필드(CPU, 메인보드 …) → 이미 `wiki-page-name` autocomplete (정확한 문서 제목 선택). 표준화 양호. 작성자 → TEXT.

---

## 5. 단계별 실행 계획

### Phase 0 — 준비
- [ ] 통제 어휘(§3) 확정 — 운영자 검토.
- [ ] `틀:TabletPC` 인포박스 `{{|` → `{|` 표 깨짐 복구 (생성 스크립트 버그 잔재).
- [ ] 모든 틀/양식 편집 전 원본 백업(`/tmp/forms_backup`, `templates_backup`).

### Phase 1 — 시범 (틀 1종: GPU 권장)
1. `틀:GPU`: 단위 자동 부착(2층), `크기`를 `가로/세로/두께`로 분리, `출시일/출시가격` 정규화.
2. `Form:GPUForm`: 제조사·칩셋제조사·인터페이스 → 드롭다운, 수치 → `number`, 출시일 → `datepicker`, 크기 → number ×3.
3. TemplateData 갱신(타입·설명·예시) — AI extension/위지윅 편집과도 호환.
4. 기존 GPU 문서 1~2건으로 표시·편집 동작 확인.
5. 결과 검토 후 패턴 확정.

### Phase 2 — 전체 확산
- 확정된 패턴을 나머지 13종 틀/양식에 일괄 적용.
- 공통 필드(제조사/출시일/출시가격)부터 → 틀별 고유 수치/범주 필드 순.
- 분리 필드(크기·해상도·읽기쓰기)는 **하위 호환**: 기존 단일 `크기` 값이 있으면 그대로 출력하고, 신규 입력은 분리 필드 우선. (틀에서 `{{#if:{{{가로|}}}|분리표시|{{{크기|}}}}}`)

### Phase 3 — Cargo 구조화 (선택, 후순위)
- 부품 종류별 Cargo 테이블 선언(타입 + `allowed values`).
- `#cargo_store`로 인포박스가 자동 저장 → "TDP ≤ 250W GPU 목록", "가격순 SSD 비교표" 등 질의 페이지 구축.
- 기존 문서 재저장(`refreshData`).

---

## 6. 마이그레이션·리스크 메모

- **기존 데이터 호환**: 필드를 분리·수치화하면 과거 자유 텍스트 값이 단위/형식과 어긋날 수 있음 → 틀에서 구식 값 fallback 유지, 점진 정리.
- **드롭다운 누락값**: 고정 목록에 없는 제품 등장 시 "기타" 옵션 + 자유 입력 보조(combobox) 필요.
- **AI extension 연동**: AI 자동 생성 파이프라인이 분리 필드(가로/세로/두께)·수치 규칙을 알도록 TemplateData/프롬프트 동기화 필요(별도 작업).
- **숫자 입력 강제의 부작용**: "약 500", "~600" 같은 근사 표기 불가 → 보조 메모 필드 또는 placeholder 안내로 보완.
- 모든 변경은 틀→양식→TemplateData 순으로 함께 갱신해야 표시·입력·문서편집이 어긋나지 않음.
