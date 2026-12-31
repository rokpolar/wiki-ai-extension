# SFFWiki 3D Build Studio — 커뮤니티 에셋 제작 표준 & 프롬프트 가이드

SFFWiki MCP(ChatGPT, Claude, Codex, Cursor 등 OAuth 2.1 지원 MCP 클라이언트 공통)는 승인된 SFFWiki 회원 전용이며 pending 계정은 Build Studio 웹 업로드(`/build-studio/?mode=submit`)로 검수 대기열에 제출합니다.

> **목적**: SFFWiki 기여자가 AI(GPT/Claude 등) 또는 Blender/CAD로 제작한 3D 부품, 케이스(`.glb`)를 업로드했을 때, **수동 좌표 보정 없이 자동 결착**되고 **누가 만든 부품이든 동일한 실사 스튜디오 톤**을 유지하도록 하기 위한 공식 표준입니다.

---

## 1. 좌표계, 단위, Export 기본 규약

| 항목 | 표준 규약 | 비고 |
|---|---|---|
| **파일 포맷** | `.glb` (glTF 2.0 Binary) | 단일 파일, 텍스처 내장 |
| **모델링 단위** | Blender 기준 `1m = 1000mm` (`mm` 단위 설계 후 m 스케일 Export) | glTF 1 unit = 1 meter |
| **축 변환** | Blender Z-Up → glTF Exporter 기본 `+Y Up` 활성화 | Three.js `(X, Y, Z)`에서 `+Z = 전면`, `+Y = 상단`, `-X = 창/GPU 측면` |
| **트랜스폼 적용** | Export 전 모든 오브젝트 `Apply Scale (1,1,1)` 필수 | 음수 스케일(`-1`) 금지 (법선/면 뒤집힘 유발) |
| **면 방향 (Winding)** | 모든 외부 면 노멀 바깥쪽(CCW) | 양면(`DoubleSide`) 남발 금지 |
| **압축 파이프라인** | 업로드/승인 시 `optimize-hardware.mjs` (Meshopt `-cc -kn -km -ke` + 무손실 WebP) 자동 적용 | 노드명, 재질명, `extras` 보존 |

---

## 2. 카테고리별 원점(Origin) & 필수 기준 Empty 규약

[asset_compat_rules.json](../prototypes/build-studio/backend/data/asset_compat_rules.json)이 브라우저와 서버가 함께 사용하는 규격 원본입니다. `GET /api/studio/spec-rules` 또는 **부품 호환성 규칙** 탭에서 확인할 수 있습니다. `requiredNodes`에 지정된 Empty 이름은 대소문자까지 일치해야 하며(`socket_mobo_*`는 `socket_mobo_itx` / `socket_mobo_matx` / `socket_mobo_atx` 중 1개 이상) 하나라도 빠지면 **FAIL - 제출 불가**입니다. `optionalNodes`는 생략할 수 있습니다.

Mechanical Datum Contract v2에서 부품 원점은 곧 `mate_primary`입니다. 장착은 그 원점(항등 회전, 단위 스케일)을 부모의 6-DoF `socket_*` 프레임에 일치시키는 한 번의 강체 결합이며, 치수나 별도의 장착 회전으로 위치를 보정하지 않습니다. 메인보드가 없으면 `socket_cooler_cpu` / `socket_dimm_*` / `socket_gpu_pcie` 기본 프레임을 쓰고, 보드 GLB에 같은 이름의 Empty가 있으면 그 포즈가 우선합니다. AIO는 모델의 `port_tube_*`를 우선 사용하고, 없는 쪽에만 기본 연결점을 만듭니다.

| 카테고리 | 원점 `(0, 0, 0)` = `mate_primary` | 성장, 방향 | 필수 Empty | `mountInterface` |
|---|---|---|---|---|
| **케이스 (`case`)** | 발바닥 접지면 중심 (`min Y = 0`) | 전면 `+Z`, 창/좌측 `-X`, 후면 `-Z` | `mate_primary`, 1개 이상 `socket_mobo_*`, 1개 이상 `socket_gpu_*` | `case.chassis.v1` |
| **메인보드 (`mobo`)** | 후면 I/O 스탠드오프 기준점 (PCB 밑면 `Y = 0`) | 부품면 `+Y`, 전면 `+X`, 확장 `+Z` | `mate_primary`, `socket_cooler_cpu`, `socket_dimm_1`, `socket_gpu_pcie` | `mobo.atx_family.v1` / `mobo.matx.v1` / `mobo.atx.v1` |
| **그래픽카드 (`gpu`)** | PCIe x16 골드핑거 삽입 기준점 | 브래킷 `-Z`, 길이 `+Z`, 카드 높이 `-X`, 두께 `-Y`, 백플레이트 `+Y` | `mate_primary` | `pcie.x16.v1` |
| **CPU 공랭 (`cooler`)** | 히트스프레더 접촉면 중심 (`Y = 0`) | 높이 `+Y`, 송풍 `-Z` | `mate_primary` | `cooler.cpu.v1` |
| **일체형 수냉 (`aio`)** | 콜드플레이트 밑면 중심 (`Y = 0`) | 높이 `+Y` | `mate_primary`, `port_tube_1`, `port_tube_2` | `cooler.cpu.v1` |
| **AIO 라디에이터 + 팬 (`aio_rad`)** | 라디에이터 장착 나사면 중심 (`Y = 0`) | 본체, 팬 `+Y`, 길이 `Z` | `mate_primary`, `port_rad_1`, `port_rad_2` (2 mm 이상 간격) | `rad.<120, 140, 240, 280, 360, 420>.v1` |
| **메모리 (`ram`)** | 모듈 1개의 골드핑거 하단 중심 (`Y = 0`) | 높이 `+Y` | `mate_primary` | `dimm.ddr5.v1` |
| **파워 (`psu`)** | AC 인렛 나사면 중심 (`Z = 0`) | 본체 `+Z`, 상단 `+Y`, 팬 그릴 `-Y` | `mate_primary` | `psu.sfx.v1` / `psu.atx.v1` / `psu.flex_atx.v1` / `psu.tfx.v1` |
| **시스템 팬 (`fan_top`, `fan_rear`)** | 장착 나사면 중심 (`Y = 0`) | 본체 `+Y` `0..27mm`, 배기 `+Y` | `mate_primary` | `fan.<80, 92, 120, 140, 180>.v1` |

카테고리별 허용 인터페이스와 옛 이름은 `prototypes/build-studio/backend/data/asset_compat_rules.json`의 `mountInterfaces`, `mountInterfaceAliases` 한 곳에서 관리하며 서버, 브라우저 검사와 정규화 스크립트가 함께 읽습니다. 옛 이름 `gpu.pcie.v1`, `ram.ddr5.v1`, `cooler.am5.v1`, `mobo.itx.v1`, `fan.91.v1`은 `mate_primary`에서 각각 현재 이름으로 인식합니다. 새 모델에는 위 표의 이름을 씁니다.

`mate_primary` extras는 `role: "mate"`, `mountInterface`, `assetSpecVersion: "2.0"` 이며, 케이스는 선택 값 `chassisLayout`(`"direct"` 또는 `"sandwich"`)을 더할 수 있습니다(아래 2.0.1 참고). `socket_*` / `port_*` 는 위치만이 아니라 회전을 가진 6-DoF Empty이며, extras에 `role`, `label`, `mountInterface`, `compatibleInterfaces`, `exclusiveGroup`, `extraTravel`(분해도, 미터), `followPartPrefix`, `spineFactor`를 둘 수 있습니다. 케이스는 최소 1개 이상의 GPU 소켓(`socket_gpu_*`, 아래 2.0 참고)이 필수이며, 선택 소켓으로 `socket_psu_sfx`, `socket_psu_atx`, 팬 소켓 `socket_fan_top_<n>` / `socket_fan_bottom_<n>` / `socket_fan_front_<n>` / `socket_fan_rear_<n>` / `socket_fan_side_<n>`(아래 2.1 참고), `socket_rad_top`을 둡니다. 메인보드 선택 노드는 `socket_dimm_2`, `port_atx24` 입니다. GPU 전원은 `port_12v2x6` 또는 `port_pcie8`, 파워 모듈러는 `port_atx24` / `port_gpu_pwr`, AIO 라디에이터는 `port_rad_1` / `port_rad_2`(`rad.240.v1`)입니다. **튜브, 라디에이터 본체는 워터블록 GLB에 넣지 않습니다.** 엔진이 포트를 동적 튜브로 잇습니다.

### 2.0 케이스 그래픽카드 장착 소켓(`socket_gpu_*`) 규약

케이스 모델링에서 그래픽카드 장착은 직결, 라이저, 수직, 역방향 여부와 무관하게 **슬롯 위치(PCIe 골드핑거 기준점)와 장착 방향(6-DoF 회전)**만 `socket_gpu_*` Empty로 정의합니다.
- **필수**: 모든 케이스 `.glb`에는 최소 1개의 `socket_gpu_*` Empty(`mountInterface: "pcie.x16.v1"`)가 있어야 합니다. GPU 로컬 축은 **브래킷(I/O) `-Z`, 길이 `+Z`, 카드 높이 `-X`, 팬/슈라우드 두께 `-Y`, 백플레이트 `+Y`**입니다.
- **복수 장착 위치**: 장착 위치가 2곳 이상이면 각 위치마다 `socket_gpu_pcie`, `socket_gpu_vertical`, `socket_gpu_2` 등 별도의 `socket_gpu_*` Empty를 두고 필요 시 `extras.label`(예: `"기본 수평"`, `"후면 라이저"`)을 적습니다. 엔진과 UI가 자동으로 위치 전환과 드래그 스냅을 제공합니다.

### 2.0.1 케이스 호환 정보 자동 생성

새로 올린 케이스의 호환 정보는 GLB `extras`와 SFFWiki `Case` 인포박스에서 자동으로 만듭니다. 제품별 코드는 추가하지 않습니다.

| 카탈로그 항목 | GLB에서 읽는 값 | 위키에서 더하는 값 |
|---|---|---|
| 레이아웃 | `mate_primary`의 `chassisLayout`: `"direct"` 또는 `"sandwich"` | 레이아웃을 분명히 적은 경우. 둘 다 없으면 `direct` |
| 파워 규격 | `socket_psu_*`의 `mountInterface`, `compatibleInterfaces`. 노드명보다 우선 | `파워서플라이 호환` 중 소켓 인터페이스가 맞는 규격(예: SFX 소켓의 SFX-L) |
| 메인보드 | `socket_mobo_itx` / `socket_mobo_matx` / `socket_mobo_atx` 노드명, `mobo.matx.v1` 등 | `메인보드 호환` |
| 팬 | 슬롯별 `sizes_mm`, 없으면 `fan.<size>.v1`, 둘 다 없으면 120 mm | |
| 라디에이터 | `socket_rad_*`, `socket_fan_*`의 `rad.<size>.v1`, `rad_support_mm` | `수냉` |
| 라디에이터 + 팬 두께 | `rad_max_stack_mm`. 한 구역에서는 가장 작은 값, 구역끼리는 가장 큰 값 | |
| GPU 최대 두께 | | `GPU 크기`의 두께 |

- **샌드위치 케이스는 `chassisLayout: "sandwich"`를 꼭 적으세요.** 소켓 위치만으로는 레이아웃을 추측하지 않습니다.
- MCP `generate_3d_model`과 `POST /render`에서는 `chassis_layout`에 `"direct"`나 `"sandwich"`를 넣으면 `mate_primary`에 기록됩니다.
- `create_model`처럼 `mate_primary`를 직접 만들 수 없으면 `socket_gpu_*` 등 소켓 마커의 `extras`에 `chassisLayout`을 적습니다. 소켓끼리 값이 다르면 무시합니다.
- `compatibleInterfaces`는 문자열 배열이 기본입니다. 배열을 넣을 수 없는 도구에서는 쉼표로 구분한 문자열도 호환 정보에 반영되지만, 3D 장착에는 배열만 쓰입니다.

### 2.1 케이스 팬, 라디에이터 소켓(`socket_fan_*`) 메타데이터 규약

케이스 `.glb` 안에 실물 팬 장착면 중심마다 `socket_fan_<zone>_<n>` Empty를 두고 `mountInterface: "fan.<size>.v1"`만 지정하면 됩니다(로컬 `+Y`가 케이스 안쪽). 다중 규격 팬을 지원할 때는 `sizes_mm`만 추가하면 엔진이 호환 인터페이스를 자동 인식하며, `default_dir`, `max_thickness_mm`, `rad_support_mm`는 필요할 때만 선택 지정합니다(`zone`은 노드명에서 자동 판별되므로 생략 가능).

**명명 규칙 (5개 존).** 팬 소켓 이름은 `socket_fan_<zone>_<n>` 형식이며 `<zone>`은 다음 다섯 개 중 하나입니다. `<n>`은 1부터 시작하는 슬롯 번호입니다. 엔진은 `^socket_fan_(top|bottom|front|rear|side)_` 패턴으로 존을 판별합니다.

| 존 | 소켓 이름 | 결착점 팝오버 동작 |
|---|---|---|
| 상단 | `socket_fan_top_<n>` | 슬롯별 팬, 방향, offset (`fanSlots`, 안전 범위 적용). AIO 장착 시 단독 팬 슬롯 비활성 |
| 후면 | `socket_fan_rear_<n>` | 슬롯별 팬, 방향, offset (`fanSlots`, 안전 범위 적용) |
| 하단 | `socket_fan_bottom_<n>` | 슬롯별 팬, 방향, offset (`fanSlots`, 안전 범위 적용), AIO와 무관 |
| 전면 | `socket_fan_front_<n>` | 슬롯별 팬, 방향, offset (`fanSlots`, 안전 범위 적용), AIO와 무관 |
| 측면 | `socket_fan_side_<n>` | 슬롯별 팬, 방향, offset (`fanSlots`, 안전 범위 적용), AIO와 무관 |

`직접 조작` 모드에서는 다섯 존 모두 장착된 팬을 슬롯 단위로 선택해 offset 슬라이드, `빼기`, 빈 슬롯으로 드래그 이동할 수 있습니다.

팬 장착 구역(소켓의 개수, 위치, 장착면)은 **케이스 모델링 단계에서 미리 정의**합니다. 사용자는 정의된 슬롯마다 팬을 넣거나 빼고, 흡기/배기 방향과 레일 위 offset만 바꿀 수 있습니다. 장착 구역을 새로 만들거나 옮길 수는 없습니다. 슬롯별 선택은 빌드의 `mountOptions.fanSlots[socketId] = { partId, direction, railOffsetMm }`에 저장됩니다. `partId: null`은 해당 슬롯만 비운다는 뜻입니다. 방향을 지정하지 않으면 상단, 후면 슬롯은 존 전역 방향을, 나머지 슬롯은 `intake`를 씁니다.

**레일 슬라이드 메타데이터 (선택).** 실물 케이스에 팬 슬라이드 레일(장공 브래킷)이 있으면 소켓 `extras`에 아래 세 값을 **모두** 지정하세요. 하나라도 빠지거나 숫자가 아니면 명시적 레일로 인식하지 않습니다.

| extras 키 | 형식 | 의미 |
|---|---|---|
| `rail_axis` | `[x, y, z]` | 슬라이드 방향. **케이스(부모) 공간 기준 단위 벡터**이며, 엔진이 다시 정규화합니다 |
| `rail_min_mm` | number | 저작 위치 기준 최소 이동량(mm, 보통 0 이하) |
| `rail_max_mm` | number | 저작 위치 기준 최대 이동량(mm, 보통 0 이상) |

**레일 자동 추론.** 명시적 레일이 없어도 같은 존, 같은 장착면(법선 차이 약 16° 이내, 면 간 거리 15mm 이내)에 **2칸 이상 일직선(선 이탈 20mm 이내)으로 나란히 놓인 브래킷**이면, 엔진이 배열 축과 범위를 자동으로 추론합니다. 이동 범위는 해당 열의 양 끝 소켓 사이로 제한됩니다. 명시적 레일이든 추론된 레일이든 엔진은 슬롯마다 offset 슬라이드를 따로 지원하고, 이웃 팬과 겹치지 않도록 범위를 `(내 팬 크기 + 이웃 팬 크기) / 2` 간격으로 자동 제한합니다. 이웃 팬 때문에 움직일 여유가 없으면 해당 슬롯의 offset은 현재 값에 고정됩니다. 따라서 여러 칸짜리 브래킷은 칸마다 소켓을 같은 평면, 같은 직선 위에 두는 것만으로 슬라이드가 지원됩니다. 실물 이동 범위가 열 양 끝과 다를 때만 `rail_*`를 명시하세요.

```python
empty = bpy.data.objects.new("socket_fan_top_1", None)
empty["label"] = "상단 팬 1"
empty["zone"] = "top"               # top | bottom | front | rear | side
empty["sizes_mm"] = [120, 140]      # 장착 가능 팬 직경
empty["max_thickness_mm"] = 25      # 슬림 전용이면 15
empty["default_dir"] = "exhaust"    # intake | exhaust
empty["follow_part"] = "S04"        # 분해도 시 따라갈 레일/패널
empty["rad_support_mm"] = 240       # 선택: 라디에이터 지원 시 120 | 140 | 240 | 280 | 360 | 420
empty["rad_max_stack_mm"] = 46      # 선택: 라디에이터 + 팬 총 허용 두께(mm)
empty["rail_axis"] = [0, 0, 1]      # 선택: 슬라이드 레일 방향(케이스 공간 단위 벡터)
empty["rail_min_mm"] = -25          # 선택: rail_axis 지정 시 함께 필수
empty["rail_max_mm"] = 25           # 선택: rail_axis 지정 시 함께 필수
```

### 2.2 설명서/공식 도면이 없을 때의 부품 장착 위치 결정 규칙

공식 CAD나 치수 매뉴얼이 없을 때는 임의 좌표를 추측하지 않고 [asset_compat_rules.json](../prototypes/build-studio/backend/data/asset_compat_rules.json)의 `modelingRules.noManualFallbackRules`를 따릅니다. MCP에서는 모델링 전 `get_3d_model_info(title, category=...)`로 해당 카테고리의 `specRules`(`originCheck` 포함)와 `modelingRules`(`standardSocketPoses` glTF Euler XYZ 회전표 + 폴백 규칙)를 조회할 수 있습니다.

1. **근거 우선순위**: ① 공식 매뉴얼·기계 도면 → ② 다각도 실물 사진 및 내부 조립 리뷰 사진(후면 I/O·PCIe 슬롯·측판 개방 컷) → ③ SFFWiki 인포박스 및 공식 스펙 한계치(외곽 `W×D×H`, 최대 GPU 길이/두께/슬롯, 최대 CPU 쿨러 높이, 지원 메인보드/파워/팬/라디에이터) → ④ 아래 PC 기구 표준 폴백 규칙.
2. **케이스(`case`)**:
   - **중심점**: 발바닥 접지면 `min Y = 0`, X·Z는 원점 대칭(`[-W/2..W/2, 0..H, -D/2..D/2]`).
   - **후면 컷아웃 앵커링**: 사진상 후면 I/O 쉴드(`158.75 × 44.45 mm`)와 PCIe 확장 슬롯(`20.32 mm` 피치) 위치에 맞춰 후면 내벽(`z ≈ -D/2 + 벽두께`)과 트레이 스탠드오프(`6~7 mm`) 기준으로 `socket_mobo_itx`와 `socket_gpu_*`를 고정합니다.
   - **직결(`direct`)**: `socket_gpu_pcie`를 독립 추정하지 않고 `socket_mobo_itx`에서 표준 ATX/ITX PCIe x16 오프셋(일반 좌측 창 보드 `[0, -90, 90]` 기준 `[bx - 8.64, by - 159, bz + 88.5] mm`, 회전 `[0, 0, 0]`)으로 직결합니다.
   - **샌드위치(`sandwich`)**: 스펙의 `최대 CPU 쿨러 높이 + 10 mm`(스탠드오프+PCB)와 `최대 GPU 두께 + 2~4 mm` 비율로 내폭을 나눠 스파인 X 위치를 결정하고, 반대면에 라이저 `socket_gpu_*`(팬 `+X` `[0, 0, 90]` 또는 `-X` `[0, 0, -90]`)를 후면 슬롯과 정렬합니다.
   - **파워(`socket_psu_*`)**: AC 인렛/연장선/브래킷 사진 위치를 우선하고, 불명확하면 직결형은 하단 후면(`[0, 0, 0]`) 또는 전면 상단 매달기, 샌드위치형은 보드 앞쪽 전면부(`z > mobo_front_z`)에 배치합니다.
   - **팬/라디에이터(`socket_fan_<zone>_<n>`)**: 장착면 내벽 안쪽 `1~3 mm`(`+Y` 내부 방향)에 배치하고, 같은 면의 다수 슬롯은 팬 직경(`80/92/120/140 mm`) 피치로 동일 평면 일직선 대칭 배치해 레일 자동 추론이 동작하도록 합니다.
   - **간섭 점검**: 모든 소켓이 케이스 외곽 내부에 있고 보드·최대 GPU·파워·팬이 서로 및 외벽과 `2~5 mm` 이상 여유를 갖는지 확인합니다.
3. **단품 부품**:
   - **메인보드(`mobo`)**: 후면 I/O 스탠드오프 원점 `(0, 0, 0)`을 유지하고, 도면이 없으면 표준 소켓 좌표(`socket_cooler_cpu [88, 9.64, 72]`, `socket_dimm_1/2 [137/145, 6.14, 74.5]`, `socket_gpu_pcie [88.5, 8.64, 159]`, `port_atx24 [162.4, 14.34, 39]`)를 사용합니다.
   - **GPU(`gpu`)**: 외곽 `L×H×T`만 있을 때 브래킷 `z = -87.5 mm`(`B850-I`의 `socket_gpu_pcie` 후면 거리 `88.5 mm`에서 케이스 후면판 약 `1 mm` 차감), 길이 `[-87.5, L - 87.5]`, 높이 `[-(H - 2.7), +2.7]`, 두께 `[-(T - 3.5), +3.5]`(`+Y` 백플레이트 3~4 mm, `-Y` 슈라우드/팬)로 배치합니다.
   - **쿨러/AIO/파워/RAM/팬**: 표의 원점(`Y=0` 또는 `Z=0`)에 접촉면·장착면을 고정하고 나머지 축은 대칭 배치합니다(AIO `port_tube_1/2` 위치 불명 시 우측/전면 `14 mm` 간격, 최소 `2 mm` 이상).

---

## 3. 표준 PBR 재질 팔레트 (비주얼 톤 통일)

서로 다른 기여자가 만든 모델이 같은 조명 아래에서 이질감 없이 어울리도록 **재질명 프리픽스**와 **물리 파라미터 범위**를 통일합니다. 엔진 로드 시 표준 프리픽스 재질에는 공통 미세 알루미늄 결, 환경 반사 계수가 자동 적용됩니다.

| 표준 재질명 프리픽스 | 용도 | 권장 Base Color | Metalness | Roughness | 비고 |
|---|---|---|---:|---:|---|
| `SFF_Case_Primary` | 케이스 메인 외장 바디 (색상 변경 반응) | 케이스 기본색 | `0.76 ~ 0.90` | `0.24 ~ 0.36` | 출시 색상(`finishes[]`) 선택 시 자동 변경 + 미세 아노다이징 결 적용 |
| `SFF_Case_Secondary` | 투톤 보조 외장 패널 (색상 변경 반응) | 보조색 | `0.76 ~ 0.90` | `0.26 ~ 0.38` | 투톤 마감 시 `secondaryHex` 반영 |
| `SFF_Case_Fixed_*` | **고정 색상 파츠** (T1 측면 블랙 메쉬, 원목 전면, 내부 섀시, 나사, 고무발) | 실물 고유색 | 실물 기준 | 실물 기준 | **색상 변경에 반응하지 않고 실물 그대로 고정** |
| `SFF_Part_Primary` | 부품(팬, CPU 쿨러, AIO, GPU, RAM, 파워 등) 주 색상 면 (색상 변경 반응, 선택) | 부품 기본색 | 실물 기준 | 실물 기준 | `mate_primary.extras.finishes` 또는 `PUT /models/{id}/finishes`로 색상 지정 |
| `SFF_Part_Secondary` / `SFF_Part_Accent` | 부품 보조·포인트 색상 면 (색상 변경 반응, 선택) | 보조색 / 포인트색 | 실물 기준 | 실물 기준 | `SFF_Part_Secondary`는 `secondaryHex`, `SFF_Part_Accent`는 `railHex` 반영 |
| `SFF_Part_Fixed_*` | **부품 고정 색상 면** | 실물 고유색 | 실물 기준 | 실물 기준 | **색상 변경에 반응하지 않음** |
| `SFF_Alu_Anodized_*` | CNC 알루미늄 프레임, 패널, 방열판 | `#1c2026` / `#c8cdd4` / `#8b9099` | `0.85 ~ 0.95` | `0.24 ~ 0.38` | 엔진 미세 브러시드 노멀 자동 부여 |
| `SFF_Steel_Powder_*` | 분체도장 강판, 내부 레일 | `#181a1e` / `#e8ebef` | `0.15 ~ 0.30` | `0.48 ~ 0.65` | 과도한 광택 금지 |
| `SFF_Heatsink_Fin_*` | 쿨러, GPU 알루미늄/니켈 핀 | `#b8bec7` / `#22252b` | `0.88 ~ 0.96` | `0.20 ~ 0.34` | |
| `SFF_Copper_Pipe` | 구리 히트파이프 | `#c77c52` | `0.95` | `0.22 ~ 0.30` | |
| `SFF_PCB_Matte` | 메인보드, GPU 기판 | `#16191f` | `0.05` | `0.55 ~ 0.72` | |
| `SFF_Plastic_Matte_*` | 팬 프레임, 슈라우드, 커넥터 | `#1b1d21` / `#4f3a2e` | `0.0` | `0.45 ~ 0.68` | |
| `SFF_Glass_Smoke` | 스모크 강화유리 | `#9fb4c4` | `0.0` | `0.05` | 투명도 `0.14~0.18`, 엔진 유리 재질로 자동 업그레이드 |
| `SFF_Perf_Mesh` | 타공 메쉬 패널 (색상 변경 가능) | 케이스 색상 | `0.6 ~ 0.85` | `0.35 ~ 0.50` | **실제 구멍 지오메트리 금지** — 2트라이 평면 + UV 타공 알파맵 사용 (고정색 메쉬는 `SFF_Case_Fixed_Mesh` 사용, 텍스처 규약은 3.2 참고) |
| `SFF_LED_Fixed_*` | **고정 단색 LED** (ROG 로고, RTX FE 로고, 전원 LED 등) | 출고 고유 발광색 | `0.0` | `0.20` | 출고 기본 색상 고정 보존 (`rgbEnabled` 토글 연동) |
| `SFF_LED_ARGB` / `SFF_LED_RGB_*` | 주소지정 RGB 디퓨저, 팬, 워터블록 | 발광색 지정 | `0.0` | `0.20` | 반드시 0이 아닌 `emissive` 지정 (엔진 RGB 토글 및 프로필 연동) |

### 3.1 엔진 Material Normalizer (재질 자동 정규화 레이어)
기여자, AI 툴 간 재질 편차를 제거하기 위해 `StudioEngine` 로드 시 모든 실물 GLB 재질에 아래 정규화를 자동 적용합니다.
1. **순수 검정 클램프**: Base Color가 `#14161a` 미만인 완전 검정은 AgX 톤매핑 하에서 입체감이 사라지므로 `#14161a` 이상으로 자동 보정
2. **환경 반사, 포그 통일**: 모든 하드웨어 재질 `fog = false`, 표준 `envMapIntensity` 정규화
3. **표준 프리픽스 강화**: `SFF_Alu_*` / `SFF_Case_Primary`에는 공통 미세 아노다이징 알루미늄 그레인(`aluGrain`) 자동 적용, `SFF_Case_Fixed_*`는 어떤 케이스 색상을 선택해도 고유 색상을 유지
4. **LED 계층 분리**: `SFF_LED_Fixed_*`는 제품 고유의 출고 단색 발광을 보존하고, `SFF_LED_ARGB` / `SFF_LED_RGB_*`는 스튜디오 RGB 토글, 프로필에 연동

### 3.2 타공 메쉬(`SFF_Perf_Mesh`) 텍스처 규약

케이스의 `SFF_Perf_Mesh`와 `SFF_Case_Fixed_Mesh*`는 Base Color 텍스처가 있는지에 따라 다르게 처리됩니다.

| GLB 상태 | 엔진 처리 |
|---|---|
| **텍스처 있음** | 텍스처의 알파(1 = 금속, 0 = 구멍), UV, 반복 설정을 그대로 사용합니다. 실물과 같은 타공 모양과 간격이 필요하면 이 방식을 쓰세요. |
| **텍스처 없음** | 엔진의 기본 타공을 적용합니다. 기본은 둥근 구멍이고, 재질명에 `Side`가 있으면 육각 구멍입니다. UV 1칸이 타일 1장(둥근 구멍 48 × 48 mm, 육각 구멍 36 × 36.4 mm)입니다. |

- 텍스처에는 **반드시 알파 채널**이 있어야 합니다. 알파가 없으면 구멍 없는 판으로 보입니다.
- 구멍 가장자리만 부드럽게 하고 나머지 알파는 0이나 1로 두세요. 멀리서는 알파 평균을 금속이 덮는 비율(1 − 개구율)로 사용하므로, 전체가 반투명한 텍스처는 비침 정도가 실물과 달라집니다.
- **4면 솔리드 테두리 여백 필수**: 타공 구멍을 패널 끝까지 꽉 채우지 말고 실물 사진에서 구멍 지름·엇갈림 피치와 상하좌우 솔리드 테두리 여백을 맞춰, 바깥 솔리드 프레임과 내부 `SFF_Perf_Mesh` 영역을 분리하거나 1:1 패널 알파 마스크에 정확한 여백을 구워 넣으세요.
- `alphaMode`는 `MASK`를 권장합니다. `BLEND`여도 엔진이 불투명 재질로 바꿔 깊이와 그림자를 처리합니다.
- MCP `generate_3d_model`과 `POST /render`는 형상에 `perf_pattern`(`hex`/`round`/`slot`)을 지정하면 이 규약에 맞는 텍스처와 실제 mm 간격의 UV를 만들어 줍니다. `perf_pitch_mm`은 구멍 중심 간격(1~50, 기본 4), `perf_open_ratio`는 개구율(0.05 초과 0.95 미만, `round`와 `slot`은 최대 0.9, 기본 0.32)입니다. 축에 맞는 평평한 판에 쓰고, 기울어진 판은 `rotation`으로 돌리세요. 휜 면이나 비스듬한 면에서는 구멍이 최대 1.4배(원기둥처럼 휜 면 기준) 늘어납니다.
- 색상 변경은 두 방식 모두 같습니다. `SFF_Perf_Mesh`는 케이스 색상을 따르고 `SFF_Case_Fixed_Mesh*`는 고정됩니다.

> **금지 사항**: `Roughness < 0.04` 완전 거울(유리 제외), `Base Color = #000000` 순수 검정(최소 `#14161a` 이상 권장 — AgX 하에서 디테일 유지), `Unlit` 재질 남용.

---

## 4. 폴리곤, 텍스처, 용량 예산

모든 카테고리의 원본 GLB 업로드 상한은 50 MiB다. 아래 압축 후 목표를 넘으면 경고가 표시된다.

| 카테고리 | 권장 삼각형 수 | 상한(초과 시 FAIL) | 압축 후 `.glb` 목표 | 내장 텍스처 |
|---|---:|---:|---:|---|
| **케이스** | 40,000 ~ 300,000 | 500,000 | ≤ 10 MiB | 최대 4096px (WebP/KTX2) |
| **그래픽카드 / 메인보드** | 30,000 ~ 160,000 | 300,000 | ≤ 8 MiB | 최대 4096px (실크스크린/라벨용) |
| **CPU 쿨러 / 파워 / AIO 블록** | 15,000 ~ 100,000 | 200,000 | ≤ 6 MiB | 최대 4096px |
| **AIO 라디에이터 + 팬** | 25,000 ~ 120,000 | 240,000 | ≤ 8 MiB | 최대 4096px |
| **RAM / 시스템 팬** | 5,000 ~ 60,000 | 120,000 | ≤ 6 MiB | 최대 4096px |

- 위키 치수와의 차이는 5mm까지 통과, 60mm까지 경고, 그보다 크면 FAIL이다. 실물 발, 후면 손나사, PCI 리테이닝 립, 탈착식 손잡이, 옵션 브래킷, 돌출 다이얼은 본체 스펙 안에 억지로 줄여 넣지 말고 실물 크기로 모델링한 뒤 노드 `extras.excludeFromBodyBounds = true`(선택)로 본체 치수 비교에서 뺄 수 있다.
- **필수 경량화 및 외관·CAD 품질 원칙**:
  - 케이스 타공판, PSU 벌집 그릴을 실제 3D 구멍으로 파지 말 것 (수십만 트라이 유발) → 4면 솔리드 여백을 맞춘 평면 + 알파/노멀맵 사용
  - 케이스 외장 패널은 평면 2mm 판 대신 안쪽 절곡 플랜지(보통 8~15mm 감쌈 깊이)와 0.5~1mm 섀도우 갭, 35~40° 엣지 스무딩으로 표현하고, I/O 스트립은 외장 컷아웃 뒤로 어두운 내부 섀시·오목한 포트·니켈/황동 하드웨어 포인트가 드러나게 구성
  - 타공 메쉬 너머로 보이는 내부 대형 실루엣(메인보드 백플레이트 컷아웃, PSU 크래들 타공, 상단 라디에이터 베이, 하단 통풍구, PCIe 슬롯 브래킷)은 살리되, 보이지 않는 내부 스냅 클립/나사산/PCB 핀은 과감히 생략
  - 공식 STEP/CAD 원본 변환 시에도 3D 타공은 2D 알파 마스크로 치환하고, 소형 고폴리곤 패스너(널링 손나사·필러)를 단순화하며, 누락(IEC 내부 핀·오디오 잭)·중복(2/3슬롯 라이저) 파트를 점검
  - 베벨(Bevel) 세그먼트는 1~2단으로 제한

---

## 5. 카테고리별 기본 AI 프롬프트 템플릿 (복붙용)

Web Plugin을 쓰지 않는 기여자는 Build Studio **3D 모델 올리기 → 표준 모델링 프롬프트** 탭에서 같은 규약의 프롬프트를 제품명, 치수와 함께 복사할 수 있습니다. 아래 템플릿은 Mechanical Datum Contract v2(`mate_primary`, `assetSpecVersion: "2.0"`, `mountInterface`, 6-DoF `socket_*` / `port_*`)와 같습니다. `[대괄호]`만 제품 값으로 바꿉니다.

### 5.1 공통 시스템 블록 (모든 카테고리 앞부분에 포함)

```text
너는 SFFWiki 3D Build Studio용 Blender 4.x Python 모델링 엔지니어다.
Web Plugin 없이 만드는 모델도 Mechanical Datum Contract v2를 따르면 수동 좌표 보정 없이 결착된다.
실제 다각도 사진과 스펙(mm)을 바탕으로 단순 박스 형태가 아닌 곡면, 베벨, 단차, 패널 이음새, 컷아웃, I/O, 고무발, 히트싱크/팬, 보이는 내부 구조까지 디테일을 최대한 정밀하게 살린 단일 build.py를 작성하고 .glb로 내보내라.

[좌표계 / Mechanical Datum Contract v2]
- assetSpecVersion: "2.0"
- 1 unit = 1m (mm × 0.001). +Y Up, +Z Front, -X Window/Left, -Z Rear. 오른손 좌표계.
- 외부 면 노멀은 CCW. Export 전 Apply Scale (1,1,1). 음수 스케일 금지.
- bpy.ops.export_scene.gltf(..., export_format='GLB', export_yup=True, export_extras=True, export_apply=True). 조명, 카메라 제외.
- mate_primary Empty는 로컬 원점 (0,0,0), 항등 회전, 단위 스케일이다.
- mate_primary extras: {"role":"mate","mountInterface":"[인터페이스]","assetSpecVersion":"2.0"}
- socket_* / port_* 는 6-DoF Empty(translation + quaternion)다. 장착은 mate_primary를 그 프레임에 일치시키는 한 번의 강체 결합이다.

[SFF_* PBR]
- 프리픽스: SFF_Case_Primary, SFF_Case_Secondary, SFF_Case_Fixed_*, SFF_Part_Primary, SFF_Part_Secondary, SFF_Part_Accent, SFF_Part_Fixed_*, SFF_Alu_Anodized_*, SFF_Steel_Powder_*, SFF_Heatsink_Fin_*, SFF_Copper_Pipe, SFF_PCB_Matte, SFF_Plastic_Matte_*, SFF_Glass_Smoke, SFF_Perf_Mesh, SFF_LED_Fixed_*, SFF_LED_ARGB, SFF_LED_RGB_*
- 순수 #000000 금지(최소 #14161a). Roughness >= 0.04 (SFF_Glass_Smoke 제외).
- SFF_Perf_Mesh 는 2트라이 평면 + 알파맵. 실제 구멍 지오메트리 금지.
- SFF_Case_Primary 는 케이스 색을 따른다. SFF_Case_Fixed_* 는 고정색이다.
- 멀티 컬러 부품은 SFF_Part_Primary / SFF_Part_Secondary / SFF_Part_Accent 가 각각 finishes 의 albedoHex / secondaryHex / railHex 를 따르고 SFF_Part_Fixed_* 는 고정색이다. 출시 색상은 mate_primary extras의 finishes 에 선언한다.
- SFF_LED_Fixed_* 는 출고 단색. SFF_LED_ARGB / SFF_LED_RGB_* 는 0이 아닌 emissive.

[검수]
- node scripts/ops/normalize-datum.mjs --audit
- Build Studio 브라우저 검증기에서 필수 Empty 누락, 음수 스케일은 FAIL.
```

### 5.2 그래픽카드(GPU) 프롬프트 템플릿

```text
[공통 필수 규약 포함]

[대상] 그래픽카드 gpu / 제품명 [예: ASUS ProArt RTX 4080 SUPER OC]
- 치수 W×D×H mm: [두께 × 길이 × 높이]
- mountInterface: "pcie.x16.v1"
- mate_primary = PCIe x16 골드핑거 삽입 기준점.
- 브래킷 -Z, 길이 +Z, 카드 높이 -X, 두께 -Y, 백플레이트 +Y.
- 필수 Empty: mate_primary. 선택 6-DoF 포트: port_12v2x6 또는 port_pcie8.
- 삼각형 상한 300000. GLB 목표 8388608 bytes. 텍스처 4096px.
```

### 5.3 SFF 케이스 프롬프트 템플릿

```text
[공통 필수 규약 포함]

[대상] 케이스 case / 제품명 [예: NCASE M2 Grater]
- 외곽 W×D×H mm: [166 × 366 × 259]
- mountInterface: "case.chassis.v1"
- mate_primary = 발바닥 접지면 중심, min Y = 0. 전면 +Z, 창/좌측 -X, 후면 -Z.
- 필수 Empty: mate_primary, socket_mobo_itx ("mobo.atx_family.v1", mATX·ATX 전용 케이스는 socket_mobo_matx "mobo.matx.v1" / socket_mobo_atx "mobo.atx.v1"), 1개 이상 socket_gpu_* ("pcie.x16.v1", 선택 label — 슬롯 위치와 장착 방향을 6-DoF로 지정하며 장착 위치가 여러 곳이면 모두 정의).
- 선택 6-DoF 소켓: socket_psu_sfx ("psu.sfx.v1"), socket_psu_atx ("psu.atx.v1"), socket_rad_top ("rad.240.v1"). 여러 규격을 받으면 compatibleInterfaces 배열에 모두 적는다.
- 샌드위치 구조는 mate_primary extras에 chassisLayout="sandwich"를 적는다 (일반 구조는 "direct").
- 선택 팬 소켓: 실물 장착 위치마다 socket_fan_<zone>_<n> (top|bottom|front|rear|side, 로컬 +Y는 케이스 안쪽, mountInterface "fan.<size>.v1"). 다중 크기 지원 시 sizes_mm만 추가하면 자동 인식. default_dir, max_thickness_mm, rad_support_mm, 레일(rail_axis / rail_min_mm / rail_max_mm)은 필요 시 선택.
- 분해도, 패널 개폐: 모든 케이스 메시는 하나의 그룹에 속하며, 좌우 측판은 서로 다른 part의 독립 그룹으로 분리한다(일체형 외피만 shell +Y part 4, rear -Z part 5). 각 그룹 extras에 label, 고유 양의 정수 part, panelRole(left -X | right +X | front +Z | rear -Z | top +Y | bottom -Y | fixed [0,0,0] | internal), travelSpace="gltf", travel(mm, 외향 단일 축 >1..5000) 지정. 타공은 SFF_Perf_Mesh 2트라이 평면.
- 삼각형 상한 500000. GLB 목표 10485760 bytes.
```

### 5.4 쿨러, 파워, 메모리, 팬, 메인보드 프롬프트 템플릿

```text
[공통 필수 규약 포함]

[CPU 공랭 cooler]
- mountInterface: "cooler.cpu.v1"
- mate_primary = 히트스프레더 접촉면 중심 (Y=0). 높이 +Y, 송풍 -Z.
- 필수 Empty: mate_primary. 삼각형 상한 200000.

[파워 psu]
- mountInterface: "psu.sfx.v1" | "psu.atx.v1" | "psu.flex_atx.v1" | "psu.tfx.v1" 중 실물 폼팩터 하나.
- mate_primary = AC 인렛 나사면 중심 (Z=0). 본체 +Z, 상단 +Y, 팬 그릴 -Y.
- 선택 6-DoF 포트: port_atx24, port_gpu_pwr. 삼각형 상한 200000.

[메모리 ram]
- mountInterface: "dimm.ddr5.v1"
- GLB는 모듈 1개. mate_primary = 골드핑거 하단 중심 (Y=0), 높이 +Y.
- 필수 Empty: mate_primary. 삼각형 상한 120000.

[시스템 팬 fan_top / fan_rear]
- mountInterface: "fan.120.v1"
- mate_primary = 장착 나사면 중심 (Y=0). 본체 +Y 0..27mm, 배기 +Y.
- 필수 Empty: mate_primary. 삼각형 상한 120000.

[메인보드 mobo]
- mountInterface: "mobo.atx_family.v1"
- mate_primary = 후면 I/O 스탠드오프 기준점 (PCB 밑면 Y=0). 부품면 +Y, 전면 +X, 확장 +Z.
- 필수 6-DoF 소켓: socket_cooler_cpu ("cooler.cpu.v1"), socket_dimm_1 ("dimm.ddr5.v1"), socket_gpu_pcie ("pcie.x16.v1").
- 선택: socket_dimm_2, port_atx24. 삼각형 상한 300000.
```

### 5.5 일체형 수냉(AIO) 워터블록 프롬프트 템플릿

```text
[공통 필수 규약 포함]

[대상] AIO 워터블록 aio / 제품명 [예: Cooler Master MasterLiquid 240 Atmos]
- mountInterface: "cooler.cpu.v1"
- mate_primary = 콜드플레이트 밑면 중심 (Y=0), 높이 +Y.
- 워터블록만 모델링한다. 라디에이터, 팬, 튜브는 넣지 않는다.
- 필수 6-DoF 포트: port_tube_1, port_tube_2 (간격 2mm 이상).
- 선택: port_rad_1, port_rad_2 (라디에이터 mountInterface "rad.240.v1").
- RGB는 SFF_LED_ARGB 또는 SFF_LED_RGB_* 와 0이 아닌 emissive.
- 삼각형 상한 200000. GLB 목표 6291456 bytes.
```

---

## 6. 커뮤니티 모델 업로드 및 위키 연동

### 6.1 업로드 권한, 2가지 업로드 경로, 자동 변환, 위키 문서 자동 생성

> **업로드 권한 체계 (웹 Build Studio + MCP 클라이언트 공통)**:
> - **비로그인 (브라우저)**: `.glb` 파일만 **검수 대기열(`pending`)로 웹 제출 가능** (관리자 승인 후 공개, 즉시 게시 불가). 접속 IP당 시간당 10건, 하루 20건(초과 시 `HTTP 429 anon_upload_rate_limited` + `Retry-After`), 대기열 전체의 비로그인 제출이 100건이면 `HTTP 429 anon_queue_full`입니다. CSRF 검사는 그대로 적용되고, 입력한 작성자 이름은 미인증 표시명(`verifiedAuthor=false`, `wikiUserId=null`)으로만 기록되어 소유권을 주지 않습니다. 파일 변환(`/convert`), 서버 검수(`/validate`), 초안(`draft=true`), 내 제출 목록, 개인 API 토큰, SFFWiki MCP는 계속 로그인이 필요합니다(`HTTP 401 login_required`, `loginUrl`/`signupUrl` 반환). `STUDIO_ALLOW_ANON_SUBMISSIONS=false`로 끄면 비로그인 업로드도 `401 login_required`입니다.
> - **`pending` 계정** (가입 완료, DCinside `upza` 갤러리 승인 대기): **검수 대기열(`pending`) 제출만 허용** (관리자 승인 후 공개). 아직 SFFWiki 문서가 없는 제품도 `wikiPageMissing=true`로 접수 가능.
> - **승인된 일반 회원** (`pending` 해제, 미차단): **즉시 게시 허용** (데이텀 v2 검증 통과 시 자동 Meshopt 압축, 프리뷰 생성, R2 승격, 카탈로그 즉시 반영). 대상 SFFWiki 일반 문서가 없으면 **본인 MediaWiki 세션으로 `createonly=1` 최소 초안 문서를 자동 생성**한 뒤 게시합니다.
> - **수정 보호 정책**: 승인 회원의 즉시 게시는 **신규 모델과 본인이 올린 모델의 수정**에만 적용됩니다. 공식 시드 모델이나 다른 회원의 모델을 수정하면 관리자 검수 대기열(`pending`)을 거칩니다.
> - **개인 API 토큰(PAT) / 공식 CLI / Blender 애드온**: 브라우저 없이 `Authorization: Bearer sff_pat_...`로 검수, 변환, 초안 업로드, 게시할 수 있습니다. 발급과 사용법은 [Build Studio API 가이드](build-studio-api-guide.md)를 참고하세요.
> - **차단(`blocked`) 계정**: `HTTP 403 account_blocked`. 위키 세션 확인 장애 시 fail-closed `HTTP 503 auth_unavailable`.
> - 인증된 업로드는 클라이언트가 보낸 `author`를 무시하고 위키 계정명(`author`), `verifiedAuthor=true`, `wikiUserId`를 서버가 기록합니다. 빌드 저장/공유(`POST /api/studio/builds`)는 계속 익명으로 사용할 수 있습니다.
>
> - **로그인 상태 확인** — `GET /api/studio/me`는 브라우저의 SFFWiki 세션 쿠키로 `{ authenticated, username, userId, groups, canUpload, canPublishImmediately, canConvert, anonymousUploadAllowed, anonHourlyLimit, anonDailyLimit, pending, blocked, reason, authRequired, authUnavailable, loginUrl, signupUrl }`을 돌려줍니다(`Cache-Control: no-store`, 미로그인도 HTTP 200). 비로그인 제출이 켜져 있으면 미로그인 응답은 `canUpload=true`, `canPublishImmediately=false`, `canConvert=false`, `reason=null`이며, Build Studio는 로그인 링크와 함께 `.glb` 검수 제출 안내, 제한 횟수를 표시하고 비-`.glb` 파일은 변환 요청 없이 로그인을 안내합니다.
> - **CSRF 방어** — 쿠키 인증 POST(`/api/studio/submissions`, `/api/studio/convert`)는 `Origin`(없으면 `Referer`)이 허용 출처와 일치하고 `X-Studio-Client: web`(또는 `X-Requested-With`) 헤더가 있어야 합니다. 아니면 403 `csrf_failed`입니다.
> - **2가지 업로드 경로 × 신규/기존 모델 수정**:
>   1. **SFFWiki MCP (ChatGPT, Claude, Codex, Cursor 등 공통)**: 승인된 일반 회원도 `get_3d_model_info` → `generate_3d_model` → `register_3d_model` 또는 `create_model_upload_session`(로컬 Blender `.glb`/`.blend` 직접 업로드)으로 신규 생성·수정(`submission_type="new"|"update"`)과 즉시 게시(`publish=true`)가 가능합니다(렌더 레이트 리밋 `STUDIO_RENDER_RATE_LIMIT_PER_MIN`, `job_id` 소유자 검증, `X-Studio-Service-Token` + `X-Studio-On-Behalf-Of` 사용).
>   2. **로컬 AI 코딩 에이전트 프롬프트 + 웹 직접 업로드**: **3D 모델 올리기**에서 `[신규 모델 제출]` / `[기존 모델 수정]`을 고르면 선택한 제품, 치수와 설명서 부재 시 폴백 규칙이 독립 실행용 표준 프롬프트(`buildModelingPrompt`)에 자동 반영됩니다. 수정 모드에서는 현재 모델 프리뷰, 치수, 현재 `.glb` 다운로드 링크를 제공합니다.
> - **비-`.glb` 모델링 파일 자동 변환 (`POST /api/studio/convert`)**: `.blend`, `.fbx`, `.obj`, `.stl`, `.ply`, `.gltf` 파일을 올리면 격리된 오프라인 Blender 워커(`studio_renderer`, `network_mode: none`, `read_only: true`, `--factory-startup --disable-autoexec`)가 `.glb`로 자동 변환한 뒤 브라우저 데이텀 v2 검수, 장착 프리뷰로 연결합니다. 메시 전용 포맷(`.obj`/`.stl`/`.ply`)에는 원점 `mate_primary`를 자동 보완하며, 소켓이 필요한 `case`/`mobo`/`aio`는 `.glb`/`.blend`/`.fbx` 사용을 권장합니다.
> - **설정** — `STUDIO_REQUIRE_AUTH`(기본 `true`), `STUDIO_ALLOW_ANON_SUBMISSIONS`(기본 `true`), `STUDIO_ANON_UPLOAD_RATE_LIMIT_PER_HOUR`(기본 `10`), `STUDIO_ANON_UPLOAD_RATE_LIMIT_PER_DAY`(기본 `20`), `STUDIO_ANON_MAX_PENDING_TOTAL`(기본 `100`), `SFFWIKI_AUTH_API_URL`(공개 HTTPS 기본), `SFFWIKI_SITE_URL`(기본 `https://sffwiki.org`), `STUDIO_SERVICE_TOKEN`, `STUDIO_RENDER_RATE_LIMIT_PER_MIN`(기본 `6`), `STUDIO_MAX_CONVERT_BYTES`(기본 `30 MiB`).

1. **작업 유형 & 대상 선택** — `/build-studio/?mode=submit` 또는 **3D 모델 올리기**에서 `[신규 모델 제출]` 또는 `[기존 모델 수정]`을 선택하고 카테고리와 제품 문서를 지정합니다. 신규 모드에서 아직 위키 문서가 없어도 승인 회원은 업로드 시 최소 초안 문서가 자동 생성됩니다.
2. **모델 제작, 자동 변환, 검수** — 방법 1(MCP 요청 문구 복사)로 연결된 MCP 클라이언트(ChatGPT, Claude, Codex, Cursor 등)에서 바로 생성/게시하거나, 방법 2(표준 프롬프트 복사)로 제작한 `.glb` 또는 `.blend`/`.fbx`/`.obj`/`.stl`/`.ply`/`.gltf` 파일을 올립니다. 비-`.glb` 파일은 `POST /api/studio/convert`로 자동 변환되며, 브라우저 검증기가 문서 치수 오차(≤5mm PASS, ≤60mm WARN, >60mm FAIL), 원점/소켓, 음수 스케일을 검사합니다.
3. **제출 / 즉시 게시** — PASS 또는 WARN 파일만 `POST /api/studio/submissions`로 전송합니다(`file`, `category`, `wikiTitle`, `submissionType`, `license` 등). 승인된 회원은 검증 통과 + 문서 존재/자동 생성 후 즉시 게시(`status="approved"`)되어 카탈로그 캐시가 즉시 갱신되며, `pending` 회원과 비로그인 브라우저(`.glb`만)는 검수 대기열(`status="pending"`)에 등록됩니다.
4. **검수 및 현황** — **제출 현황**(`GET /api/studio/submissions`)에는 `[신규]`/`[기존 모델 수정]`, `[MCP]`/`[직접 업로드]`/`[API 토큰]`, `[문서 미생성]` 배지가 표시됩니다. 관리자는 `X-Studio-Admin-Token`으로 `pending` 제출물을 승인/반려하며, 승인 시 카탈로그와 위키 턴테이블 캐시가 즉시 무효화됩니다.

### 6.2 위키 문서 양방향 연동 (`wikiTitle`) & 케이스 외관 자동 추출
- **양방향 매핑 키 (`wikiTitle`)**: 모든 실물 3D 에셋(케이스/부품)은 SFFWiki 문서 제목(`wikiTitle`)을 1:1 매핑 키로 보유합니다.
  - 스튜디오 카탈로그 병합 시 라이브 SFFWiki DB 항목과 실물 GLB 에셋이 중복 없이 자동 통합됩니다.
  - `GET /api/studio/asset-by-page?title=<문서명>`으로 임의의 위키 문서에 연결된 3D 모델 정보를 O(1) 조회합니다.
- **케이스별 공식 출시 색상(`finishes[]`) & 고정 파츠(`fixedParts[]`) 자동 추출**:
  - 전역 공통 색상 팔레트 대신 **케이스별 실제 출시 색상만** 노출합니다.
  - SFFWiki 케이스 문서/필터 데이터에서 **1차 규칙 파싱 + 2차 경량 LLM 1회 분석(SQLite 캐싱)** 하이브리드 파이프라인으로 출시 색상, 고정 파츠(예: FormD T1 측면 블랙 메쉬, 전면 원목 등), 기본 LED 정보를 JSON으로 추출, 저장합니다.

### 6.3 위키 문서 스마트 자동 3D 턴테이블 임베드
- **경량 단일 부품 뷰어 (`?embed=part&title=<문서명>`)**: 스튜디오와 동일한 AgX 조명, Material Normalizer를 유지하면서 UI 없이 360° 턴테이블 + 실측 치수 + `[3D 빌드 스튜디오에서 조립해보기 ↗]` 링크만 제공
- **Zero-Egress & 데이터 보호 가드**:
  1. `IntersectionObserver`로 뷰포트 진입 시에만 R2에서 GLB 1개 로드, 화면 이탈 시 렌더 루프 정지(GPU 0%)
  2. 로딩 중 정적 WebP 프리뷰(~30KB) 선표시로 레이아웃 시프트 방지
  3. 브라우저 데이터 절약 모드(`navigator.connection.saveData`) 또는 모바일에서 **2.5MB 초과 대형 모델**인 경우에만 클릭 투 로드(`[3D 보기 / X.XMB]`)로 자동 전환

### 6.4 모델 추가 시 원커맨드 통합 동기화 (`npm run publish:models`)
로컬 또는 외부 AI 에이전트가 `prototypes/build-studio/public/models/<이름>.glb`(+ 선택 `public/previews/<이름>.webp`)를 생성하고 `sffwiki_seed.json`에 등록한 뒤에는 **반드시 통합 파이프라인 1회 실행**으로 Build Studio와 개별 위키 턴테이블을 동시에 반영합니다.

```bash
cd prototypes/build-studio
npm run sync:models        # 드라이런 감사 (GLB 검증 + pytest + Vitest + 빌드)
npm run publish:models     # MediaWiki:Common.js 확인 → (`-- --release vN` 또는 R2_RELEASE 지정 시에만 R2 업로드) → 서버 배포 → 전 모델 라이브 E2E 검증
npm run verify:models:live # 운영 카탈로그, 모델 URL(릴리스 지정 시 R2) 응답, 개별 위키 asset-by-page 상태만 재검증
```

- **로컬/에이전트 추가 경로**: `npm run publish:models` 1회로 **Build Studio 모델·카탈로그 → 개별 위키 문서 3D 턴테이블(`embed-loader.js` + `asset-by-page`)**이 일괄 동기화/검증됩니다.
- **웹 커뮤니티 업로드 경로**: `/build-studio/?mode=submit`으로 제출 후 관리자가 `POST /api/studio/submissions/{id}/approve` 승인 시, 재배포 없이 GLB와 프리뷰 이미지가 `/api/studio/assets/community/`에 즉시 공개되고 카탈로그, 위키 턴테이블 캐시가 자동 무효화되어 실시간 반영됩니다.
