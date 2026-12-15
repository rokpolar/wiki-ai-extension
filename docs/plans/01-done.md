# 1. 이미 진행한 내용

> 최종 정리: 2026-12-16  
> 구현·검증 및 운영 반영이 완료된 현재 프로젝트 기준선입니다.

---

## A. SFFWiki Build Studio (3D 조립 시뮬레이터)

### 1) 3D 엔진 · 멀티 케이스 · 위키 연동
- **실시간 PBR 3D 엔진 (`prototypes/build-studio/src/engine/`)**: React 19 + TypeScript + Three.js (`StudioEngine`), AgX 톤매핑, 50mm 기본 렌즈, 온디맨드 렌더링, 분해도(Exploded View), 측판 슬라이드 개폐, 24핀/12V-2x6 무간섭 브레이드 전원 케이블 자동 배선(`powerCables.ts`)
- **케이스 3종 운영 반영**:
  - `LAOPENG LP-P8` (다이렉트)
  - `FormD T1 V2.1` (샌드위치, 2.0~3.25슬롯 동적 스파인)
  - `NCASE M2 Round` (클래식, SFX/ATX 전용 PSU 소켓 분리)
- **실물 3D GLB 25종(27개 파일) 운영 반영**:
  - 케이스 3종 (`LP-P8`, `T1`, `M2-Round`)
  - 메인보드 1종 (`ASUS ROG STRIX B850-I`)
  - RAM 4종 (`Trident Z5 RGB`, `Trident Z5 Royal Silver`, `T-CREATE EXPERT Black/White`)
  - GPU 5종 (`RTX 5090 FE`, `RTX 4000 SFF Ada`, `Radeon PRO W7500`, `MSI RTX 5080 INSPIRE 3X OC`, `ROG Astral RTX 5090 OC`)
  - PSU 6종 (`Corsair SF1000`, `ASUS ROG Loki 1000W SFX-L`, `Enhance ENP-7660L`, `Seasonic FOCUS GX-750/850/1000`)
  - 쿨러·AIO 5종 (`PA120 Mini`, `AXP90-X47`, `Noctua NH-D12L chromax.black`, `MasterLiquid 240 Atmos Black/White` + 240mm 라디에이터 2종)
  - 팬 1종 (`Noctua NF-A12x25`)
- **Tier 2 파라메트릭 빌더 & SFFWiki DB 실시간 연동**: `filter_extension_api` 내부 네트워크 연동(545종 부품 카탈로그), 스펙 기반 호환성 경고 API, 빌드 저장·공유 URL(`?build=<id>`, SQLite WAL), `MediaWiki:Sidebar` 연결
- **일체형 수랭(AIO) 지원**: 워터블록 + 라디에이터 + 팬 + 동적 2가닥 브레이드 수냉 튜브 및 펌프 높이·라디 스택 두께 호환성 검사
- **재질 정규화 및 외관 자동 추출**: `SFF_*` PBR 규약, 케이스별 공식 출시 색상(`finishes[]`), 고정 파츠(`SFF_Case_Fixed_*`), 위키 문서 기반 외관 추출(`case_appearance.py`)

### 2) Mechanical Datum Contract v2 (절대 장착 표준)
- **단일 강체 장착 구조로 전환 완료**:
  - 모든 부품 GLB 원점 = 물리 체결 기준면(`mate_primary`, `assetSpecVersion: "2.0"`, `mountInterface`)
  - 모든 부모 GLB(케이스·메인보드)에 6-DoF `socket_*` Empty 노드 직접 내장
  - 엔진의 `glbTransform`, `radiatorGlbTransform`, `plugLocal`, `mirrorHorizontalGpuY`, `B850I_MATE_POINTS`, `dualFanOffsetZ`, `standardMountRotDeg` 및 케이스별 하드코딩 좌표표 완전 제거 → 단일 `mountToSocket()` + `mountInterface` 매칭
- **공통 정규화·감사 도구 (`prototypes/build-studio/scripts/normalize-datum.mjs`)**: glTF JSON 청크 수준 강체 변환으로 `EXT_meshopt_compression`과 경량 파일 크기 유지, 27종 전체 `--audit` 0 errors 통과
- **검증 완료**: NCASE M2 Round + Seasonic FOCUS GX 1000(`socket_psu_atx`) + ROG Astral RTX 5090 OC 조합 0mm 간섭·15mm 여유 확보, SFX 전용 케이스(LP-P8/T1)의 ATX PSU 장착 차단 확인

### 3) 무트래픽 CDN · 위키 3D 턴테이블 임베드 · 렌더링 프로토타입
- **Cloudflare R2 Zero-Egress CDN 운영 전환**: `https://models.sffwiki.org/releases/v2` (`Cache-Control: public, max-age=31536000, immutable`, `https://sffwiki.org` CORS), `scripts/sync-models.mjs` 일괄 업로드·배포·라이브 검증 파이프라인 구축
- **위키 문서 자동 3D 턴테이블 임베드**: 경량 뷰어(`EmbedEngine.ts` · `EmbedViewer.tsx`) + `MediaWiki:Common.js` 로더(`embed-loader.js`) + `/api/studio/asset-by-page` 연동 + 뷰포트 지연 로드·정적 WebP 프리뷰 폴백
- **클라이언트 패스트레이싱 & 에어플로우 프로토타입 완료**: `three-gpu-pathtracer` + A-Trous 디노이저 + `gpuProfile.ts` 동적 GPU 페이싱, 에어플로우 기본 진단·유선 시각화 구현 완료 (운영 UI 공개는 후속 단계로 분리)

---

## B. 커뮤니티 업로드 & GPT 플러그인 3D 모델링 파이프라인

- **커뮤니티 웹 업로드 · 검수 큐 운영 반영**:
  - 브라우저 로컬 GLB 검수(`glbValidator.ts`, v2 데이텀 기준) + SFFWiki 문서 연동 검증(`wiki_verifier.py`) + 제출/승인/거절 API(`/api/studio/submissions`)
- **GPT 플러그인 최소 2도구 파이프라인 운영 반영**:
  - MCP V2 총 13개 도구(위키 11개 + Studio 2개: `generate_3d_model`, `register_3d_model`)
  - 격리된 오프라인 Docker Blender 렌더러(`studio_renderer`, `--profile render`, `network_mode: none`)로 `model.glb` + 단일 `preview.webp` 생성 및 `mate_primary` 자동 내장
  - `register_3d_model(publish=true)` / `generate_3d_model(publish=true)`로 관리자 원스텝 등록·공개 지원

---

## C. SFFWiki GPT 플러그인 (위키 문서 · 후기)

- V2 MCP 위키 도구 11개 운영 중 (`search_wiki`, `get_wiki_page`, `get_wiki_template`, `save_wiki_page`, `submit_review`, `move_wiki_page`, `delete_wiki_page`, `find_page_images`, `upload_wiki_image`, `fetch_source_url`, `get_profile`)
- 커뮤니티 게시글 URL(디시인사이드 등) 본문·이미지 일괄 추출 기반 새 문서 작성 및 후기 등록 지원
- 과거 312개 제품 구조 점검, #66 데이터 보존 수정(PR #85), 문체 경고 정리(PR #87), 필터 서비스 분리(`sffwiki` 저장소 이관) 완료
