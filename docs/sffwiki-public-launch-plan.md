# SFFWiki 공개 전환 · 클린 리셋 실행 계획

> 작성일: 2026-12-16 (리뷰 반영 개정 · 2026-12-17 현행 카탈로그 주석 반영)  
> 목적: **Build Studio를 메인 기능**으로 두고 **SFFWiki를 구조화된 스펙·후기 DB**로 재정렬한 뒤, 코드·매핑·검증 체계를 먼저 완성한 다음 기존 저품질 자동 생성 문서를 안전하게 백업·초기화하고 위키 ↔ `filter-extension` ↔ Build Studio가 유기적으로 맞물린 상태로 공개하기 위한 실행 계획서.  
> **현행 기준선 (2026-12-17)**: 신규 3D 모델 19종(케이스 9·GPU 5·쿨러 5) 통합 후 현재 공개 카탈로그는 **상용 51 SKU (케이스 13 + 부품 38) / 대표 위키 문서 49개 / 범용 GLB 3종**입니다(아래 본문의 32 SKU / 30문서 / 4케이스 수치는 초기 기준선이며, 최신 실측은 `python scripts/audit_launch_inventory.py` 기준).

---

## 1. 배경 및 전략 방향

- **현재 문제**: 기존에 자동 생성된 일반 문서들의 서술 품질 편차가 크고, 일부 인포박스·제목·사양 정합성이 깔끔하지 않아 그대로 공개하기 어렵다.
- **새 포지셔닝**:
  - **Build Studio (`/build-studio/`)**: 사용자가 가장 먼저 체험하는 메인 3D SFF 조립 시뮬레이터
  - **Filter Extension (`/filter-extension/`)**: 위키 스펙 DB 기반의 고속 필터·스펙 비교·3D 모델 보유 탐색 도구
  - **SFFWiki (`/index.php/...`)**: 장문 백과사전이 아니라 **검증된 인포박스(`정규화 사양` JSON v1) + 3D 턴테이블 + 간결한 핵심 특징/호환성 팁 + 실사용 후기**를 담는 **구조화 DB 시트**
- **클린 리셋 핵심 원칙**:
  - 기존 자동 생성 문서를 억지로 수정하는 대신, **먼저 코드·시드·매핑·테스트·스테이징 재구축을 끝낸 뒤** 운영 쓰기를 중지하고 백업·복원 리허설을 거쳐 일반 이름공간(NS 0)의 승인된 제품 문서만 초기화한다.
  - 1차 공개 기준은 Build Studio에 실물 3D GLB가 확보된 **상용 모델 32종(케이스 4종 + 상용 GLB 부품 28종)**으로 하되, **모델 ID 수(32), 대표 위키 문서 수(색상 통합 시 30), 범용 GLB(3), 커뮤니티 모델 수**를 명확히 분리 관리한다.

---

## 2. 현재 연동 상태 및 공개 전 해소할 기술적 과제

### 이미 구현된 3자 연동 파이프라인
1. **위키 → 필터 → 스튜디오**: MediaWiki 인포박스(`정규화 사양` JSON v1, [product-projection.md](product-projection.md))를 `filter-extension`이 색인하고(`filter:v4`), Build Studio 백엔드([sffwiki_adapter.py](../prototypes/build-studio/backend/app/sffwiki_adapter.py))가 `/api/group/{template}`에서 `Case`, `Motherboard`, `DRAM`, `GPU`, `PSU`, `CPU쿨러`, `Fan`을 주기적으로 가져와 카탈로그에 병합한다.
2. **필터 ↔ 스튜디오**: `filter-extension` 목록/비교 화면에 `3D` 배지, `3D 모델 보유만` 필터, 단품/비교 묶음 `Build Studio에서 조립 ↗` 딥링크([filterDeepLink.ts](../prototypes/build-studio/src/utils/filterDeepLink.ts))가 반영되어 있으며, 스튜디오 부품 패널에서도 `위키 ↗` / `필터 비교 ↗`([PartQuickLinks.tsx](../prototypes/build-studio/src/components/PartQuickLinks.tsx))로 이동한다.
3. **위키 ↔ 스튜디오**: 위키 문서에는 `MediaWiki:Common.js` 로더가 `/api/studio/asset-by-page`를 조회해 3D 턴테이블을 자동 임베드하며, 커뮤니티 3D 모델 제출 시 [wiki_verifier.py](../prototypes/build-studio/backend/app/wiki_verifier.py)가 일반 이름공간 문서를 확인한다.

### 공개 전 반드시 정리해야 할 9가지 과제
1. **색상 파생형 단일 문서 매핑 충돌 (`_title_index` vs `sffwiki_merge`)**:
   - [sffwiki_adapter.py](../prototypes/build-studio/backend/app/sffwiki_adapter.py)의 `_title_index()`는 동일 정규화 제목에 대해 앞쪽 모델을 선택하는 반면, [sffwiki_merge.py](../prototypes/build-studio/backend/app/sffwiki_merge.py)의 `by_key`는 뒤쪽 모델이 덮어쓴다.
   - `T-CREATE EXPERT` Black/White, `MasterLiquid 240 Atmos` Black/White에 같은 `wikiTitle`을 주면 조회되는 GLB와 라이브 스펙이 병합되는 모델이 엇갈리며, `wikiAliases`도 단일 값 인덱스이므로 단독 해결책이 되지 못한다.
   - **해결**: `canonicalTitle → 대표 모델 + variants[]` 계약을 먼저 정의하고, 색상 지정 딥링크·기본 색상 규칙·병합 대상을 통일한다.
2. **범용 GLB 3종 및 `available_models` 계약 충돌**:
   - `available_models()`는 `glbUrl`이 있는 모든 모델(상용 32 + 범용 3 = 35 + 승인 커뮤니티 모델)을 반환하며, [test_studio_api.py](../prototypes/build-studio/backend/tests/test_studio_api.py)는 모든 GLB에 `wikiTitle`과 `byWikiTitle` 1:1 일치를 요구한다.
   - **해결**: 범용 모델 3종(`MATX-B850M`, `ATX-X870E`, `TFX-500W`)의 3D 목록 노출 여부·위키 매핑 제외 여부를 명시하고, 제목 없는 GLB / 대표 모델 / 파생형 테스트 계약을 분리한다.
3. **간이 부품 17종 제거 시 프리셋·Vitest·후면 팬 카테고리 회귀**:
   - [sffwiki_seed.json](../prototypes/build-studio/backend/data/sffwiki_seed.json)의 간이/테스트 부품 17종은 백엔드 [test_studio_api.py](../prototypes/build-studio/backend/tests/test_studio_api.py)뿐 아니라 프론트엔드 [presets.ts](../prototypes/build-studio/src/engine/presets.ts)(`nf-a12x25-black`, `nf-a9x14-black`), Vitest([case-clearance.test.ts](../prototypes/build-studio/tests/frontend/case-clearance.test.ts), [variable-mounting.test.ts](../prototypes/build-studio/tests/frontend/variable-mounting.test.ts)), [airflowParticles.ts](../prototypes/build-studio/src/engine/airflowParticles.ts)(`dual-nf-a9x25`)에서 직접 참조된다.
   - 특히 현재 `fan_rear` 카테고리 부품 2종이 모두 간이 부품이므로, 실물 모델 확보 전까지는 `null` 기본값과 빈 카테고리 UI 처리가 필요하다.
4. **프론트 폴백([hardwareCatalog.ts](../prototypes/build-studio/src/engine/hardwareCatalog.ts))과 백엔드 시드 이원화**:
   - `hardwareCatalog.ts`는 범용 3종만 JSON에서 직접 가져오고 나머지는 별도 정의되어 있으며, `rog-b850i` 등 실물 GLB도 폴백에 `wikiTitle`이 빠져 있다(명시적 `wikiTitle` 12개뿐).
   - **해결**: `wikiTitle` 유무로 공개 여부를 판별하지 말고, 명시적 공개 플래그/ID 목록을 두고 공통 시드에서 파생시키거나 양쪽 동등성 테스트를 추가한다.
5. **기존 저장 빌드(`?build=`)·공유 링크의 부품 ID 호환성**:
   - [storage.py](../prototypes/build-studio/backend/app/storage.py)에 저장된 기존 빌드 payload의 부품 ID가 카탈로그에서 삭제되면 `getCatalogItem()`이 `null`을 반환해 부품이 유실된다.
   - **해결**: 삭제 예정 ID의 저장 빌드 참조 수를 사전 집계하고, 레거시 복원 매핑표 또는 사용자 누락 안내 UI를 마련한다.
6. **승인 커뮤니티 제출물(`_overlay`)의 삭제 문서 재노출 위험**:
   - [sffwiki_adapter.py](../prototypes/build-studio/backend/app/sffwiki_adapter.py)의 `_overlay()`는 승인된 제출물을 매번 카탈로그에 병합하며, 매칭 실패 시 기존 `wikiTitle`/`wikiUrl`로 새 항목을 생성한다.
   - **해결**: 클린 리셋 전 승인·대기 제출물의 `partId`·제목·URL·R2 객체를 전수 대조해 삭제 대상 연결을 격리하고, 새 대표 문서·SKU 재매핑 완료 건만 재활성화한다.
7. **운영 환경의 위키 실존 검증 보강**:
   - [wiki_verifier.py](../prototypes/build-studio/backend/app/wiki_verifier.py)는 `SFFWIKI_MEDIAWIKI_API_URL` 미설정 또는 일부 조회 실패 시 카탈로그의 `wikiTitle`로 존재 판정을 폴백할 수 있다.
   - **해결**: 운영 환경에서는 MediaWiki API 직접 조회 성공 및 NS 0 확인을 제출·승인의 필수 조건으로 강제하고, API 장애 시 검증 보류로 처리한다.
8. **폼팩터 표기·병합 필터 및 다중 딥링크 제약**:
   - 현재 4개 케이스 중 `NCASE M2 Round` 지원 PSU는 `SFX`, `SFX-L`, `ATX`이며, 4개 케이스 모두 `Flex ATX`([sffwiki_parser.py](../prototypes/build-studio/backend/app/sffwiki_parser.py) 정규화 표기)를 지원 목록에 포함하지 않는다. 기존 시드 매칭은 `_should_include_live_part()`보다 먼저 실행되므로, **신규 라이브 편입 제한**과 **기존 시드 사양 보완**을 구분해 설계해야 한다.
   - [filterDeepLink.ts](../prototypes/build-studio/src/utils/filterDeepLink.ts)는 `selection[category] = id` 구조라 동일 카테고리 다중 부품 전달 시 마지막 항목이 앞선 선택을 덮어쓰고, `filterCompareHref()`도 `group`만 전달한다. 카테고리 단일 선택 제한 또는 충돌 안내를 명시한다.
9. **편집 정책·MCP 지침·회귀 테스트 동시 갱신**:
   - [editorial-policy.md](editorial-policy.md)는 `backend/app/policy/editorial.py`에서 생성되며(`cd backend && python -m app.policy.export`), [instructions.py](../backend/app/mcp_server/instructions.py)와 회귀 테스트([test_policy_drafts.py](../backend/tests/drafts/test_policy_drafts.py), [test_collection_policy.py](../backend/tests/wikitext/test_collection_policy.py))가 정책 문구와 일치 여부를 검증한다. 또한 후기 미확보 시 허위 후기 생성 금지 및 기존 사용자 후기 보존 규칙을 포함해야 한다.

---

## 3. 저장소·운영 경계 (수정 위치 구분)

작업 전 두 저장소의 소유 범위를 명확히 구분한다([operations.md](operations.md) 참고).

| 영역 | 저장소 / 위치 | 담당 항목 |
|---|---|---|
| 문서 서비스 · MCP · 편집 정책 | `wiki-ai-extension` (`backend/`) | `app/policy/editorial.py`, `app/mcp_server/instructions.py`, `docs/editorial-policy.md`, `plugin_data` SQLite, 메모리 검색 캐시(`products/search.py`), `dataset_snapshots` |
| Build Studio | `wiki-ai-extension` (`prototypes/build-studio/`) | `sffwiki_seed.json`, `hardwareCatalog.ts`, `presets.ts`, `sffwiki_adapter.py`, `sffwiki_merge.py`, `wiki_verifier.py`, `PartQuickLinks.tsx`, `studio_builds.db`/Redis, `submissions/`, R2 버킷 |
| MediaWiki 운영 · Filter · 대문 | `rokpolar/sffwiki` (`/opt/sffwiki/site`) | MediaWiki 백업/초기화, 대문(`대문`)·틀·`MediaWiki:Common.js`/CSS, `filter/` Redis 캐시(`filter:v4`), Nginx 라우팅 |

---

## 4. 단계별 실행 계획 (검증 선행 → 안전한 컷오버 순서)

> **핵심 원칙**: 재구축 가능성과 코드·매핑 호환성을 검증하기 전에 운영 위키 문서를 삭제하지 않는다.

### 1단계: 편집 정책 · 대표 문서 · SKU 매핑 · 공개 모델 범위 확정
- **"DB 시트형" 위키 문서 기준선 확정**:
  - 검증된 인포박스 + `정규화 사양` JSON v1 + `문서 상태=production`
  - 자동 3D 턴테이블 임베드 + `Build Studio에서 조립 ↗` / `필터 비교 ↗` 진입점
  - **개요 (2~4줄 핵심 사실)** + **SFF 조립·호환성 팁** + **사용자 후기 섹션**(미확보 시 허위 생성 금지, 기존 사용자 후기 보존) + **출처/각주**
- **정책·지침·테스트 동시 갱신**:
  - `backend/app/policy/editorial.py` 및 `backend/app/mcp_server/instructions.py` 갱신
  - `cd backend && python -m app.policy.export` 실행으로 [editorial-policy.md](editorial-policy.md) 재생성
  - `backend/tests/drafts/test_policy_drafts.py`, `backend/tests/wikitext/test_collection_policy.py` 회귀 통과
- **대표 문서 ↔ SKU 매핑 및 공개 모델 계약 확정**:
  - 색상 파생형(`T-CREATE EXPERT`, `MasterLiquid 240 Atmos`)의 `canonicalTitle → 대표 모델 + variants[]` 계약 확정
  - 범용 3종(`MATX-B850M`, `ATX-X870E`, `TFX-500W`)의 3D 목록 노출/위키 제외 정책 확정
  - 핵심 상용 GLB 32종(색상 통합 시 대표 위키 문서 30종)의 표준 제목·별칭 매핑표 확정

### 2단계: 기존 데이터 · 참조 · 삭제/보존 대상 전수 조사
- **저장 빌드·커뮤니티 제출물·R2 조사**:
  - `STUDIO_STORAGE_BACKEND`(SQLite `studio_builds.db` 또는 Redis)에서 삭제 예정 부품 ID를 참조하는 기존 빌드 수 집계 및 마이그레이션/누락 안내 방식 결정
  - 승인·대기 중인 커뮤니티 제출물(`submissions/`, DB)의 `partId`, `wikiTitle`, `wikiUrl`, R2 객체 전수 대조 및 삭제 대상 연결 격리 목록 작성
- **MediaWiki 삭제·보존 목록 확정**:
  - NS 0의 모든 문서를 분류해 **삭제 대상(제목, `page_id`, `revision_id`, 삭제 사유)**과 **보존 대상(대문, 안내/정책, 사용자 작성 문서, 유효 리다이렉트·동음이의·목록)** 목록 작성
  - `틀:`, `MediaWiki:`(`Common.js`/CSS 포함), `토론:`, `분류:`, `모듈:`, 검증된 `File:` 자산은 기본 보존하고, 삭제 대상에 대한 역링크·고아 리다이렉트를 사전 점검
- **SQLite · 검색 · RAG 현황 확인**:
  - `plugin_data` SQLite의 비공개 드래프트·Canonical ID·게시 영수증·`dataset_snapshots`/`dataset_outcomes` 보존 범위 결정([wiki-page-delete.md](wiki-page-delete.md) 참고)
  - 외부 RAG 인덱스(`outputs/rag` 등)의 실제 운영 연결 여부 확인

### 3단계: 코드 · 시드 · 폴백 · 매핑 API · 테스트 수정 및 회귀 검증
- **시드·폴백 단일화 및 공개/개발 분리**:
  - `sffwiki_seed.json`과 `hardwareCatalog.ts`에 명시적 공개 여부 플래그(또는 공통 시드 파생 + 동등성 테스트) 적용
  - 개발/테스트용 간이 부품 17종을 운영 카탈로그에서 분리하고, `test_studio_api.py`·Vitest(`case-clearance.test.ts`, `variable-mounting.test.ts`)용 픽스처로 이관
  - `presets.ts` 기본 선택(`nf-a12x25-black`, `nf-a9x14-black`)과 `airflowParticles.ts`(`dual-nf-a9x25`) 정리, 실물 모델 확보 전 `fan_rear` `null` 기본값 및 빈 카테고리 UI 처리
  - 기존 빌드 복원 시 레거시 ID 매핑 또는 누락 부품 안내 UX 반영
- **매핑·검증·링크·폼팩터 보강**:
  - `sffwiki_adapter.py`·`sffwiki_merge.py`에서 `canonicalTitle → 대표 모델 + variants[]` 일관 처리 및 범용 3종 계약 반영 (`test_studio_api.py` 갱신 포함)
  - `wiki_verifier.py` 운영 모드에서 MediaWiki API NS 0 직접 확인 필수화(장애 시 검증 보류, 시드 폴백 금지)
  - [PartQuickLinks.tsx](../prototypes/build-studio/src/components/PartQuickLinks.tsx)에서 실존 확인된 위키 문서에만 `위키 ↗` 링크 노출
  - `sffwiki_merge.py` 라이브 편입 폼팩터(`Micro-ATX`, `ATX` PSU 등)와 `compatibility.py` 정합성 확인 (`Flex ATX`는 실제 케이스 지원/어댑터 반영 시 함께 통일)
  - `filterDeepLink.ts`의 동일 카테고리 다중 부품 전달 시 동작 규칙(단일 선택 제한 또는 충돌 안내) 정의

### 4단계: 별도 검증 환경에서 30문서·32모델 재구축 및 사전 검증
- 운영 위키를 건드리기 전 격리된 검증 환경(또는 스테이징)에서 3단계 코드와 신규 30개 대표 문서(32개 상용 GLB)로 전체 연동 리허설 수행
- 검증 기준은 단일 숫자가 아니라 아래 표처럼 분리해 확인한다:

| 검증 대상 | 기대 기준 |
|---|---|
| 상용 GLB 모델 ID | 32종 |
| 색상 통합 시 대표 위키 문서 | 30종 |
| 범용 GLB (`MATX-B850M`, `ATX-X870E`, `TFX-500W`) | 3종 별도 분류 (위키 매핑 제외) |
| 커뮤니티 모델 | 별도 집계 (격리/재매핑 완료 건만 활성) |
| 대표 문서 → 유효한 모델 매핑 | 30/30 |
| SKU별 실제 GLB / 프리뷰 접근 | 32/32 |

### 5단계: 운영 쓰기 중지 · 통합 백업 · 복원 리허설 · 최종 승인
- **운영 쓰기 중지**: 편집·이동·MCP 게시·이미지 업로드 큐·커뮤니티 제출 승인을 일시 중지(동시 편집/재게시 충돌 방지)
- **동일 시점 통합 백업**:
  - MediaWiki: XML 전체 덤프(`dumpBackup.php --full`) + MariaDB/MySQL 덤프 + `images/` + 대문·틀 최신 revision 본문
  - 문서 서비스: `plugin_data` SQLite(온라인 백업 또는 쓰기 중지 후 스냅샷)
  - Build Studio: `STUDIO_DB_PATH`(`studio_builds.db`) 및/또는 Studio Redis 덤프 + `STUDIO_SUBMISSIONS_DIR`(`submissions/`) + `STUDIO_R2_BUCKET` 객체 목록·버전·프리뷰 스냅샷
- **복원 리허설 및 최종 승인**: 백업 파일 무결성·복원 가능성 확인 후 2단계에서 만든 삭제/보존 목록 최종 승인

### 6단계: 승인된 NS 0 문서 정리 · 신규 30문서 게시 · 참조 재매핑
- [wiki-page-delete.md](wiki-page-delete.md) 절차에 따라 `page_id`·`revision_id` 확인 및 `dry_run` 후 승인된 NS 0 문서만 삭제(불확정 결과 발생 시 즉시 중단 후 로그 확인)
- 삭제 대상의 고아 리다이렉트·역링크 정리
- 1단계 기준의 검증된 핵심 30개 대표 위키 문서 게시
- 2단계 조사 결과에 따라 커뮤니티 제출물·SQLite 참조를 새 대표 문서·SKU 기준으로 재매핑

### 7단계: 계층별 순차 갱신 및 라이브 정합성 검증
캐시 무효화만으로 성공을 간주하지 않고, 폴백 없이 실제 라이브 데이터가 반영되었는지 계층별로 검증한다.
1. **MediaWiki**: 30개 대표 문서 조회, 3D 턴테이블 임베드 및 대문 허브(`rokpolar/sffwiki`) 반영 확인
2. **Filter Extension**: 인증 내부 리프레시 실행 → `filter:v4` stale 없음 + 7개 템플릿 그룹(`Case`, `Motherboard`, `DRAM`, `GPU`, `PSU`, `CPU쿨러`, `Fan`)별 응답 성공·개수·제목·사양 확인
3. **Build Studio**: 모든 인스턴스의 카탈로그 캐시 초기화(`_last_good_live`/`_last_catalog` 잔존 제거) → 7개 그룹 라이브 병합 확인 및 시드-위키 상충 수치 대조
4. **검색 · RAG**: `backend/app/products/search.py` 프로세스 메모리 검색 캐시(300s/30s) 전체 워커 초기화 → 삭제 제목 검색 0건, 신규 제목 검색 성공, 운영 중인 외부 RAG 인덱스가 있으면 삭제 반영 및 재색인

### 8단계: 공개 전 E2E 스모크 검증 및 점진적 확장 루프
- **E2E 스모크 체크**:
  - 대문(`rokpolar/sffwiki`) → Build Studio → 부품 `위키 ↗` → 위키 3D 턴테이블 → `Build Studio에서 조립 ↗` 왕복 확인
  - `filter-extension` → `3D 모델 보유만` 필터 → 단품·다중 부품 딥링크(`?wikis=`) 복원(동일 카테고리 충돌, 미등록 제목, 색상 별칭, API 실패 시 로컬 폴백 포함) 확인
  - 기존 저장 빌드(`?build=`) 복원 및 커뮤니티 제출 검증(MediaWiki API 직접 조회) 확인
  - 깨진 위키 링크 0건, 개발/테스트용 더미 부품 노출 0건, 실제 GLB/프리뷰 접근 32/32 확인
- **공개 후 신규 제품 확장 단계 (단계별 분리 관리)**:
  1. **위키 DB 등록**: 검증된 인포박스(`정규화 사양` 포함) + 간결 본문 게시
  2. **필터 색인**: `filter-extension` 비교·검색 자동 노출
  3. **파라메트릭 조립 지원**: `_should_include_live_part` 지원 폼팩터에 해당하는 부품에 한해 스튜디오 자동 편입
  4. **케이스 조립 프로필 등록**: 신규 케이스는 별도 기구·소켓·레지스트리 프로필 등록 시 조립 카탈로그 편입
  5. **실물 3D GLB 승격**: 데이텀 v2 검증 + 프리뷰 생성 + R2 배포로 3D 승격

---

## 5. 핵심 상용 GLB 32종 기준 목록 (색상 통합 시 대표 문서 30종)

- **케이스 (4종)**: `LAOPENG LP-P8`, `FormD T1 V2.1`, `NCASE M2 Round`, `DAN A4-H2O`
- **메인보드 (1종)**: `ASUS ROG STRIX B850-I GAMING WIFI` *(범용 `MATX-B850M`, `ATX-X870E`는 별도 분류)*
- **RAM (4 SKU / 3 대표 문서 후보)**: `G.SKILL Trident Z5 RGB DDR5`, `G.SKILL Trident Z5 Royal DDR5`, `TeamGroup T-CREATE EXPERT DDR5` (Black / White)
- **GPU (6종)**: `NVIDIA GeForce RTX 5090 Founders Edition`, `NVIDIA RTX 4000 SFF Ada Generation`, `AMD Radeon PRO W7500`, `MSI GeForce RTX5080 16G INSPIRE 3X OC`, `ProArt RTX 4080 SUPER OC`, `ASUS ROG Astral GeForce RTX 5090 32GB GDDR7 OC Edition`
- **PSU (6종)**: `Corsair SF1000 (2024)`, `Enhance ENP-7660L`, `Seasonic FOCUS GX-750 (2024)`, `Seasonic FOCUS GX-850 (2024)`, `Seasonic FOCUS GX-1000 (2024)`, `ASUS ROG LOKI SFX-L 1000W Platinum` *(범용 `TFX-500W`는 별도 분류)*
- **쿨러·AIO (7 SKU / 6 대표 문서 후보)**: `Thermalright Peerless Assassin 120 MINI`, `NH-L9a-AM5 chromax.black`, `Thermalright AXP90-X47 FULL`, `AXP90-X53 Black`, `Noctua NH-D12L chromax.black`, `Cooler Master MasterLiquid 240 Atmos` (Black / White)
- **시스템 팬 (4종)**: `Noctua NF-A12x25 PWM`, `NF-A12x15 PWM chromax.black`, `T30-120`, `NF-A14x25 G2` *(실물 `fan_rear` 전용 GLB 확보 전까지 후면 팬 기본 선택은 `null` 처리)*
