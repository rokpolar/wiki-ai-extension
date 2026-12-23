# 사용자 커스텀 방·책상 배경 배치 — 사전 기획 & 실전 프로토타입 기록

> 작성일: 2026-12-22  
> 상태: **보류 ([03-ideas.md](03-ideas.md) 편입)** — 사전 기획 및 실제 방 사진 기반 Blender 프로토타입 검증 완료. 추후 착수 시 이 문서를 기준점으로 재개합니다.

---

## 1. 확정된 요구사항 & 정책

| 항목 | 확정 내용 |
|---|---|
| **구현 범위** | **Tier 2 데스크 디오라마** (책상·주변기기·조명 + 주벽면/코너벽/걸레받이/바닥/주변 큰 가구; 카메라 뒤편·천장 제외) |
| **실측 보정 입력** | **책상 크기(`W×D mm`) 또는 스케일 기준 물체 1개**(모니터 크기/키보드 배열 등) 중 하나 이상 입력 |
| **케이스 배치** | **자유 배치**: 책상 상판(`Y = 0`) XZ 이동 + Y 회전 기본 + 방 안 임의 수평면(바닥·선반 등) 클릭 안착, **소품과 겹치기 자유 허용** |
| **조명 연동** | 사진에서 방 조명 톤·주 광원 방향 자동 추론(`room_meta`) + 실내 조명 기구(`ROOM_Light_Accent_*`) 토글 연동 |
| **지원 포맷 (커스텀 경로)** | `.glb` 직접 업로드 + `.blend` 서버 변환(`POST /api/studio/convert` 기존 격리 Blender 워커 확장) |
| **텍스처 원칙** | 절차적 PBR + 코드 생성 텍스처 위주(실사 사진 크롭 임베드 배제 → 프라이버시 보호 & 경량화) |
| **권한 · 트래픽 · 공유** | - **로컬 전용 (IndexedDB)**: 비로그인 포함 누구나 즉시 사용 (**서버 트래픽 0 B**)<br>- **링크 공유 (`?build=<id>`, 언리스트 전용)**: **승인된 일반 회원**만 R2 업로드 허용 (R2 직서빙, OCI 송신 0 B)<br>- **용량 상한**: 초기 넉넉하게 설정(로컬 소프트 경고 `50MB / 500k tris`, `.blend` 변환 `80 MiB`, R2 최적화 후 `20 MiB` — env로 조정 가능) |

---

## 2. `Room Datum Contract v1` 규약 초안

기존 부품 규격([../sffwiki-3d-asset-spec.md](../sffwiki-3d-asset-spec.md))과 동일한 좌표계(`1 unit = 1m`, `+Y Up`, `+Z Front`, `Apply Scale (1,1,1)`, 음수 스케일 금지, CCW 노멀)를 사용합니다.

- **기준면**: 메인 책상 상판 윗면 = **`glTF Y = 0`** (`Blender Z = 0`)
- **권장 Empty**:
  - `socket_case_slot` (선택 `socket_case_slot_2` 등): 초기 SFF 안착 중심점(`Y = 0`, `+Z` = 케이스 전면 방향)
  - `room_meta` (`extras`): `assetSpecVersion: "room.v1"`, `detailProfile: "clean-studio-diorama"`, `recommendedPreset`, `colorTempK`, `keyLightDir`, `envIntensity`, `deskWidthMm`, `deskDepthMm`, `deskHeightMm`, `scaleAnchor`
- **자동 카메라 가림 방지 (`WallGuard`)**: `wall_back`, `wall_left`, `wall_right`, `wall_front`, `ceiling` 그룹 바운딩 박스에서 임계값 자동 생성([studioRooms.ts](../../prototypes/build-studio/src/engine/rendering/studioRooms.ts) 방식)
- **방 전용 재질 프리픽스 (`ROOM_*`)**: `ROOM_Desk_Top`, `ROOM_Desk_Mat`, `ROOM_Wall_*`, `ROOM_Floor_*`, `ROOM_Wood_*`, `ROOM_Metal_*`, `ROOM_Plastic_*`, `ROOM_Screen_Emissive`, `ROOM_Light_Accent_*` (엔진 조명 토글 연동)
- **Clean Studio Diorama 디테일 컷오프 기준**:
  - **정밀 유지 (필수)**: 벽 코너/단차/걸레받이·바닥 · 책상 · 모니터+암 · 스피커+스탠드 · 노트북+스탠드 · 데스크매트·키보드·마우스 · 주변 큰 가구 · **조명 기구**
  - **단순 실루엣**: 중형 수납·정리물(파일꽂이·책 뭉치·선반 위 큰 박스/케이스 매스)
  - **자동 생략**: 10cm 미만 소품·생활 잡동사니(양말·슬리퍼·리모컨·포스트잇·코스터·케이블 다발·펜·파우치·티슈박스 등)

---

## 3. 실전 프로토타입 검증 결과 & 핵심 교훈 (2026-12-21~22)

실제 방 사진 2장(`1800mm` 책상 + `34"` 울트라와이드 모니터)으로 Blender 5.3.1 Python 프로토타입을 v1 → v4까지 반복 제작·검증(`Terra.glb`, `T1.glb` 실제 1:1 배치 렌더 포함)하며 다음 기술적 사실과 구조적 한계를 확인했습니다.

### 확인된 장점 & 기술 노하우
1. **실측 1:1 비율 신뢰도**: 책상 가로(`1800mm`) + 모니터(`34"`) 2개만 있어도 실제 `Terra.glb`/`T1.glb` 배치 시 체감 크기가 매우 정확하게 맞음.
2. **경량화 달성**: Clean Studio Diorama(v4) 적용 시 방 전체 **`178` 오브젝트 / `20,718 tris` / 무압축 `.glb` `1.88 MB`**(Meshopt+WebP 시 ~0.5 MB).
3. **Blender 5.x glTF 텍스처 패킹 함정**: 절차적 셰이더 노드는 glTF에 익스포트되지 않으며, `numpy` 이미지 버퍼 패킹 시 반드시 **`colorspace_settings.name` 선지정 → `np.ascontiguousarray` → `foreach_set` → `img.update()` → `img.pack()`** 순서를 지켜야 텍스처가 검게 깨지지 않음.
4. **Blender Z-Up 회전 부호 함정**: `-Y` 정면 기준 **`+rotZ` = 좌측 물체를 중앙으로 안쪽 회전**, **`-rotZ` = 우측 물체를 중앙으로 안쪽 회전**.
5. **사진 그대로 재현 원칙**: 임의 재배치·창작 금지 + 원본 사진과 동일 시점 렌더 대조가 필수.

### 발견된 구조적 한계 (보류 및 방향 재검토 사유)
1. **2D 사진 → 3D 회전각 원샷 오차**: 노트북·스피커 등의 미세 요각(±5~15°)을 사진만으로 원샷 완벽 일치시키기는 어려우며, 각도가 조금만 틀어져도 눈에 크게 거슬림.
2. **Build Studio와의 디테일 퀄리티 갭**:
   - 현재 Build Studio 기본 주변기기([Odyssey-OLED-G8-32.glb](../../prototypes/build-studio/public/models/Odyssey-OLED-G8-32.glb) `12,434 tris`, [Razer-Huntsman-V3-HE-TKL.glb](../../prototypes/build-studio/public/models/Razer-Huntsman-V3-HE-TKL.glb) `22,442 tris`) 대비, 원샷 스크립트 1개로 만든 방 전체(`20,718 tris`)는 **키보드 1개보다 폴리곤이 적어** 고퀄 SFF 케이스 옆에서 배경만 뭉툭해 보임.
   - 원샷 단일 스크립트로 방 전체 + 주변기기 전부를 Build Studio CAD급(개당 1~2만 트라이)으로 뽑는 것은 현실적이지 않음.

---

## 4. 추후 재개 시 검토할 3개 구현 경로

1. **경로 1 (1순위 유력) — 하이브리드 "내 방 빌더" (AI 레이아웃 JSON + 공용 고퀄 에셋 라이브러리)**
   - [environmentController.ts](../../prototypes/build-studio/src/engine/rendering/environmentController.ts)의 기존 데스크 주변기기 로드 구조를 확장.
   - **방 쉘(벽 색·코너/단차·바닥·책상 크기/색상/다리·조명)**은 깔끔한 파라메트릭/경량 쉘로 생성하고, **모니터·스피커·노트북·키보드·마우스·플로어램프·선반**은 Build Studio 공용 고퀄 3D 에셋 라이브러리(10k~20k tris급)로 배치.
   - 사용자는 사진 + 실측을 외부 AI에 넣어 **`room_layout.json`**만 원샷 생성 → Build Studio에 붙여넣고 웹에서 어색한 기기 각도·위치만 2초 만에 미세 보정.
   - **기대 효과**: Build Studio와 100% 동일한 CAD 디테일, 각도 오차 즉시 수정, Blender 미설치 유저도 사용 가능, 공유 시 JSON 수 KB + CDN 공용 에셋 캐시로 트래픽 최소화.
2. **경로 2 (파워유저 옵션) — 커스텀 `.glb`/`.blend` 방 업로드 (`Room Datum Contract v1`)**
   - 직접 Blender로 고퀄리티 제작한 커스텀 방/가구 업로드 지원(로컬 IndexedDB + 승인 회원 전용 R2 링크 공유).
3. **경로 3 (저우선 장기 아이디어) — LiDAR 스캔 기반 방 배치**
   - iPhone LiDAR(Polycam/Scaniverse 등) `.glb`를 불러와 브라우저에서 안착면·기준 치수 보정.

---

## 5. 기존 Build Studio 엔진/백엔드 연동 설계 메모 (재개 시 참고)

- **프론트엔드**: `customRoomBuilder.ts`(GLB → `StudioRoomHandle` 래핑, `wall_*` → `WallGuard`, `ROOM_Light_Accent_*` 연동), `EnvironmentController` 자유 배치(XZ 드래그 + Y 회전 + 수평면 법선 `n.y >= 0.85` 클릭 안착 + 케이스 추종 그림자), 분해도/다중 비교 시 방 자동 숨김, `customRoomStorage.ts`(IndexedDB).
- **백엔드**: `POST /api/studio/convert` 방 모드(`kind=room`), `POST /api/studio/rooms`(승인 일반 회원 전용, Meshopt+WebP 최적화 후 R2 `rooms/<sha256>.glb` 직서빙), `SavedBuildPayload`에 `customRoom` 선택 필드 추가 + 모바일 클릭 투 로드 가드.
