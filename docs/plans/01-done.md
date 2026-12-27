# 1. 이미 진행한 내용

> 최종 정리: 2026-12-27  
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
- **멀티 케이스 나란히 비교 모드 (운영 반영 완료 · `releases/v7`)**:
  - 2~4종 케이스(현재 총 9종 지원)를 1:1 실물 스케일(전면 정렬·바닥 일치·90mm 간격)로 한 3D 씬에 나란히 배치해 크기·부피 델타(`±ΔL`, `%`)와 슬롯별 독립 빌드를 동시에 비교 (`multiCaseCompare.ts`, `CaseCompareBar.tsx`, `StudioEngine.ts`, `?compare=` URL 지원, Vitest `multi-case-compare.test.ts` 통과)
- **다나와 상세 사진·스펙 기반 신규 실물 3D 모델 19종(GLB 20개) 확충 및 운영 배포 완료 (`releases/v9`)**:
  - **신규 SFF 케이스 5종**: `Fractal Design Terra`, `Fractal Design Ridge`, `JONSPLUS Z20`, `Fractal Design Mood`, `DEEPCOOL CH170 DIGITAL` (2.0mm 고밀도 메쉬 UV 및 Ridge 전면 Z-fighting 해소 반영)
  - **신규 대형 ATX 케이스 4종 (총 13종)**: `Fractal Design Meshify 2` (입체 각면 메쉬, 61.7L), `Fractal Design Define 7` (브러시드 알루미늄 도어, 62.4L), `Fractal Design North` (블랙+월넛 슬랫, 45.1L), `Fractal Design North XL` (화이트+오크 슬랫, 61.4L) — 하단 PSU 슈라우드 · 풀 ATX 보드/파워 지원 · 스튜디오 시클로라마 확장
  - **신규 CPU 쿨러 5종 (GLB 6개)**: `Noctua NH-L12S`, `ID-COOLING IS-55 BLACK`, `Thermalright AXP120-X67`, `Noctua NH-U12A chromax.black`, `NZXT Kraken Core 240 RGB Black` (워터블록 + 라디에이터 분리)
  - **신규 그래픽카드 5종**: `이엠텍 RTX 3050 STORM X NANO`, `MSI RTX 5060 VENTUS 2X OC`, `SAPPHIRE RX 9060 XT PULSE OC`, `GAINWARD RTX 5070 Ti Phoenix-S`, `SAPPHIRE RX 9070 XT PULSE`
  - 전 모델 `1024×768` 정적 WebP 턴테이블 프리뷰(54/54) 및 Cloudflare R2 `releases/v9` 업로드·운영 배포·라이브 E2E 검증 완료 (검증 기준선: Datum 59종 GLB 0 errors · 백엔드 pytest 151 passed · 프론트 Vitest 327 passed · 출시 인벤토리 pytest 7 passed · `vite build` 성공)
- **무손실 렌더링 최적화 · 공개 전 전체 QA(P0/P1/P2) 수정 및 운영 반영 (`releases/v12`)**:
  - **렌더링·외형 무손실 개선**: 단일 패스 Schlick Fresnel 강화유리(`interiorLighting.ts`), 정적 메시 배칭(`meshBatcher.ts`, 배선/로터/RGB/포트 보호 및 분해 바운딩 박스 유지), 스튜디오 소프트박스 반사 환경·듀얼 컨택트 섀도우(`StudioEngine.ts`), `LP-P8.glb` 평면 Earcut 재삼각화로 수직 Z-fighting 제거, 초기 전원 OFF 기본값
  - **공개 전 QA P0·P1 수정**: 설정 변경 시 카메라 `hero` 스냅백 및 `?angle=` 무시 해소(`StudioEngine.ts`, `App.tsx`), DB 스펙 기반 물리 클리어런스 경고(`evaluateCompatibility`) 단일/비교 모드 전면 연동, 편집 정책 DB 시트형 전환 및 `EDITORIAL_POLICY_VERSION` 갱신(`2026-12-17.1`), 13종 케이스별 측판 재질 라벨(`강화유리 측판`/`패브릭 쉘` 등), 대형 ATX 케이스 카메라 프레이밍(`cameraTarget`/`cameraDistanceScale`), 수직 GPU 라이저 옵션 지원 케이스 한정 및 70mm+ 공랭 간섭 경고, 존재하지 않는 `?build=` 칩·URL 자동 정리, `Meshify 2` 등 ATX 케이스 `RTX 5090 FE` 24° 사선 12V-2×6 전원 케이블 라우팅 복구(`cableRouter3D.ts`), 부품 패널 인라인 `위키 ↗`(`PartQuickLinks.tsx`) 연결, 기존 위키 별칭 5종 보강 및 대소문자 불일치 `opensearch` 폴백(`wiki_verifier.py`), `/wiki/*` 레이트리밋·`/wiki/audit?live=true` 및 대기/반려 제출물 관리자 인증·`/docs` 비활성화·`image/webp` MIME 등록
  - **P2 UI·모바일·SEO 폴리시**: 케이스 비교 검색형 피커 UI·`?compare=` URL 동기화·`★` 제거·모바일 390px 래핑, `Ridge`/`CH170` 기본 GPU 배치, 관리자 검수 `?admin=1` 게이팅, `favicon.svg` 및 OpenGraph/canonical 메타 태그, `SaveBuildModal`/`ModelSandboxModal` 마크다운 정리 및 접근성 레이블 보강 (검증: 백엔드 151 + 프론트 336 + 편집 정책/MCP 198 + 인벤토리 7 = 692 tests 통과 · 54/54 라이브 검증 완료)
- **SFFWiki 공개 전환 · NS 0 클린 리셋 · 3자 1:1 통합 완료 (2026-12-17)**:
  - **사전 풀 백업 완료**: 운영 서버 `/var/backups/sffwiki/pre-clean-reset-20261217/` (`mediawiki-full.xml.gz`, `mariadb-all.sql.gz`, `mediawiki-images.tar.gz`, `SHA256SUMS`, `gzip -t` 무결성 검증 완료)
  - **NS 0 클린 리셋 및 49종 DB 시트형 표준 문서 게시**: 기존 저품질 자동 생성 NS 0 문서 1,213건 정리(`틀:*`, `MediaWiki:*`, `File:*`, `분류:*`, `Sffwiki:*` 전량 보존) 후, `normalize_record()` 및 `정규화 사양` JSON v1 검증을 통과한 핵심 대표 문서 **49종** + 단축 별칭 리다이렉트 **6종** + 허브 개편 **`대문`** 게시 (총 NS 0 56문서)
  - **하위 캐시 · 갤러리 · CDN 완료**: `sffwiki_cache`·Nginx·`filter:v4`·`studio_extension_api` 전체 갱신 완료 → 상용 SKU `wikiUrl` **51/51 HTTP 200** (404 0건), `filter-extension` **49/49 (100% 3D 배지 매칭)**, Build Studio 갤러리 대표 빌드 **5종** 등록, Cloudflare Cache Rule 적용(`models.sffwiki.org/releases/*` GET 요청 `cf-cache-status: HIT` 확인)
- **실사화 렌더링 품질 업그레이드 + 무손실 GPU 프레임 최적화 (운영 반영 완료 · `releases/v11`)**:
  - **원본 무손실 GLB 품질 100% 유지**: 손실 폴리곤 단순화(QEM)는 하드서피스 베벨 노멀 왜곡을 유발해 전면 폐기·원복하고, 모든 59종 GLB의 원본 CAD 지오메트리·베벨·노멀을 100% 무손실로 유지
  - **단일 패스 물리 프레넬 강화유리 (`interiorLighting.ts`)**: `transmission: 1`의 2배 씬 중복 렌더·오프스크린 밉맵 FBO 패스(4→0)를 제거하고 Schlick Fresnel(`F0=0.04`) 기반 `CustomBlending` 단일 패스로 전환해 유리 뒤 부품 흐림(blur) 제거 및 네이티브 MSAA 선명도 확보(패스트레이싱 촬영 시 `transmission: 1` 자동 전환·복원 보존)
  - **정적 메시 배칭·로드타임 캐비티 AO·스튜디오 조명·동적 그림자 프러스텀 (`meshBatcher.ts`, `studioEnvironment.ts`, `StudioEngine.ts`, `caseMaterials.ts`)**: 정점/노멀 손실 없이 머티리얼별 정적 메시 병합(로터·RGB·전원 버튼·유리·소켓 보호), 로드타임 캐비티/접지 AO 베이킹, 소프트박스·엣지 스트립·네거티브 필 PMREM 반사 카드 강화, 실물 풋프린트 맞춤 2단 접지 그림자, 바닥 그림자 투영까지 포함하는 동적 타이트 섀도우 프러스텀 적용
  - **검증 기준선**: Datum 59종 0 errors · 백엔드 pytest 151 passed · 프론트 Vitest 33파일 333 passed · R2 `releases/v11` 54/54 라이브 E2E 통과
- **강화유리 PBR(`RoomEnvironment` + Thin-Walled Glass) 및 CNC 알루미늄 무얼룩 미세 비드블라스트 개선 (운영 반영 완료 · `releases/v7`)**:
  - `interiorLighting.ts`·`studioEnvironment.ts`를 Khronos Thin-Walled Glass(`transmission: 1.0`, `thickness: 0`, `roughness: 0`, `clearcoat: 0`) + Three.js `RoomEnvironment`(`sigma = 0`)로 전환하고 투과도 50% 상향
  - `pbrTextures.ts`의 저주파 `blotch` 얼룩 제거 및 `512×512`(`repeat: 14`) 균일 초미세 비드블라스트 입자로 교체
- **SFFWiki 공개 전환 · 클린 리셋 사전 준비 1~4단계 (로컬 구현·격리 리허설 완료)**:
  - **1단계(편집 정책·MCP 지침 DB 시트형 전환)**: `backend/app/policy/editorial.py`·`backend/app/mcp_server/instructions.py`·`docs/editorial-policy.md`를 간결한 DB 시트형(인포박스 `정규화 사양` + 2~4줄 개요 + SFF 호환성 팁 + 실사용 후기·날조 금지/보존)으로 갱신(백엔드 정책/MCP 테스트 198 passed)
  - **2단계(전수 조사 인벤토리 CLI & 핵심 30문서/32 SKU 매핑표)**: [../sffwiki-core-30-mapping.md](../sffwiki-core-30-mapping.md), `scripts/audit_launch_inventory.py`, `tests/test_launch_inventory.py`(7 passed) 작성 및 로컬 실측 완료(시드-폴백 불일치 0건, 로컬 저장 빌드 0건, 제출물 0건)
  - **3·4단계(Build Studio 백엔드/프론트엔드 정리 & 격리 리허설)**: 간이 부품 17종을 공개 카탈로그에서 분리해 pytest/Vitest 픽스처로 이관, `hardwareCatalog.ts`를 `sffwiki_seed.json` 단일 원본으로 통합, 색상 파생형(`canonicalTitle → 대표 모델 + variants[]`)·범용 3종(`isGeneric`, `wikiTitle: null`) 계약·`WikiPageVerifier` 운영 MediaWiki API 직접 검증·`Micro-ATX`/`ATX` PSU 라이브 편입·`?embed=part&part=` 색상 유지·다중 딥링크 충돌 및 저장 빌드 누락 부품 안내 반영 (백엔드 pytest 145 passed · 프론트 Vitest 32파일 288 passed · `tsc --noEmit` + `vite build` 성공 · 30문서/32 SKU 격리 리허설 `test_launch_rehearsal.py` 통과)

### 3) 무트래픽 CDN · 위키 3D 턴테이블 임베드 · 커뮤니티 자동 승인 파이프라인
- **Cloudflare R2 Zero-Egress CDN (`releases/v6` + 실시간 `community/` 쓰기 활성화)**:
  - 운영 Studio API `.env`에 R2 자격증명 설정 완료(`/api/studio/health` → `r2Enabled: true`)
  - `scripts/sync-models.mjs --execute --release v6`로 39종 GLB R2 업로드·운영 배포·전 모델(35/35) 턴테이블/프리뷰 라이브 검증 완료 (자동 테스트 기준선: Datum 39종 0 errors · 프론트 Vitest 29개 스위트 233 tests · 백엔드 pytest 136 tests)
- **커뮤니티 업로드 승인 자동 경량화·프리뷰 생성·R2 승격 (`glb_optimizer.py`, `preview_generator.py`, `render_glb_preview.py`)**:
  - 승인 시 `gltfpack` 자동 Meshopt 압축(노드명·재질명·`extras` 무결성 검증 및 안전한 폴백) + 오프라인 `studio_renderer` Blender 워커 자동 WebP 프리뷰 생성 + R2 `community/` immutable 업로드 및 `302` 리다이렉트(기존 로컬 전용 에셋 호환 유지) 운영 검증 완료
- **위키 문서 자동 3D 턴테이블 임베드**: 경량 뷰어(`EmbedEngine.ts` · `EmbedViewer.tsx`) + `MediaWiki:Common.js` 로더(`embed-loader.js`) + `/api/studio/asset-by-page` 연동 + 뷰포트 지연 로드·100% 정적 WebP 프리뷰 폴백

### 4) 커스텀 도색 · 소켓 피커 · 법적 고지 · 전체 아키텍처 리팩토링 (2026-12-18, `feat/v2-wiki-plugin`)
- **커스텀 케이스 도색 / 재질 팔레트**: `CustomPaintControls` + `caseMaterials.ts` 기반 사용자 지정 컬러·재질 마감, URL·`?build=` 저장/복원 연동 및 멀티 케이스 비교 모드 반영
- **3D 결착점(소켓) 클릭 부품 피커 & 장착 제어 GUI**: `socketOverlay.ts`(뷰포트 결착점 표시) + `socketManager.ts` + `SocketPopover`(클릭 시 부품 추가·교체) + `MountControls`(장착 위치·방향 변경) 연동
- **법적 고지 · 권리자 수정/삭제 요청 모달 UI**: `LegalNoticeModal.tsx`(비공식·참고용 근사 모델 면책, 상표 귀속 안내, Takedown 문의 안내, 포커스 트랩/복원·모바일 비겹침 배치) 구현 — 운영 문의 창구 최종 확인은 [02-next.md](02-next.md) 참고
- **Build Studio 전체 아키텍처·OOP 리팩토링 & CI/문서 정비**:
  - **프론트엔드**: 3D 엔진 5도메인 디렉터리 재편(`core/domain/assembly/rendering/simulation`), `CaseProfile` 다형성, `ViewportRuntime` 공통 코어, 상태 소유 `Disposable` 컨트롤러 5종(`PointerInteractionController`·`RenderLoopController`·`ComparisonCoordinator`·`EnvironmentController`·`AirflowAndMotionController`) 합성 및 `StudioEngine.ts` 슬림화(3,606→1,767줄), `proceduralHardware`·`pathtracerSnapshot`·`glbValidator` 하위 모듈 분해, `StudioStore` Context/Reducer 도입 및 `App.tsx`·`ModelSandboxModal`·`EmbedViewer`·`studioApi` 분해, `styles.css` 12파셜 분리, Vite `manualChunks`(Three.js·React·지연 pathtracer) 최적화, `studioEngineFixture.ts` DI 픽스처 도입
  - **백엔드**: 엄격 4계층(`domain/adapters/services/api`), `Protocol` 포트·`ServiceError`·`Actor`/`SubmissionAuthPort` 도메인 분리, `import-linter` 3개 엄격 계약(`TYPE_CHECKING` 예외 제거)·`mypy` 56파일 0오류·`ruff` 0오류, 디스크 SQLite 비접근 OpenAPI 3.1.0 exporter(`export_openapi.py`), `app.model_jobs` `__main__` 워커 진입점 보존, `UploadGuard` ASGI `root_path` 정규화 및 렌더 모델 용량 초과 422 일관화
  - **계약·스크립트·CI·문서**: OpenAPI SSOT ↔ 프론트 `src/api/` 17개 라우트·14개 스키마 자동 드리프트 검증(`scripts/ops/check-api-contracts.mjs`, `make studio-contracts`), `scripts/` 역할별 5개 폴더(`ops/builders/checks/lib/manifests`) 재구성, GitHub Actions Build Studio CI·PR/Issue 템플릿·Dependabot, 루트/문서/Build Studio README 정비
  - **최종 검증 기준선 (GPT-6.2-Sol 교차 리뷰·수정 완료)**: 루트 `make lint contracts typecheck` 통과 · Build Studio 프론트 `npm run build` 0오류/0경고 · Vitest **44파일 492 passed** · 백엔드 `ruff`/`lint-imports`/`mypy` 0오류 · pytest **212 passed** · `make studio-contracts` 통과

### 5) 사용자 인터랙티브 내부 조작 · 직접 조작 모드 (2026-12-19, `feat/v2-wiki-plugin`)
- **`직접 조작` 모드 토글**: `CameraBar`에 모드 토글 추가 — 비교/로딩/샌드박스 프리뷰 시 자동 해제, `결착점` 모드와 상호 전환
- **케이스 외장 패널 개별 탈거/장착**: 패널 개별 클릭 탈거·장착(`panelInteraction.ts`), `DetachedPanelsChip.tsx` 개별 복원·일괄 닫기, 개별 탈거 중 정적 배칭 자동 우회
- **내부 부품 직접 선택 · 비파괴 3D 오버레이**: 장착된 내부 부품 호버·클릭 선택 및 하이라이트/스냅 링/레일 가이드 오버레이 (`interactionOverlay.ts`, `interactiveController.ts`)
- **스냅·조립 중심 드래그 조작 (`partManipulationRules.ts`)**: 레일 소켓 드래그 슬라이드(`fanRailOffsetMm`), 호환 대체 소켓 자석 스냅 이동(SFX PSU 전면/측면/ATX 어댑터, GPU 수평/수직), 단일 소켓 부품 당겨 꺼내기(Pull-out Inspect) 및 원위치 복귀
- **선택 부품 미니 액션바 · 키보드 단축키**: `PartManipulationBar.tsx` + `R`(회전/반전)·`I`(꺼내기 토글)·`Esc`(선택 해제), `교체` 버튼으로 기존 `SocketPopover` 연계
- **전 존 개별 팬 배치 · 개별 offset 슬라이드(충돌 방지) · 하이브리드 드래그 (Fan-1A~4B + GPT-6.3-Astra 교차 리뷰 P0 1건·P1 9건·P2 4건 수정 완료)**:
  - `fanSlotLayout.ts` · `matingSystem.ts` · `hardwareMounter.ts` · `socketManager.ts`: `socket_fan_(top|bottom|front|rear|side)_<n>` 5개 존 판별, 슬롯별 `mountOptions.fanSlots[socketId] = { partId, direction, railOffsetMm }` 불변 패치(`patchFanSlot`·`moveFanBetweenSockets`), `planMounts` 공용 `exclusiveGroup` 점유 관리 및 후면 팬 이동/제거 시 복제 방지, 공용 2-패스 충돌 해결(`resolveAllFanSlotOffsets`, `canFitFanAtSocket`, 반대 방향 명시 레일 축 투영, 2×2 대각선 추론 차단, 140mm 인터페이스 추론)
  - 백엔드 영속화 (`backend/app/domain/models.py`): `FanSlotOverride` 및 `MountOptions.fanSlots` 추가, `to_storage()`로 `partId` 미지정(상속) vs 명시적 `null`(슬롯 비우기) 구분 저장 및 POST→GET 왕복 테스트 검증
  - `SocketPopover` · `PartManipulationBar`: 5개 전 존 결착점 팝오버 개별 슬롯 제어(`patchFanSlot`, `railSafeRange` 경계 적용, AIO 장착 시에도 전면/하단/측면 정상 선택), 하단 액션바 실시간 offset 슬라이더(`canSlideRail` 가드, `0` 초기화, 잠금 배지) 및 `빼기` 버튼
  - 하이브리드 드래그 · 에어플로우 · 성능: 레일 팬은 드래그로 안전 범위 내 슬라이드하거나 빈 호환 팬 슬롯(충돌/그룹 검사 통과, 대상 회전/기준 위치 미리보기)으로 스냅 이동; `StudioEngine` offset-only 고속 레이아웃 갱신 + 핀/스냅샷 동기화; `AirflowAndMotionController`·`analyzeAirflow`에 실제 장착 팬/개별 방향 반영
- **검증 결과 (GPT-6.3-Astra 2차 교차 리뷰 수정 완료)**: `make studio-lint` (`ruff` · `lint-imports` 3/3 · `mypy` 56파일 0오류) · Build Studio `npm run typecheck` · `npm run build` 0오류 · 프론트 Vitest **55파일 695 passed** · 백엔드 pytest **213 passed** · `make studio-contracts` (17 routes · 14 schemas) 통과

### 6) Build Studio 실물감 업그레이드 · 기본 조립 · AIO 방향 통일 · 투톤 도색 · 풀 물리 배선 (2026-12-27, 로컬 통합 및 교차 검증 완료)
- **모든 케이스 최초 로드 기본 조립 보장 & AIO 호스 방향 통일 (`W1`, `feat/next-w1-foundations` → `main`)**:
  - `case_derivation.py`, `sffwiki_adapter.py`, `defaultBuildSelection.ts`, `matingSystem.ts`, `radiatorSlots.ts`, `variableMounting.ts`, `useStudioEngineBoot.ts`, `useBuildPersistence.ts`, `useStudioComparison.ts`: `socket_mobo_*`(ITX/mATX/ATX) 전 패밀리 제출 검증·동적 앵커·기본 부품 자동 조립, 비공개/비호환 슬롯 교체 및 서버 확정 `null` 보존(부분 `?build=`·비교 슬롯 포함), `socket_fan_*` 라디에이터 장착·점유 처리, 수직 전용 GPU 자동 어댑터, 콜드 `?compare=` 커뮤니티 케이스 지연 해석.
  - `aioOrientation.ts`, `aioBuilder.ts`, `cableRouter3D.ts`: `port_tube_*` 자동 감지로 모든 워터블록·보드 레이아웃에서 `0° 하단 / 90° 우측 / 180° 상단 / 270° 좌측` 방향 통일, 라디에이터 엔드탱크 `+Z` 정렬 및 아이덴티티/측면 포트 법선 보정, Fractal North 등 대형 ATX 풀 조립 4방향 무충돌 라우팅, 결정적 작업량 예산(`RouteEffort`) 도입으로 불가 경로 지연(9~29초 → 0.2~0.6초) 해소.
  - 브라우저 웹 업로드 검증기(`sceneInspection.ts`, `geometryChecks.ts`, `datumChecks.ts`): `excludeFromBodyBounds` 하위 트리 제외·비반올림 원시 치수 비교·2000mm 초과 모델 포함으로 서버(`glb_validator.py`)와 완전 패리티 확보.
- **투톤 커스텀 도색 + 실시간 광학·LED 발광·캐비티·팬 모션 블러 (`W2`, `feat/next-w2-visual-realism` → `main`)**:
  - **투톤 커스텀 도색 (`caseMaterials.ts`, `CustomPaintControls.tsx`, `studioConfig.ts`)**: 통합 페인트 존 분류(`FormD T1`, `NCASE M2`, `DAN A4-H2O`, `Fractal Ridge`/`Mood` 패브릭 포함), 6종 투톤 조합 프리셋, 메인/서브 스왑, 보조 영역 독립 질감 및 `?paint=`/`?build=` 하위 호환 왕복.
  - **Phase 1A (`postProcessPipeline.ts`, `gpuProfile.ts`, `renderLoopController.ts`)**: `EffectComposer` + `GTAOPass` + 선택적 `UnrealBloomPass` + `OutputPass` 티어 차등(`high`/`standard`/`mobile`·소프트웨어/인텔 내장 GPU 가드), HDR 하프플로트 프레임버퍼 능력 체크, 예외 시 씬/렌더러 상태 복구 및 직접 렌더 폴백.
  - **Phase 1B (`rgbController.ts`, `interiorLighting.ts`)**: 케이스·부품 LED 발광 강도 통일 캘리브레이션, 마운트 전용 머티리얼 복제로 풀 GLB(`Trident Z5` 등) 오염 차단, 디퓨저 질감·근접 바운스 라이트, 측판 개폐·탈거·분해도 연동 `CavityLighting`(원본 `envMap` 보존/복원), 강화유리 경사각 틴트·베벨 하이라이트.
  - **Phase 1C (`fanBlurDisc.ts`, `fanAnimator.ts`, `airflowAndMotionController.ts`)**: 절차적 방사형 모션 블러 디스크 크로스페이드(허브 유지, 풀 복제·캡처·정지 시 완전 해제/복원), 로터 전용 경량 렌더 패스, 팬 종류별 비선형 스핀업/코스트다운 관성 곡선.
- **풀 실물 물리 케이블링 & 외부 데스크 케이블 (`W3`, `feat/next-w3-cabling` → `main`)**:
  - **Phase 2A (`cableDensity.ts`, `powerCables.ts`, `riserCableBuilder.ts`, `models.py`, `studioConfig.ts`)**: `cableDensity: 'off' | 'essential' | 'full'` 도입(레거시 `showPowerCables` URL·저장 빌드·API 완전 하위 호환), CPU EPS 8핀 라우팅, PCIe x16 폴디드 플랫 리본 라이저 케이블(스파인 2.0~3.25 연동 및 `FormD T1`/`DAN A4-H2O` 내장 라이저 선택적 교체·복원).
  - **Phase 2B (`cableConnectors.ts`, `cableStyles.ts`, `powerCables.ts`, `chassisSolid.ts`)**: Molex Mini-Fit/Micro-Fit 하우징·슬롯 케이블 콤, 중력 처짐(Catenary Sag) + 가닥 미세 편차, 신규 SFF 와이어 스타일 3종(`unsleeved-silicon`, `silver-plated`, `pure-white`), 실제 섀시 삼각형(`three-mesh-bvh`) 무충돌 검증(대표 9개 실제 GLB 구성 삼각형 교차 0건).
  - **Phase 2C (`auxCables.ts`, `externalDeskCables.ts`, `cableAssembly.ts`, `StudioEngine.ts`)**: 팬 PWM/AIO 펌프 데이지체인 및 전면 I/O 내부 하네스(팬 레일 오프셋 변경 시 디바운스 재라우팅 + 캡처 전 플러시), `dark-gaming`/`daylight-desk` 전용 후면 PSU AC(IEC C13)·GPU DP 외부 데스크 케이블(PSU 미장착 시 생략, 비활성/초기화 시 GPU 리소스 해제), 인덱스 지오메트리 머징으로 드로우콜 ≤ 10 유지.
- **403 핫링크 대응 · Cycles GPU 자동 감지 · EK CR240/MCP 점검 (`W4`, `feat/next-w4-backend-ops` → `main`)**:
  - `source_fetch.py`, `sources/cache.py`, `sources/fallbacks.py`, `images/`: 일반 403 핫링크 대상 최종 검증 URL 오리진 `Referer` 1회 재시도(SSRF 리다이렉트 재검증 유지), CAPTCHA/안티봇 챌린지(403/503/200 챌린지 헤더·단독 챌린지 페이지 포함) 재시도 0회 즉시 중단 및 구조화 `fallback` 힌트 반환(정상 제품 페이지 내 폼 reCAPTCHA 오탐 방지).
  - `cycles_device.py`, `render_model.py`, `render_glb_preview.py`, `Dockerfile.renderer.gpu`, `docker-compose.gpu.yml`: Blender Cycles GPU 자동 감지(`OPTIX → CUDA → HIP → METAL → ONEAPI → CPU`, `STUDIO_RENDER_DEVICE`) 및 활성화 실패 시 안전한 CPU 폴백, 선택적 NVIDIA Docker GPU 패스스루 구성 추가.
  - `#16 EK-Nucleus AIO CR240 Lux D-RGB White` 공개 카탈로그 정상 연결 확인 + 양방향 업로드 순서 회귀 테스트(`test_aio_radiators.py`), MCP 17개 도구 계약 검증 통과.
- **통합 검증 결과 (4개 워크스트림 GPT-6.3 Astra Medium 독립 교차 검증 전원 `PASS` + 통합 스위트 전체 통과)**:
  - Build Studio 프론트엔드: `tsc --noEmit` 0오류 · `vite build` + 15개 케이스 모션 검사 PASS · Vitest **84파일 1,193 passed** · API 계약 **30 routes / 31 schemas** PASS
  - Build Studio 백엔드: `ruff` · `lint-imports` 3/3 · `mypy` 64파일 0오류 · pytest **1,100 passed**
  - 루트 백엔드: `ruff` · `lint-imports` 1/1 · `mypy` 95파일 0오류 · `check-product-projection` & `regenerate-mcp-contracts --check` PASS · pytest **2,852 passed** (총 **5,145 tests passed, 0 failed**)

---

## B. 커뮤니티 업로드 & GPT 플러그인 3D 모델링 파이프라인

- **커뮤니티 웹 업로드 · 검수 큐 운영 반영**: 브라우저 로컬 GLB 검수(`glbValidator.ts`, v2 데이텀 기준) + SFFWiki 문서 연동 검증(`wiki_verifier.py`) + 제출/승인/거절 API(`/api/studio/submissions`)
- **GPT 플러그인 · Build Studio 3D 모델링 파이프라인 고도화 (운영 반영 · `main` `6f7e626`, 2026-12-27)**:
  - 운영 `ai_extension_plugin` MCP V2 총 **17개 도구**(위키 11개 + Studio 6개: `generate_3d_model`, `register_3d_model`, `get_3d_model_info`, `create_model_upload_session`, `delete_3d_model`, `set_case_finishes`) 라이브 반영 완료.
  - **AIO 라디에이터+팬 분리 게시(`aio_rad`)**: `primary`/`radiator` 독립 리비전·롤백, 3D 라디에이터 소켓 프리뷰, `ModelDetailResponse.radiatorMountInterface`로 360mm 라디에이터(`rad.360.v1`) 정상 조회 확인.
  - **게시된 3D 모델 단독 삭제(카탈로그 내리기)**: 위키 문서를 유지한 채 `DELETE /api/studio/models/{part_id}` · MCP `delete_3d_model` · CLI `delete`로 공개 카탈로그에서 내림/복원 지원.
  - **케이스 커스텀·투톤 색상 팔레트 데이터화**: GLB `mate_primary.extras.finishes`/`fixedParts`, `PUT /api/studio/models/{part_id}/finishes`, MCP `set_case_finishes`, CLI `finishes`로 백엔드 코드 수정 없이 즉시 반영(`HYTE Y70` 8색 등 라이브 확인).
  - **84종 실전 검수(`#01~#45`) 기반 규칙·검증기 현실화 및 품질 보강**: Clay-First 3D + 깔끔한 실크스크린 가이드, 카테고리별 포트/슬롯 관통·ARGB LED 분리 지침, `maxTexPx: 4096`·예산 상향, `db-dims` 60mm 완화 및 `excludeFromBodyBounds` 지원, 비차단(`warn` 전용) 힌트 3종(`opposing-faces`, `socket-bounds`, `led-material`), `render_model.py` 기본 메시 타공률 `0.32`, `asset-by-page` 미스 `Cache-Control: no-store`, 위키 이동 시 카탈로그 표시명(`name`) 갱신, `VITE_BASE=/build-studio/` 빌드 기본값 및 `Dockerfile` 가드, CLI `pull --unpack`(`gltfpack -noq -kn -km -ke`) 운영 반영 완료.
  - 격리된 오프라인 Docker Blender 렌더러(`studio_renderer`, `--profile render`, `network_mode: none`)로 `model.glb` + `preview.webp` 생성 + `gltfpack` 경량화 + R2 업로드/공개 E2E 라이브 검증 완료.

---

## C. SFFWiki GPT 플러그인 (위키 문서 · 후기)

- V2 MCP 위키 도구 11개 운영 중 (`search_wiki`, `get_wiki_page`, `get_wiki_template`, `save_wiki_page`, `submit_review`, `move_wiki_page`, `delete_wiki_page`, `find_page_images`, `upload_wiki_image`, `fetch_source_url`, `get_profile`)
- 커뮤니티 게시글 URL(디시인사이드 등) 본문·이미지 일괄 추출 기반 새 문서 작성 및 후기 등록 지원
- 과거 312개 제품 구조 점검, #66 데이터 보존 수정(PR #85), 문체 경고 정리(PR #87), 필터 서비스 분리(`sffwiki` 저장소 이관) 완료
