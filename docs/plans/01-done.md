# 1. 이미 진행한 내용

> 최종 정리: 2026-12-16  
> 구현·검증 및 운영 반영이 완료된 현재 프로젝트 기준선입니다.

---

## A. SFFWiki Build Studio (3D 조립 시뮬레이터)

### 1) 3D 엔진 · 멀티 케이스 · 위키 연동
- **실시간 PBR 3D 엔진 (`prototypes/build-studio/src/engine/`)**: React 19 + TypeScript + Three.js (`StudioEngine`), AgX 톤매핑, 50mm 기본 렌즈, 온디맨드 렌더링, 분해도(Exploded View), 측판 슬라이드 개폐
- **케이스 4종 운영 반영**:
  - `LAOPENG LP-P8` (다이렉트)
  - `FormD T1 V2.1` (샌드위치, 2.0~3.25슬롯 동적 스파인)
  - `NCASE M2 Round` (클래식, 전면/측면 SFX·ATX 독립 브래킷·다단 팬 레일·mATX/수직 GPU 소켓 지원)
  - `DAN A4-H2O` (11L 샌드위치, 상단 240mm AIO·3슬롯 GPU 지원)
- **실물 3D GLB 39종(시드 35종 + 독립 어댑터 2종 + AIO 라디에이터 2종) 및 100% 정적 WebP 턴테이블 프리뷰 운영 반영 (`releases/v6`)**:
  - 케이스 4종 (`LP-P8`, `T1`, `M2-Round`, `Dan-A4-H2O`)
  - 메인보드 3종 (`ASUS ROG STRIX B850-I`, `MATX-B850M`, `ATX-X870E`) + 분해도용 소켓 규격 대표 CPU 모델링 (`AM5` 노치 IHS / `LGA1700`·`LGA1851`, `buildSocketCpuMount`)
  - RAM 4종 (`Trident Z5 RGB`, `Trident Z5 Royal Silver`, `T-CREATE EXPERT Black/White`)
  - GPU 6종 (`RTX 5090 FE`, `RTX 4000 SFF Ada`, `Radeon PRO W7500`, `MSI RTX 5080 INSPIRE 3X OC`, `ProArt RTX 4080 SUPER OC`, `ROG Astral RTX 5090 OC`)
  - PSU 7종 (`Corsair SF1000`, `ASUS ROG Loki 1000W SFX-L`, `Enhance ENP-7660L`, `Seasonic FOCUS GX-750/850/1000`, `TFX-500W`)
  - 쿨러·AIO 7종 (`PA120 Mini`, `AXP90-X47`, `AXP90-X53 Black`, `NH-L9a-AM5 chromax.black`, `Noctua NH-D12L chromax.black`, `MasterLiquid 240 Atmos Black/White` + 240mm 라디에이터 2종)
  - 팬 4종 (`Noctua NF-A12x25`, `NF-A12x15 chromax.black`, `Phanteks T30-120`, `Noctua NF-A14x25 G2`)
  - 다중 폼팩터 독립 어댑터 GLB 2종 (`ATX-to-SFX-Bracket.glb`, `Vertical-GPU-Riser.glb` — 자체 `mate_primary` + 자식 `socket_*` 내장)
  - 전 모델 정적 `1024×768` WebP 턴테이블 프리뷰 완비 (`scripts/render-previews.mjs` + `render-preview-blender.py`)
- **범용 3D 무충돌 배선·호스 라우팅 엔진 (`cableRouter3D.ts`, `powerCables.ts`, `aioBuilder.ts`)**:
  - 특정 케이스/부품 하드코딩 없는 범용 3D A* 장애물 회피·내부 공간 구속 라우팅
  - 메인보드 ATX 24핀 실물 규격 하우징(`51.6×10.2 mm`, 2×12 전체 46.2 mm 핀 그리드 결착 및 헤더 장축 정렬), `SF1000` 분리형 PSU 소켓(`D10` 18핀 + `D11` 10핀) 개별 플러그 결착
  - GPU 전원 케이블 자동 판별 및 실물 커넥터 규격 적용(`12V-2×6` `18.9×7.6 mm` · `RTX 5090 FE` 24° 사선 소켓 정합 / `PCIe 8핀` `18.4×10.2 mm` / 슬롯 전원 70W 무케이블); 시뮬레이션 가독성을 위해 CPU EPS 8핀 케이블은 미연결 유지
  - AIO 11.2mm 브레이드 수냉 호스의 양쪽 6-DoF 포트(`port_tube_*` ↔ `port_rad_*`) 0.5mm 이내 직결, 현실적 스위블 피팅(최소 지름 ≥ 8.4 mm, 전환 구간 ≤ 20 mm) 및 자동 라디에이터 강제 이동 제거
- **기구 정합 · 후면 I/O · 라디에이터 · 후면 팬 무간섭 정렬 (`rear-io-alignment.test.ts`, `case-clearance.test.ts`)**:
  - 4종 케이스(`LP-P8`, `M2-Round`, `T1`, `Dan-A4-H2O`) 메인보드 스탠드오프·후면 I/O 컷아웃·GPU PCIe 포트 정합 검증, `B850-I.glb` 후면 I/O 텍스처 좌우 반전 및 `RTX5090FE.glb` 데이텀 교정
  - 4종 케이스 AIO 240mm 라디에이터 간섭·돌출 0 mm 해결 (`T1` 12mm 슬림팬 + 25mm 표준팬 조합 적용, `LP-P8` 강화유리 측면 불필요 바 제거), `LP-P8` 후면 팬↔GPU 간섭 제거
- **부품 장착 위치·방향 자유 선택 및 가변 마운팅 (`variableMounting.ts`, `MountControls.tsx`)**:
  - PSU 전면/측면/ATX→SFX 어댑터 위치 전환 및 팬 방향 반전, GPU 수평 직결 ↔ 수직 라이저 장착, 상단/후면 팬 흡기·배기 반전 및 레일 오프셋 슬라이더, AIO 호스 4방향(0°/90°/180°/270°) 회전, 공랭 쿨러 수평/수직 전환, `?build=` 저장·복원 및 호환성 검사 연동
- **전원 버튼 · 실제 내부 팬 동심 회전 · 통합/개별 RGB · 반사형 강화유리 PBR · UI 정리**:
  - 4종 케이스 실제 패널 표면 레이캐스트 검증 전원 버튼 클릭 + 툴바 토글로 시스템 전원 ON/OFF 전환 (`systemPowerAndRgb.ts`)
  - 가짜 오버레이 팬 전면 삭제, 2D 컨벡스 헐 최소외접원(`rotorCircle.ts`) + 허브 중심 검증으로 24종 팬 탑재 GLB(34개 실제 내부 로터, 최대 편차 0.061 mm) 동심 회전 및 흡기 팬 이중 반전 수정 (`fanAnimator.ts`)
  - 내부·외부 6개 존 통합 동기화 및 부품별 개별 RGB 제어 + 무간섭 표면 밀착 내부 디퓨저(솔리드 패널 매립 외부 바 제거) (`rgbController.ts`, `PowerRgbControls.tsx`)
  - 강화유리 `MeshPhysicalMaterial` 반사형 다크 스모크 튜닝(`roughness: 0.005`, `clearcoat: 1`, `ior: 1.56`, `envMapIntensity: 2.5`, `FrontSide`, `transmissionResolutionScale = 1`) 및 실시간 내부 RGB 바운스 광원 풀·RT 프리뷰 연동 (`interiorLighting.ts`, `pathtracerSnapshot.ts`)
  - 데스크톱 좌·우 사이드바(`케이스 & 마감`, `스튜디오 환경 & 광원`) 독립 접기/펼치기, 불필요한 상태 배지·텔레메트리·상세 설명 제거로 UI 간소화, 모바일 바텀시트 드로어·자동 GPU 품질 스케일링 (`gpuProfile.ts`, `App.tsx`, `styles.css`)

### 2) Mechanical Datum Contract v2 · SFFWiki & `filter-extension` 통합
- **단일 강체 장착 표준 완료**: 모든 부품 GLB 원점 = `mate_primary`(`assetSpecVersion: "2.0"`, `mountInterface`), 부모 GLB 6-DoF `socket_*` 내장, `scripts/normalize-datum.mjs --audit` 39종 0 errors 통과
- **외부 모델링용 v2 표준 프롬프트 생성기 & 업로드 데이텀 가이드 강화**:
  - `modelingPrompts.ts` + `ModelSandboxModal` **표준 모델링 프롬프트** 탭(카테고리별 치수·인터페이스 입력 및 원클릭 복사) + `docs/sffwiki-3d-asset-spec.md` v2 최신화
  - `datumGuides.ts`: 업로드 프리뷰에 반투명 장착 기준 평면·RGB 축·카테고리별 표준 나사 홀/풋프린트 가이드 중첩 표시
- **SFFWiki · `filter-extension` 양방향 통합 강화**:
  - Studio API `GET /api/studio/available-models` 및 `GET /api/studio/resolve-parts` 추가(승인 모델 실시간 오버레이 반영)
  - `filter-extension` 목록·비교 화면에 `3D` 배지, `3D 모델 보유만` 필터, 단품/비교 묶음 `Build Studio에서 조립 ↗` 딥링크 반영 및 운영 배포 완료
  - Build Studio 프론트엔드 `?wiki=`, `?wikis=`, `?part=`, `?parts=`, `?case=`, `?filter=` 파싱 및 상단 필터/제품 비교 빠른 이동 (`filterDeepLink.ts`)

### 3) 무트래픽 CDN · 위키 3D 턴테이블 임베드 · 커뮤니티 자동 승인 파이프라인
- **Cloudflare R2 Zero-Egress CDN (`releases/v6` + 실시간 `community/` 쓰기 활성화)**:
  - 운영 Studio API `.env`에 R2 자격증명 설정 완료(`/api/studio/health` → `r2Enabled: true`)
  - `scripts/sync-models.mjs --execute --release v6`로 39종 GLB R2 업로드·운영 배포·전 모델(35/35) 턴테이블/프리뷰 라이브 검증 완료 (자동 테스트 기준선: Datum 39종 0 errors · 프론트 Vitest 29개 스위트 233 tests · 백엔드 pytest 136 tests)
- **커뮤니티 업로드 승인 자동 경량화·프리뷰 생성·R2 승격 (`glb_optimizer.py`, `preview_generator.py`, `render_glb_preview.py`)**:
  - 승인 시 `gltfpack` 자동 Meshopt 압축(노드명·재질명·`extras` 무결성 검증 및 안전한 폴백) + 오프라인 `studio_renderer` Blender 워커 자동 WebP 프리뷰 생성 + R2 `community/` immutable 업로드 및 `302` 리다이렉트(기존 로컬 전용 에셋 호환 유지) 운영 검증 완료
- **위키 문서 자동 3D 턴테이블 임베드**: 경량 뷰어(`EmbedEngine.ts` · `EmbedViewer.tsx`) + `MediaWiki:Common.js` 로더(`embed-loader.js`) + `/api/studio/asset-by-page` 연동 + 뷰포트 지연 로드·100% 정적 WebP 프리뷰 폴백

---

## B. 커뮤니티 업로드 & GPT 플러그인 3D 모델링 파이프라인

- **커뮤니티 웹 업로드 · 검수 큐 운영 반영**: 브라우저 로컬 GLB 검수(`glbValidator.ts`, v2 데이텀 기준) + SFFWiki 문서 연동 검증(`wiki_verifier.py`) + 제출/승인/거절 API(`/api/studio/submissions`)
- **GPT 플러그인 최소 2도구 파이프라인 운영 반영**:
  - 운영 `ai_extension_plugin` MCP V2 총 13개 도구(위키 11개 + Studio 2개: `generate_3d_model`, `register_3d_model`) 라이브 확인 완료
  - 격리된 오프라인 Docker Blender 렌더러(`studio_renderer`, `--profile render`, `network_mode: none`)로 `model.glb` + `preview.webp` 생성 + `gltfpack` 경량화 + R2 업로드/공개 E2E 라이브 검증 완료

---

## C. SFFWiki GPT 플러그인 (위키 문서 · 후기)

- V2 MCP 위키 도구 11개 운영 중 (`search_wiki`, `get_wiki_page`, `get_wiki_template`, `save_wiki_page`, `submit_review`, `move_wiki_page`, `delete_wiki_page`, `find_page_images`, `upload_wiki_image`, `fetch_source_url`, `get_profile`)
- 커뮤니티 게시글 URL(디시인사이드 등) 본문·이미지 일괄 추출 기반 새 문서 작성 및 후기 등록 지원
- 과거 312개 제품 구조 점검, #66 데이터 보존 수정(PR #85), 문체 경고 정리(PR #87), 필터 서비스 분리(`sffwiki` 저장소 이관) 완료
