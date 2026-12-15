# SFFWiki 3D Build Studio — 커뮤니티 에셋 제작 표준 & 프롬프트 가이드

> **목적**: SFFWiki 기여자가 AI(GPT/Claude 등) 또는 Blender/CAD로 제작한 3D 부품·케이스(`.glb`)를 업로드했을 때, **수동 좌표 보정 없이 자동 결착**되고 **누가 만든 부품이든 동일한 실사 스튜디오 톤**을 유지하도록 하기 위한 공식 표준입니다.

---

## 1. 좌표계·단위·Export 기본 규약

| 항목 | 표준 규약 | 비고 |
|---|---|---|
| **파일 포맷** | `.glb` (glTF 2.0 Binary) | 단일 파일, 텍스처 내장 |
| **모델링 단위** | Blender 기준 `1m = 1000mm` (`mm` 단위 설계 후 m 스케일 Export) | glTF 1 unit = 1 meter |
| **축 변환** | Blender Z-Up → glTF Exporter 기본 `+Y Up` 활성화 | Three.js `(X, Y, Z)`에서 `+Z = 전면`, `+Y = 상단`, `-X = 창/GPU 측면` |
| **트랜스폼 적용** | Export 전 모든 오브젝트 `Apply Scale (1,1,1)` 필수 | 음수 스케일(`-1`) 금지 (법선/면 뒤집힘 유발) |
| **면 방향 (Winding)** | 모든 외부 면 노멀 바깥쪽(CCW) | 양면(`DoubleSide`) 남발 금지 |
| **압축 파이프라인** | 업로드/승인 시 `optimize-hardware.mjs` (Meshopt `-cc -kn -km -ke` + 무손실 WebP) 자동 적용 | 노드명·재질명·`extras` 보존 |

---

## 2. 카테고리별 원점(Origin) & 필수 기준 Empty 규약

[asset_compat_rules.json](../prototypes/build-studio/backend/data/asset_compat_rules.json)이 브라우저와 서버가 함께 사용하는 규격 원본입니다. `GET /api/studio/spec-rules` 또는 **부품 호환성 규칙** 탭에서 확인할 수 있습니다. `requiredNodes`에 지정된 Empty 이름은 대소문자까지 일치해야 하며 하나라도 빠지면 **FAIL · 제출 불가**입니다. `optionalNodes`는 생략할 수 있습니다.

Mechanical Datum Contract v2에서 부품 원점은 곧 `mate_primary`입니다. 장착은 그 원점(항등 회전, 단위 스케일)을 부모의 6-DoF `socket_*` 프레임에 일치시키는 한 번의 강체 결합이며, 치수나 별도의 장착 회전으로 위치를 보정하지 않습니다. 메인보드가 없으면 `socket_cooler_cpu` / `socket_dimm_*` / `socket_gpu_pcie` 기본 프레임을 쓰고, 보드 GLB에 같은 이름의 Empty가 있으면 그 포즈가 우선합니다. AIO는 모델의 `port_tube_*`를 우선 사용하고, 없는 쪽에만 기본 연결점을 만듭니다.

| 카테고리 | 원점 `(0, 0, 0)` = `mate_primary` | 성장·방향 | 필수 Empty | `mountInterface` |
|---|---|---|---|---|
| **케이스 (`case`)** | 발바닥 접지면 중심 (`min Y = 0`) | 전면 `+Z`, 창/좌측 `-X`, 후면 `-Z` | `mate_primary`, `socket_mobo_itx` | `case.chassis.v1` |
| **메인보드 (`mobo`)** | 후면 I/O 스탠드오프 기준점 (PCB 밑면 `Y = 0`) | 부품면 `+Y`, 전면 `+X`, 확장 `+Z` | `mate_primary`, `socket_cooler_cpu`, `socket_dimm_1`, `socket_gpu_pcie` | `mobo.atx_family.v1` |
| **그래픽카드 (`gpu`)** | PCIe x16 골드핑거 삽입 기준점 | 브래킷 `-Z`, 길이 `+Z`, 카드 높이 `-X`, 두께 `-Y`, 백플레이트 `+Y` | `mate_primary` | `pcie.x16.v1` |
| **CPU 공랭 (`cooler`)** | 히트스프레더 접촉면 중심 (`Y = 0`) | 높이 `+Y`, 송풍 `-Z` | `mate_primary` | `cooler.cpu.v1` |
| **일체형 수냉 (`aio`)** | 콜드플레이트 밑면 중심 (`Y = 0`) | 높이 `+Y` | `mate_primary`, `port_tube_1`, `port_tube_2` | `cooler.cpu.v1` |
| **메모리 (`ram`)** | 모듈 1개의 골드핑거 하단 중심 (`Y = 0`) | 높이 `+Y` | `mate_primary` | `dimm.ddr5.v1` |
| **파워 (`psu`)** | AC 인렛 나사면 중심 (`Z = 0`) | 본체 `+Z`, 상단 `+Y`, 팬 그릴 `-Y` | `mate_primary` | `psu.sfx.v1` / `psu.atx.v1` / `psu.flex_atx.v1` |
| **시스템 팬 (`fan_top`, `fan_rear`)** | 장착 나사면 중심 (`Y = 0`) | 본체 `+Y` `0..27mm`, 배기 `+Y` | `mate_primary` | `fan.120.v1` |

`mate_primary` extras는 `role: "mate"`, `mountInterface`, `assetSpecVersion: "2.0"` 입니다. `socket_*` / `port_*` 는 위치만이 아니라 회전을 가진 6-DoF Empty이며, extras에 `role`, `mountInterface`, `exclusiveGroup`, `extraTravel`(분해도, 미터), `followPartPrefix`, `spineFactor`를 둘 수 있습니다. 케이스의 선택 소켓은 `socket_psu_sfx`, `socket_psu_atx`, `socket_gpu_pcie`, `socket_fan_top_1`, `socket_fan_rear_1`, `socket_rad_top` 입니다. 메인보드 선택 노드는 `socket_dimm_2`, `port_atx24` 입니다. GPU 전원은 `port_12v2x6` 또는 `port_pcie8`, 파워 모듈러는 `port_atx24` / `port_gpu_pwr`, AIO 라디에이터는 `port_rad_1` / `port_rad_2`(`rad.240.v1`)입니다. **튜브·라디에이터 본체는 워터블록 GLB에 넣지 않습니다.** 엔진이 포트를 동적 튜브로 잇습니다.

### 2.1 케이스 팬·라디에이터 소켓(`socket_fan_*`) 메타데이터 규약

케이스 `.glb` 안에 팬 장착면 중심으로 Empty를 둡니다. `extras`를 넣을 경우 `zone`, `sizes_mm`(80, 92, 120, 140 중 하나 이상), 양수인 `max_thickness_mm`, `default_dir`를 함께 지정하세요.

```python
empty = bpy.data.objects.new("socket_fan_top_1", None)
empty["label"] = "상단 팬 1"
empty["zone"] = "top"               # top | bottom | front | rear | side
empty["sizes_mm"] = [120, 140]      # 장착 가능 팬 직경
empty["max_thickness_mm"] = 25      # 슬림 전용이면 15
empty["default_dir"] = "exhaust"    # intake | exhaust
empty["follow_part"] = "S04"        # 분해도 시 따라갈 레일/패널
empty["rad_support_mm"] = 240       # 선택: 라디에이터 지원 시 120 | 140 | 240 | 280 | 360
empty["rad_max_stack_mm"] = 46      # 선택: 라디에이터 + 팬 총 허용 두께(mm)
```

---

## 3. 표준 PBR 재질 팔레트 (비주얼 톤 통일)

서로 다른 기여자가 만든 모델이 같은 조명 아래에서 이질감 없이 어울리도록 **재질명 프리픽스**와 **물리 파라미터 범위**를 통일합니다. 엔진 로드 시 표준 프리픽스 재질에는 공통 미세 알루미늄 결·환경 반사 계수가 자동 적용됩니다.

| 표준 재질명 프리픽스 | 용도 | 권장 Base Color | Metalness | Roughness | 비고 |
|---|---|---|---:|---:|---|
| `SFF_Case_Primary` | 케이스 메인 외장 바디 (색상 변경 반응) | 케이스 기본색 | `0.76 ~ 0.90` | `0.24 ~ 0.36` | 출시 색상(`finishes[]`) 선택 시 자동 변경 + 미세 아노다이징 결 적용 |
| `SFF_Case_Secondary` | 투톤 보조 외장 패널 (색상 변경 반응) | 보조색 | `0.76 ~ 0.90` | `0.26 ~ 0.38` | 투톤 마감 시 `secondaryHex` 반영 |
| `SFF_Case_Fixed_*` | **고정 색상 파츠** (T1 측면 블랙 메쉬, 원목 전면, 내부 섀시·나사·고무발) | 실물 고유색 | 실물 기준 | 실물 기준 | **색상 변경에 반응하지 않고 실물 그대로 고정** |
| `SFF_Alu_Anodized_*` | CNC 알루미늄 프레임·패널·방열판 | `#1c2026` / `#c8cdd4` / `#8b9099` | `0.85 ~ 0.95` | `0.24 ~ 0.38` | 엔진 미세 브러시드 노멀 자동 부여 |
| `SFF_Steel_Powder_*` | 분체도장 강판·내부 레일 | `#181a1e` / `#e8ebef` | `0.15 ~ 0.30` | `0.48 ~ 0.65` | 과도한 광택 금지 |
| `SFF_Heatsink_Fin_*` | 쿨러·GPU 알루미늄/니켈 핀 | `#b8bec7` / `#22252b` | `0.88 ~ 0.96` | `0.20 ~ 0.34` | |
| `SFF_Copper_Pipe` | 구리 히트파이프 | `#c77c52` | `0.95` | `0.22 ~ 0.30` | |
| `SFF_PCB_Matte` | 메인보드·GPU 기판 | `#16191f` | `0.05` | `0.55 ~ 0.72` | |
| `SFF_Plastic_Matte_*` | 팬 프레임·슈라우드·커넥터 | `#1b1d21` / `#4f3a2e` | `0.0` | `0.45 ~ 0.68` | |
| `SFF_Glass_Smoke` | 스모크 강화유리 | `#9fb4c4` | `0.0` | `0.05` | 투명도 `0.14~0.18`, 엔진 유리 재질로 자동 업그레이드 |
| `SFF_Perf_Mesh` | 타공 메쉬 패널 (색상 변경 가능) | 케이스 색상 | `0.6 ~ 0.85` | `0.35 ~ 0.50` | **실제 구멍 지오메트리 금지** — 2트라이 평면 + UV 타공 알파맵 사용 (고정색 메쉬는 `SFF_Case_Fixed_Mesh` 사용) |
| `SFF_LED_Fixed_*` | **고정 단색 LED** (ROG 로고, RTX FE 로고, 전원 LED 등) | 출고 고유 발광색 | `0.0` | `0.20` | 출고 기본 색상 고정 보존 (`rgbEnabled` 토글 연동) |
| `SFF_LED_ARGB` / `SFF_LED_RGB_*` | 주소지정 RGB 디퓨저·팬·워터블록 | 발광색 지정 | `0.0` | `0.20` | 반드시 0이 아닌 `emissive` 지정 (엔진 RGB 토글 및 프로필 연동) |

### 3.1 엔진 Material Normalizer (재질 자동 정규화 레이어)
기여자·AI 툴 간 재질 편차를 제거하기 위해 `StudioEngine` 로드 시 모든 실물 GLB 재질에 아래 정규화를 자동 적용합니다.
1. **순수 검정 클램프**: Base Color가 `#14161a` 미만인 완전 검정은 AgX 톤매핑 하에서 입체감이 사라지므로 `#14161a` 이상으로 자동 보정
2. **환경 반사·포그 통일**: 모든 하드웨어 재질 `fog = false`, 표준 `envMapIntensity` 정규화
3. **표준 프리픽스 강화**: `SFF_Alu_*` / `SFF_Case_Primary`에는 공통 미세 아노다이징 알루미늄 그레인(`aluGrain`) 자동 적용, `SFF_Case_Fixed_*`는 어떤 케이스 색상을 선택해도 고유 색상을 유지
4. **LED 계층 분리**: `SFF_LED_Fixed_*`는 제품 고유의 출고 단색 발광을 보존하고, `SFF_LED_ARGB` / `SFF_LED_RGB_*`는 스튜디오 RGB 토글·프로필에 연동

> **금지 사항**: `Roughness < 0.04` 완전 거울(유리 제외), `Base Color = #000000` 순수 검정(최소 `#14161a` 이상 권장 — AgX 하에서 디테일 유지), `Unlit` 재질 남용.

---

## 4. 폴리곤·텍스처·용량 예산

| 카테고리 | 권장 삼각형 수 | 상한(초과 시 FAIL) | 압축 후 `.glb` 목표 | 내장 텍스처 |
|---|---:|---:|---:|---|
| **케이스** | 40,000 ~ 120,000 | 180,000 | ≤ 1.5 MB | 최대 1024px (WebP/KTX2) |
| **그래픽카드 / 메인보드** | 30,000 ~ 90,000 | 150,000 | ≤ 1.5 MB | 최대 1024px (로고/라벨만 사용) |
| **CPU 쿨러 / 파워 / AIO 블록** | 15,000 ~ 50,000 | 90,000 | ≤ 1.0 MB | 최대 512px |
| **RAM / 시스템 팬** | 5,000 ~ 25,000 | 50,000 | ≤ 600 KB | 최대 512px |

- **필수 경량화 원칙**:
  - 케이스 타공판·PSU 벌집 그릴을 실제 3D 구멍으로 파지 말 것 (수십만 트라이 유발) → 평면 + 알파/노멀맵 사용
  - 조립 시 외부에서 전혀 보이지 않는 내부 커패시터/나사산/PCB 뒷면 부품은 과감히 생략
  - 베벨(Bevel) 세그먼트는 1~2단으로 제한

---

## 5. 카테고리별 기본 AI 프롬프트 템플릿 (복붙용)

Web Plugin을 쓰지 않는 기여자는 Build Studio **3D 모델 올리기 → 표준 모델링 프롬프트** 탭에서 같은 규약의 프롬프트를 제품명·치수와 함께 복사할 수 있습니다. 아래 템플릿은 Mechanical Datum Contract v2(`mate_primary`, `assetSpecVersion: "2.0"`, `mountInterface`, 6-DoF `socket_*` / `port_*`)와 같습니다. `[대괄호]`만 제품 값으로 바꿉니다.

### 5.1 공통 시스템 블록 (모든 카테고리 앞부분에 포함)

```text
너는 SFFWiki 3D Build Studio용 Blender 4.x Python 모델링 엔지니어다.
Web Plugin 없이 만드는 모델도 Mechanical Datum Contract v2를 따르면 수동 좌표 보정 없이 결착된다.
실제 제품 스펙(mm)에 기반한 포토리얼 로우~미드폴리 모델의 단일 build.py를 작성하고 .glb로 내보내라.

[좌표계 · Mechanical Datum Contract v2]
- assetSpecVersion: "2.0"
- 1 unit = 1m (mm × 0.001). +Y Up, +Z Front, -X Window/Left, -Z Rear. 오른손 좌표계.
- 외부 면 노멀은 CCW. Export 전 Apply Scale (1,1,1). 음수 스케일 금지.
- bpy.ops.export_scene.gltf(..., export_format='GLB', export_yup=True, export_extras=True, export_apply=True). 조명·카메라 제외.
- mate_primary Empty는 로컬 원점 (0,0,0), 항등 회전, 단위 스케일이다.
- mate_primary extras: {"role":"mate","mountInterface":"[인터페이스]","assetSpecVersion":"2.0"}
- socket_* / port_* 는 6-DoF Empty(translation + quaternion)다. 장착은 mate_primary를 그 프레임에 일치시키는 한 번의 강체 결합이다.

[SFF_* PBR]
- 프리픽스: SFF_Case_Primary, SFF_Case_Secondary, SFF_Case_Fixed_*, SFF_Alu_Anodized_*, SFF_Steel_Powder_*, SFF_Heatsink_Fin_*, SFF_Copper_Pipe, SFF_PCB_Matte, SFF_Plastic_Matte_*, SFF_Glass_Smoke, SFF_Perf_Mesh, SFF_LED_Fixed_*, SFF_LED_ARGB, SFF_LED_RGB_*
- 순수 #000000 금지(최소 #14161a). Roughness >= 0.04 (SFF_Glass_Smoke 제외).
- SFF_Perf_Mesh 는 2트라이 평면 + 알파맵. 실제 구멍 지오메트리 금지.
- SFF_Case_Primary 는 케이스 색을 따른다. SFF_Case_Fixed_* 는 고정색이다.
- SFF_LED_Fixed_* 는 출고 단색. SFF_LED_ARGB / SFF_LED_RGB_* 는 0이 아닌 emissive.

[검수]
- node scripts/normalize-datum.mjs --audit
- Build Studio 브라우저 검증기에서 필수 Empty 누락·음수 스케일은 FAIL.
```

### 5.2 그래픽카드(GPU) 프롬프트 템플릿

```text
[공통 필수 규약 포함]

[대상] 그래픽카드 gpu · 제품명 [예: ASUS ProArt RTX 4080 SUPER OC]
- 치수 W×D×H mm: [두께 × 길이 × 높이]
- mountInterface: "pcie.x16.v1"
- mate_primary = PCIe x16 골드핑거 삽입 기준점.
- 브래킷 -Z, 길이 +Z, 카드 높이 -X, 두께 -Y, 백플레이트 +Y.
- 필수 Empty: mate_primary. 선택 6-DoF 포트: port_12v2x6 또는 port_pcie8.
- 삼각형 상한 150000. GLB 목표 1572864 bytes. 텍스처 1024px.
```

### 5.3 SFF 케이스 프롬프트 템플릿

```text
[공통 필수 규약 포함]

[대상] 케이스 case · 제품명 [예: NCASE M2 Grater]
- 외곽 W×D×H mm: [166 × 366 × 259]
- mountInterface: "case.chassis.v1"
- mate_primary = 발바닥 접지면 중심, min Y = 0. 전면 +Z, 창/좌측 -X, 후면 -Z.
- 필수 Empty: mate_primary, socket_mobo_itx (mountInterface "mobo.atx_family.v1").
- 선택 6-DoF 소켓: socket_psu_sfx ("psu.sfx.v1"), socket_psu_atx ("psu.atx.v1"), socket_gpu_pcie ("pcie.x16.v1"), socket_fan_top_1, socket_fan_rear_1 ("fan.120.v1"), socket_rad_top ("rad.240.v1").
- 소켓 extras: role, mountInterface, assetSpecVersion "2.0", exclusiveGroup, extraTravel [x,y,z] 미터, followPartPrefix, spineFactor.
- 팬 소켓 extras: zone, sizes_mm, max_thickness_mm, default_dir, rad_support_mm, rad_max_stack_mm.
- 패널은 label / part / travel(mm) 로 분해도에 참여. 타공은 SFF_Perf_Mesh 2트라이 평면.
- 삼각형 상한 180000. GLB 목표 1572864 bytes.
```

### 5.4 쿨러 · 파워 · 메모리 · 팬 · 메인보드 프롬프트 템플릿

```text
[공통 필수 규약 포함]

[CPU 공랭 cooler]
- mountInterface: "cooler.cpu.v1"
- mate_primary = 히트스프레더 접촉면 중심 (Y=0). 높이 +Y, 송풍 -Z.
- 필수 Empty: mate_primary. 삼각형 상한 90000.

[파워 psu]
- mountInterface: "psu.sfx.v1" | "psu.atx.v1" | "psu.flex_atx.v1" 중 실물 폼팩터 하나.
- mate_primary = AC 인렛 나사면 중심 (Z=0). 본체 +Z, 상단 +Y, 팬 그릴 -Y.
- 선택 6-DoF 포트: port_atx24, port_gpu_pwr. 삼각형 상한 90000.

[메모리 ram]
- mountInterface: "dimm.ddr5.v1"
- GLB는 모듈 1개. mate_primary = 골드핑거 하단 중심 (Y=0), 높이 +Y.
- 필수 Empty: mate_primary. 삼각형 상한 50000.

[시스템 팬 fan_top / fan_rear]
- mountInterface: "fan.120.v1"
- mate_primary = 장착 나사면 중심 (Y=0). 본체 +Y 0..27mm, 배기 +Y.
- 필수 Empty: mate_primary. 삼각형 상한 50000.

[메인보드 mobo]
- mountInterface: "mobo.atx_family.v1"
- mate_primary = 후면 I/O 스탠드오프 기준점 (PCB 밑면 Y=0). 부품면 +Y, 전면 +X, 확장 +Z.
- 필수 6-DoF 소켓: socket_cooler_cpu ("cooler.cpu.v1"), socket_dimm_1 ("dimm.ddr5.v1"), socket_gpu_pcie ("pcie.x16.v1").
- 선택: socket_dimm_2, port_atx24. 삼각형 상한 150000.
```

### 5.5 일체형 수냉(AIO) 워터블록 프롬프트 템플릿

```text
[공통 필수 규약 포함]

[대상] AIO 워터블록 aio · 제품명 [예: Cooler Master MasterLiquid 240 Atmos]
- mountInterface: "cooler.cpu.v1"
- mate_primary = 콜드플레이트 밑면 중심 (Y=0), 높이 +Y.
- 워터블록만 모델링한다. 라디에이터·팬·튜브는 넣지 않는다.
- 필수 6-DoF 포트: port_tube_1, port_tube_2 (간격 2mm 이상).
- 선택: port_rad_1, port_rad_2 (라디에이터 mountInterface "rad.240.v1").
- RGB는 SFF_LED_ARGB 또는 SFF_LED_RGB_* 와 0이 아닌 emissive.
- 삼각형 상한 90000. GLB 목표 1048576 bytes.
```

---

## 6. 커뮤니티 모델 업로드 및 위키 연동

### 6.1 문서 확인부터 승인까지

1. **문서 연동** — `/build-studio/?mode=submit` 또는 **3D 모델 올리기**에서 카테고리와 제품을 선택합니다. `GET /api/studio/wiki/search?q=…&category=…`로 검색하고 `GET /api/studio/wiki/verify?title=…&category=…`로 확인합니다. 모델링이 존재하는 제품은 반드시 SFFWiki 문서가 먼저 존재해야 합니다. 문서가 없으면 `createUrl`에서 작성한 뒤 다시 확인하세요. 오프라인에서는 로컬 대조와 검수만 가능합니다.
2. **자동 검수** — 문서 치수와 모델의 오차가 5mm 이하면 PASS, 15mm 이하면 WARN, 그보다 크면 FAIL입니다. `originCheck`는 바닥 높이·최소 높이·Mini-ITX 폭·깊이 또는 GPU Z축 범위·PSU 원점 위치를 카테고리별로 검사합니다. 원점 규약 위반, 경계 상자에서 축별 80mm 초과 이탈한 결착점, 2mm 미만의 AIO 포트 간격, 잘못된 팬 extras는 WARN입니다. 필수 Empty 누락이나 음수 스케일은 FAIL입니다.
3. **제출** — PASS 또는 WARN 파일만 `POST /api/studio/submissions`에 `multipart/form-data`로 전송합니다. `file`, `category`, 확인된 `wikiTitle`이 필수이며 작성자·라이선스·메모와 장착 회전 및 오프셋을 함께 보낼 수 있습니다. 서버는 문서와 원본 치수를 다시 검증합니다. HTTP 422의 `detail.code`가 `wiki_page_required`이면 문서를 먼저 만들고, `glb_validation_failed`이면 `detail.validation.checks`의 오류를 수정하세요. 성공하면 HTTP 201과 `pending` 제출 ID를 받습니다.
4. **검수 및 공개** — **제출 현황**은 `GET /api/studio/submissions`에서 상태별 목록을 불러옵니다. 관리자는 `X-Studio-Admin-Token` 헤더와 선택적인 `reviewNote`를 사용해 `POST /api/studio/submissions/{id}/approve` 또는 `POST /api/studio/submissions/{id}/reject`를 호출합니다. 승인 시 문서를 다시 확인하고 `/api/studio/assets/community/{filename}`에 공개한 뒤 카탈로그를 갱신합니다. 관리자 토큰은 브라우저 저장소에 기록하지 않습니다.

### 6.2 위키 문서 양방향 연동 (`wikiTitle`) & 케이스 외관 자동 추출
- **양방향 매핑 키 (`wikiTitle`)**: 모든 실물 3D 에셋(케이스/부품)은 SFFWiki 문서 제목(`wikiTitle`)을 1:1 매핑 키로 보유합니다.
  - 스튜디오 카탈로그 병합 시 라이브 SFFWiki DB 항목과 실물 GLB 에셋이 중복 없이 자동 통합됩니다.
  - `GET /api/studio/asset-by-page?title=<문서명>`으로 임의의 위키 문서에 연결된 3D 모델 정보를 O(1) 조회합니다.
- **케이스별 공식 출시 색상(`finishes[]`) & 고정 파츠(`fixedParts[]`) 자동 추출**:
  - 전역 공통 색상 팔레트 대신 **케이스별 실제 출시 색상만** 노출합니다.
  - SFFWiki 케이스 문서/필터 데이터에서 **1차 규칙 파싱 + 2차 경량 LLM 1회 분석(SQLite 캐싱)** 하이브리드 파이프라인으로 출시 색상·고정 파츠(예: FormD T1 측면 블랙 메쉬, 전면 원목 등)·기본 LED 정보를 JSON으로 추출·저장합니다.

### 6.3 위키 문서 스마트 자동 3D 턴테이블 임베드
- **경량 단일 부품 뷰어 (`?embed=part&title=<문서명>`)**: 스튜디오와 동일한 AgX 조명·Material Normalizer를 유지하면서 UI 없이 360° 턴테이블 + 실측 치수 + `[3D 빌드 스튜디오에서 조립해보기 ↗]` 링크만 제공
- **Zero-Egress & 데이터 보호 가드**:
  1. `IntersectionObserver`로 뷰포트 진입 시에만 R2에서 GLB 1개 로드, 화면 이탈 시 렌더 루프 정지(GPU 0%)
  2. 로딩 중 정적 WebP 프리뷰(~30KB) 선표시로 레이아웃 시프트 방지
  3. 브라우저 데이터 절약 모드(`navigator.connection.saveData`) 또는 모바일에서 **2.5MB 초과 대형 모델**인 경우에만 클릭 투 로드(`[3D 보기 · X.XMB]`)로 자동 전환

### 6.4 모델 추가 시 원커맨드 통합 동기화 (`npm run publish:models`)
로컬 또는 외부 AI 에이전트가 `prototypes/build-studio/public/models/<이름>.glb`(+ 선택 `public/previews/<이름>.webp`)를 생성하고 `sffwiki_seed.json`에 등록한 뒤에는 **반드시 통합 파이프라인 1회 실행**으로 Build Studio와 개별 위키 턴테이블을 동시에 반영합니다.

```bash
cd prototypes/build-studio
npm run sync:models        # 드라이런 감사 (GLB 검증 + pytest + Vitest + 빌드 + R2 diff)
npm run publish:models     # R2 증분 업로드 → 서버 배포 → MediaWiki:Common.js 확인 → 전 모델 라이브 E2E 검증
npm run verify:models:live # 운영 Build Studio · R2 · 개별 위키 asset-by-page 상태만 재검증
```

- **로컬/에이전트 추가 경로**: `npm run publish:models` 1회로 **R2 CDN(`models.sffwiki.org`) → Build Studio 카탈로그 → 개별 위키 문서 3D 턴테이블(`embed-loader.js` + `asset-by-page`)**이 일괄 동기화·검증됩니다.
- **웹 커뮤니티 업로드 경로**: `/build-studio/?mode=submit`으로 제출 후 관리자가 `POST /api/studio/submissions/{id}/approve` 승인 시, 재배포 없이 GLB와 프리뷰 이미지가 `/api/studio/assets/community/`에 즉시 공개되고 카탈로그·위키 턴테이블 캐시가 자동 무효화되어 실시간 반영됩니다.
