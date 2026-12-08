# wiki-ai-extension 공개 수준 리팩토링

## Context

프로젝트가 기능을 덧붙이며 자라는 동안 같은 일을 하는 경로와 헬퍼가 여러 벌 생겼다. 이 계획은 기능을 하나의 흐름으로 줄이고, 코드를 도메인별로 다시 배치하고, 저장소를 AGPL-3.0 공개 저장소로 내놓을 수 있는 상태로 만든다.

기준 커밋은 `origin/main` `a59fe16`이다. 조사 결과의 핵심 수치는 다음과 같다.

| 항목 | 현재 |
|---|---|
| 백엔드 | Python 약 38,700줄, 모듈 193개. `app/plugin`에 54개 파일(60%) |
| MCP 도구 | 63개. 운영 로그 18일(6,340회)에서 14개는 한 번도 호출되지 않음 |
| 문서를 쓰는 경로 | 4개(비공개 초안, 예전 제품 흐름, 문서 흐름, 직접 쓰기) |
| 초안 저장소 | 2개. 위키 `초안:` 방식은 운영에서 0회 사용(`wiki_draft_writes` 0행, 준비 524건 전부 비공개) |
| 가장 큰 파일 | `plugin/photo_acquisition.py` 3,594줄, 함수 안 import 47개 |
| 중복 헬퍼 | 정규 JSON 해시 5벌, 제목 정규화 42곳, 인포박스 파서 2벌+직접 순회 8곳, `BEGIN IMMEDIATE` 61곳 |
| 계층 역전 | `storage`→`plugin`, `collection`↔`plugin`, `audit`→`cli`. 함수 안 import 205개 |
| 오류 방식 | `ValueError("code")` 209곳, `error_code` dict 122곳, 예외 클래스 24개 |
| 테스트 | 1,744개. 가짜 위키 클래스 27개가 15개 파일에 분산, 테스트 모듈 간 import 69곳 |
| 공개 부적합 | 서버 경로·운영 도메인·관리자 이메일, 실제 DCInside 게시글 fixture, 개인 이메일 커밋 14개. 비밀값은 이력 포함 0건 |

## 확정된 결정

| 주제 | 결정 |
|---|---|
| 범위 | backend 코드와 저장소 정리(docs·ops·scripts·CI). `frontend/` 내부는 건드리지 않는다 |
| 도구 계약 | 중복 도구는 통합·삭제한다. 배포 후 ChatGPT metadata Refresh가 필요하다 |
| 예전 제품 흐름 | 제거한다. 호출 주체 확인 없이 진행한다 |
| 초안 저장소 | SQLite 비공개 초안만 남긴다. 위키 `초안:` 방식 코드는 지운다 |
| 직접 쓰기 | `create`·`update`·`delete`·`move_wiki_page` 모두 유지 |
| 부가 기능 | Work 큐·DCInside 수집, Celery 소스 추출, Ollama 스크립트 제거. 데이터셋·사진 백필과 가입 승인은 유지 |
| 이미지 | 구조를 나누고 legacy 경로와 안 쓰는 테이블을 정리한다. 상태 기계는 재설계하지 않는다 |
| 패키지 | `app/plugin`을 도메인별 패키지로 재배치한다 |
| DB | 코드가 읽지 않는 테이블만 백업 후 삭제한다. 쓰는 테이블의 이름·열은 그대로 둔다 |
| 언어 | 코드·주석·docstring·개발 문서는 영어. 사용자에게 보이는 문구와 운영 문서는 한국어 |
| 품질 도구 | mypy(점진), 커버리지 측정, Makefile·pre-commit, import 계층 검사 |
| 공개 | AGPL-3.0. Git 이력을 재작성한다. `filter-extension`은 이력과 함께 새 비공개 저장소로 옮긴다 |
| 실제 데이터 | 수집용 DCInside fixture와 테스트는 삭제. 가입 승인용 갤로그 fixture는 가상 HTML로 교체 |
| 운영 자료 | `ops/`·`backup/`·`sffwiki/`는 값을 일반화해 유지 |
| 과거 자료 | `archive/`와 날짜 붙은 보고서는 삭제 |
| 진행 | 단계별 PR, 단계마다 배포. CI가 통과하면 Claude가 병합·배포하고 단계별로 보고한다 |
| 시작 시점 | PR #65·#67이 끝난 뒤 최신 `main`에서 시작 |

## 지켜야 할 제약

- **저장된 해시는 바이트 단위로 같아야 한다.** 헬퍼를 합칠 때 아래 값이 달라지면 멱등 키, 승인 기록, 위키 문서의 표식이 깨진다.
  - `store.digest`: 요청 fingerprint, 제출 fingerprint, `candidate_hash`, `issue_id`, 승인·시도 fingerprint, `record_hash`
  - 사진 `_digest`: `image_jobs.job_id`, 이벤트·후보 ID, `evidence_digest`, `manifest_hash`
  - `dataset._id`, `drafts.content_hash`, `infobox_hash`(16자), `policy/validate`의 `issue_id`(24자)
  - `display_hash`: **공개 위키 문서에 기록되는 값**이라 가장 위험하다
  - `auth_provider._digest`: 바뀌면 모든 클라이언트가 로그아웃된다
- **`/readyz`가 삭제 대상 테이블 5개를 요구한다**(`core/health.py:28-33`). 필수 목록을 먼저 고치고(4단계) 테이블은 나중에 지운다(6단계).
- **도구 docstring은 계약이다.** 동작 보존 단계에서는 도구 설명을 고치지 않는다.
- **`EDITORIAL_POLICY_VERSION`·`PRODUCT_SCHEMA_VERSION`은 올리지 않는다.** 검증만 끝난 후보가 무효가 된다.
- 서버는 LLM을 호출하지 않는다. ORM을 도입하지 않는다. 공개 위키 문서는 수정하지 않는다.

## 목표 구조

허용 import 방향(아래 계층만 import 가능):

`core` → `storage` → `integrations` → `wikitext`·`products`·`policy` → `sources` → `images` → `publication` → `drafts` → `documents` → `dataset` → `audit`·`audits`·`registration` → `mcp_server`·`api`·`cli`

| 패키지 | 책임 |
|---|---|
| `core/` | 설정, 버전, Redis, 상태 점검, `errors`, `hashing`, `titles`, `timeutil`, `jsonutil`, `principal`, `request_context` |
| `storage/` | `db.py`(연결·읽기 전용 연결·`transaction`), `schema.py`(모든 DDL), `migrations.py` |
| `wikitext/` | 기존 `content/`. 위키텍스트, 패치, 렌더 점검, `infobox.py` |
| `products/` | 제품 스키마·기록·투영, `records.py`(동결 기록 읽기), `identity_aliases.py` |
| `sources/` | 외부 페이지 가져오기·캐시, `pages.py` |
| `images/` | 이미지 작업·판정·업로드·백필 |
| `publication/` | `engine`, `targets`, `history`, `attempts`(claim·retry·confirm 공통부) |
| `drafts/` | `store`, `service`, `saving`, `listing`, `management`, `review`, `approvals`, `publish` |
| `documents/` | `pipeline`, `candidates`, `store`, `direct` |
| `dataset/` | `dataset`, `photo_outcomes` |
| `mcp_server/` | `main`, `instructions`, `context`, `auth/`, `request_log`, `redaction`, `diagnostics`, `tools/` |

SDK 패키지 이름과 헷갈리지 않도록 `app.mcp`가 아닌 `mcp_server`를 쓴다.

`photo_acquisition.py`는 다음처럼 나눈다.

| 줄 범위 | 새 모듈 | 내용 |
|---|---|---|
| 41-110 | `storage/schema` | DDL |
| 111-277, 431-487 | `images/jobs.py` | ID, 작업 행, 이벤트 |
| 278-430 | `images/views.py` | 공개 작업 표시 |
| 488-793 | `images/judgment.py` | 식별·일치·권리 판정(순수 함수) |
| 794-862 | `images/photo_field.py` | 사진 필드 값 |
| 863-1363, 1597-1881 | `images/acquisition.py` | 문서용 열기, 탐색, 획득 |
| 1364-1596 | `images/upload.py` | 가져오기, 업로드, 파일 조회 |
| 1882-1984 | `dataset/photo_outcomes.py` | 게시 결과 기록(images↔dataset 순환 해소) |
| 1985-2081, 2250-2411 | `images/backfill_view.py` | 누락 사진 작업 목록 |
| 2082-2249 일부 | 삭제 | legacy 후보 병합 |
| 2412-2660 | `images/backfill_manifest.py` | manifest, 체크포인트, lease |
| 2661-3594 | `images/backfill_apply.py` | 적용, 재검사 |

## 도구 목록: 63개 → 37개

**유지(37):**

| 묶음 | 도구 |
|---|---|
| 프로필 | `get_connected_profile`, `get_profile` |
| 위키 읽기 | `get_wiki_page`, `search_wiki_pages`, `get_wiki_product`, `get_wiki_template`, `list_wiki_templates`, `check_wiki_file`, `audit_wiki_pages`, `find_matching_product_pages`, `dry_run_infobox_migration` |
| 출처 | `fetch_source_url`, `fetch_product_source`, `extract_product_for_template` |
| 제품 | `get_product_schema`, `normalize_product_record`, `get_editorial_policy`, `get_product_draft_status` |
| 문서 | `prepare_document`, `validate_document`, `submit_document`, `get_document_submission`, `get_document_run`, `acquire_representative_image` |
| 초안 | `list_wiki_drafts`, `get_wiki_draft` |
| 직접 쓰기 | `create_wiki_page`, `update_wiki_page`, `delete_wiki_page`, `move_wiki_page` |
| 이미지 | `register_external_image`, `review_image_candidate_rights`, `upload_image_candidate`, `list_image_jobs`, `get_image_job` |
| 데이터셋 | `get_collection_dataset`, `get_photo_backfill` |

**제거(26):**

| 사유 | 도구 |
|---|---|
| 예전 제품 흐름 | `prepare_product`, `submit_product`, `get_product_submission`, `save_product_record`, `complete_product_draft`, `get_single_product_workflow`, `check_product_record` |
| 수집 | `list_product_candidates` |
| 소스 추출 | `start_source_extraction`, `get_source_extraction`, `bulk_extract_products`, `read_dcinside_post` |
| 호출 0회 | `preview_wiki_draft`, `revalidate_wiki_draft`, `publish_wiki_draft`, `create_publish_preapproval`, `upload_wiki_images`, `review_image_use`, `revoke_upload_preapproval`, `retry_image_job`, `install_hdd_template`, `get_templatedata_proposal` |
| 중복 | `save_wiki_draft`, `find_matching_product_page`, `image_pipeline_metrics`(`list_image_jobs`에 합침), `list_orphan_uploads` |

`read_dcinside_post`는 질문에 없었지만 호출 0회이고 수집 기능과 함께 쓰던 도구라 제거 목록에 넣었다.

**내용이 바뀌는 도구:**

- `get_product_draft_status`: 이름은 유지한다. 게시 기록과 비공개 초안 상태를 읽기 전용으로 돌려주고, 다음 할 일은 문서 흐름 도구를 가리킨다.
- `get_profile`: `draft_backend` 입력을 없애고 기본 실행 경로를 web으로 바꾼다. 예전 도구를 요구하는 사전 점검을 제거한다.
- `prepare_document`: `draft_backend` 입력을 없앤다. 저장된 준비 기록의 `"legacy"` 값은 그대로 읽는다.

**받아들이는 변화:** `product_records`는 예전 흐름만 썼으므로 동결된다. 문서 흐름은 이 테이블을 계속 읽어 기존 제품의 제목을 찾고, 새 제품은 인포박스 식별로 찾는다.

## 공용 헬퍼

| 모듈 | 내용 | 기준이 되는 기존 코드 |
|---|---|---|
| `core/hashing.py` | `canonical_json`, `digest` | `plugin/store.py:215`. 사진 `_digest`, `dataset._id`와 출력이 같다 |
| | `content_hash` | `plugin/drafts.py:21`. `revisions.py:174` 등 inline 3곳 대체 |
| | `sha256_text`, `spaced_digest` | `content/patches.sha`, `infobox_hash`·`display_hash`. 구분자가 달라 이름을 나눠 둔다 |
| `core/titles.py` | `title_key`, `template_key` | `document_store.title_key`, `products/linking.current_infobox`. 동작이 다른 변형은 동등성 테스트 전까지 별도 이름 유지 |
| `core/timeutil.py` | `now()`, `utc_iso()` | 사진 `_now` |
| `core/jsonutil.py` | `loads(value, fallback)`, `clamp` | 사진 `_loads`, `tools._clamp` |
| `storage/db.py` | `connect`, `read_connection`, `open_sqlite`, `transaction` | `storage/pipeline.py:316`, `dataset._begin_immediate` |
| `core/errors.py` | `AppError(code, message_ko, status, retryable, details)`, `error_result` | `interactive_tools.failure`. 전환 기간에는 `ValueError`를 상속해 기존 `except`가 그대로 동작한다 |
| `wikitext/infobox.py` | `find_template`, `infobox_params` | `products/linking.current_infobox` |
| `api/` 공용 | `client_ip`, `_csrf_key`, livez·readyz | 기존 중복 2벌씩 |

`audits/`의 `digest`는 진행 중인 감사 작업이 쓰므로 건드리지 않는다.

## 단계

모든 단계의 공통 검사는 `backend`에서 `ruff check .`, `ruff format --check .`, `pytest -q`, `python ../scripts/check-product-projection.py`, `git diff --check`다. 동작 보존 단계는 계약 fixture의 diff가 비어 있어야 한다. 삭제 단계마다 테스트 수가 얼마나 줄어야 하는지 PR에 적는다.

배포 후 공통 확인:

- 두 컨테이너의 `/readyz`
- `get_profile`의 `build_commit`과 `tool_contract_hash`
- `request_report`로 24시간 동안 새 오류 코드가 없는지
- 준비→검증→제출 한 바퀴(테스트 문서 대상)
- 초안 관리 화면의 수정과 게시
- 가입 승인 worker의 tick 로그

| # | 브랜치 | 목표 | 계약·버전·DB | 성격 |
|---|---|---|---|---|
| 1 | `chore/refactor-safety-net` | 안전망 | 없음 | 보존 |
| 2 | `chore/remove-dead-code` | 죽은 코드 삭제 | 없음 | 보존 |
| 3 | `refactor/remove-unused-tools` | 미사용 도구·소스 추출 제거 | 계약, `SERVER_VERSION` | 변경 |
| 4 | `refactor/remove-product-flow` | 예전 제품 흐름·수집 제거 | 계약, 버전 2개 | 변경 |
| 5 | `refactor/single-draft-backend` | `초안:` 방식 제거, 도구 통합 | 계약, 버전 | 변경 |
| 6 | `chore/drop-unread-tables` | 안 읽는 테이블 삭제 | DB | 데이터 변경 |
| 7 | `refactor/shared-helpers` | 공용 헬퍼 통합 | 없음 | 보존 |
| 8 | `refactor/storage-layering` | DDL 일원화, 계층 정리 | 없음 | 보존 |
| 9 | `refactor/domain-packages` | 패키지 재배치 | 없음 | 보존 |
| 10 | `refactor/split-image-modules` | 이미지 파일 분할 | 없음 | 보존 |
| 11 | `refactor/remove-legacy-image-paths` | legacy 이미지 경로 제거 | DB(테이블 1개) | 변경 |
| 12 | `refactor/errors-and-language` | 오류 방식·언어 통일 | 없음 | 보존 |
| 13 | `test/shared-fixtures-typing` | 테스트 정리, 타입 검사 | 없음 | 보존 |
| 14 | `chore/public-release` | 공개 준비, 이력 재작성 | 저장소 | 저장소만 |

### 1단계: 안전망

- 계약 fixture 재생성 스크립트 `scripts/regenerate-mcp-contracts.py`. 지금은 해시를 손으로 고친다.
- 해시 고정 테스트 `backend/tests/test_hash_golden.py`: "지켜야 할 제약"의 모든 해시에 대해 고정 입력의 출력값을 기록한다.
- 모든 모듈을 import하는 테스트(순환 조기 발견).
- `Makefile`(`lint`, `format`, `test`, `contracts`), `.pre-commit-config.yaml`.
- CI에 커버리지 보고 추가(기준선만 기록), import-linter를 현재 위반을 허용 목록으로 둔 상태로 추가.
- 운영 요청 로그와 DB 행 수를 `docs/`가 아닌 PR 본문에 기준선으로 남긴다.

### 2단계: 죽은 코드 삭제

- import되지 않는 모듈: `products/report.py`, `collection/run.py`, `cli/approval_check.py`, `cli/image_jobs.py`, `cli/install_native_wiki.py`, `cli/repair_photo_backfill.py`
- 테스트에서만 쓰는 모듈·함수 16개와 그 테스트: `plugin/migrate_pipeline.py`, `plugin/identity_migration.py`, `queue.list_items` 등
- `core/keys.py`의 미사용 Redis 키 12개, 설정 `AI_EXTENSION_BASE_PATH`
- `api/archived.py`의 410 응답 11개. 삭제 전 `frontend/src`의 `/api/dcimport` 문자열 한 곳을 확인한다.
- `ops/ollama-*.sh`와 systemd 유닛, 참조 없는 스크립트(`ops/shutdown-prep.sh`, `tools/migrate-to-oci/sync.sh` 등)
- `cli/registration.py`는 가입 승인 운영에 쓰일 수 있으므로 운영 문서 참조를 확인한 뒤 판단한다.

### 3단계: 미사용 도구와 소스 추출 제거

- 호출 0회 도구 10개와 `read_dcinside_post`, 소스 추출 도구 3개
- `sources/tasks.py`, `sources/extraction.py`, `sources/engines.py`, `products/batch.py`의 추출 전용 부분
- `source_worker` 서비스, `Dockerfile.sources`, `requirements-sources.txt`, CI의 `source-engines` 작업, `scripts/check-source-engines.py`
- `celery_app.py:20,30`의 `sources` include와 route
- `upload_preapprovals` 사용처와 `WORK_MODE` 설정(`publication.py:223-225`)
- **병합 전 확인:** 요청 로그에서 대상 도구 호출 0회, `upload_preapprovals` 0행
- **배포:** `source_worker` 컨테이너를 내리고, 가입 승인 worker와 beat가 뜨는지 확인한다. `SERVER_VERSION` 0.19.0

### 4단계: 예전 제품 흐름과 수집 제거

순서가 중요하다. 초안 관리 화면이 지워질 모듈을 거쳐 가기 때문이다.

1. `saving.save_draft`를 `drafts` 쪽으로 옮기고 `collection.work.saved` 호출(`saving.py:191`)을 끊는다.
2. `workflow.complete`·`record_diff`를 옮기고 `workflow.py:330`의 같은 호출을 끊는다.
3. `get_product_draft_status`를 읽기 전용으로 다시 쓴다.
4. `get_profile` 기본 경로와 사전 점검(`plugin/diagnostics.py:20,35-37`), 서버 지침(`plugin/main.py:23-70`), `policy/editorial.py:93`을 문서 흐름 기준으로 고친다.
5. 삭제: `plugin/product_pipeline.py`, `saving.save_record`, `plugin/submission_receipts.py`와 `/automation/submission-receipt` 경로, `collection/work.py`·`queue.py`·`collector.py`·`mentions.py`·`reconcile.py`, `cli/work_reconcile.py`, 수집 전용 `integrations/dcinside` 부분, 도구 8개
6. `core/health.py`의 필수 테이블 목록에서 삭제 예정 5개를 뺀다. 테이블은 남긴다.
7. `publication_history.initialize`(:47-58)가 `product_submissions`를 읽는 초기화를 제거한다.

- **유지:** `registration/`과 그것이 쓰는 `dcinside`의 `client`, `errors`, `listing`, `models`, `parser`, `url_validator`, `images`
- **병합 전 확인:** `document_submissions`에 `publishing`·`uncertain` 행 0건, 진행 중인 `product_submissions` 0건
- **버전:** `SERVER_VERSION` 0.20.0, `WEB_DOCUMENT_CONTRACT_VERSION` 갱신

### 5단계: 초안 저장소 하나로, 도구 통합

- `plugin/wiki_drafts.py` 삭제. 호출처: `document_pipeline.py:119-124,525,555-557`, `drafts.py:123,241`, `draft_management.py:255,379-380`
- `draft_backend` 매개변수를 `prepare_document`, `get_profile`, `diagnostics`, `document_store` 비교문에서 제거한다. 저장된 payload의 값은 읽을 때 무시한다.
- 도구 제거·통합: `save_wiki_draft`, `find_matching_product_page`, `image_pipeline_metrics`, `list_orphan_uploads`
- **병합 전 확인:** `wiki_draft_writes` 0행, `refs.native_draft`가 있는 초안 0건(11월 10일 기준 둘 다 0)
- 4단계와 같은 날 배포해 Refresh를 한 번으로 줄일 수 있다.

### 6단계: 안 읽는 테이블 삭제

| 묶음 | 테이블 | 운영 행 수(11/10) |
|---|---|---|
| 예전 흐름 | `automation_run_contracts`, `product_preparations`, `product_submissions`, `collection_intents`, `product_write_locks`, `product_contract_receipts`, `published_submission_receipts`, `product_completions` | 2, 16, 13, 6, 0, 208, 0, 0 |
| 수집 | `gallery_posts`, `collection_cursors`, `product_mentions`, `work_items`, `work_runs`, `work_item_recoveries` | 0, 0, 0, 15, 20, 1 |
| 기타 | `source_extractions`, `wiki_draft_writes`, `upload_preapprovals`, `orphan_uploads` | 1, 0, 0, 0 |

- `python -m app.cli.db_migrate`를 새로 만든다. 기본은 dry-run이고, `--apply`는 `sqlite3 .backup` 후 한 트랜잭션에서 삭제하고 `pipeline_migrations`에 기록한다.
- 같은 PR에서 `storage/pipeline.py`의 `_SCHEMA` DDL과 `work_items` ALTER(:238-291)를 지운다. 지우지 않으면 첫 연결 때 테이블이 다시 생긴다.
- 유지(동결, 계속 읽음): `product_records`, `product_record_history`, `draft_products`, `publications`, `publication_products`, `draft_completions`, `pipeline_requests`, `draft_fingerprints`, `product_identity_aliases`, `product_identity_migrations`
- **순서:** 백업 → 백업 사본에서 dry-run과 apply 시험 → 운영 apply. 초안 12건과 Work 15건은 이전 계획에서 삭제 가능하다고 확인된 행이다.
- **롤백:** 백업 복원

### 7단계: 공용 헬퍼

"공용 헬퍼" 표대로 모듈을 만들고 호출처를 바꾼다. 1단계의 해시 고정 테스트가 한 바이트라도 달라지면 실패한다. `_issue` 5벌은 dict 모양이 같은 것만 합친다.

### 8단계: 저장소 계층

- 모든 `CREATE TABLE`을 `storage/schema.py`의 등록부 하나로 모은다. 지금은 `storage/pipeline.py`에 27개, 다른 11개 모듈에 흩어져 있다.
- `storage/pipeline.py:249-293`의 plugin import를 없앤다.
- `BEGIN IMMEDIATE` 61곳을 `transaction()`으로, 개별 `sqlite3.connect` 6곳을 `open_sqlite`로 바꾼다.
- `audit/checks.py:16` → `cli.infobox_format` 역참조를 풀기 위해 `report_wikitext`를 `products/` 쪽으로 옮긴다.
- import-linter의 허용 목록을 비우고 강제한다.

### 9단계: 패키지 재배치

- "목표 구조"의 대응표대로 `git mv`한다. 내용 변경은 import 경로뿐이다.
- `plugin/tools.py`의 adapter 네임스페이스(81개 이름)를 `mcp_server/context.py`(세션·주체·annotation)와 각 도메인의 직접 import로 나눈다.
- `document_tools.register_tools`(1,219줄)를 `tools/direct`, `tools/images`, `tools/drafts`, `tools/products`로 나눈다.
- `store.py`를 `drafts/store`, `products/records`, `images/candidates_store`, `storage/requests`로 나눈다.
- 진입점이 `app.mcp_server.main:app`으로 바뀐다. `app/plugin/main.py`는 한 단계 동안 재수출 한 줄로 남겨 compose와 코드가 어긋나도 뜨게 한다.
- 함께 고치는 곳: `docker-compose.yml`, `ops/`, `docs/`, `app.plugin.request_log` 참조, 테스트 import
- 테스트 파일은 모듈을 따라 `tests/<패키지>/`로 옮긴다.
- **배포:** 컨테이너를 다시 만든다. 기존 릴리스 디렉터리가 롤백 지점이다.

### 10단계: 이미지 파일 분할

"목표 구조"의 `photo_acquisition.py` 분할표대로 옮긴다. 함수 본문은 바꾸지 않는다. 함수 안 import 47개는 계층이 풀리면 모듈 상단으로 올린다. `plugin/photo_extract.py`와 겹치는 `_compact`, `extract_image_candidates`는 하나로 합친다.

### 11단계: legacy 이미지 경로 제거

- `review_legacy_image_candidates`와 legacy 백필 병합(2082-2249 구간), `cli/image_candidates_migrate.py`, `cli/image_job_repair.py`
- `photo_identity_review` 테이블(운영 14행, 앱 코드가 읽지 않음)을 6단계와 같은 방식으로 삭제
- **병합 전 확인:** `image_candidates_migrate` dry-run이 남은 대상 0건을 보고하고, `image_job_repair` dry-run의 Be Quiet 고아 작업 1건이 처리되었는지. 처리되지 않았으면 먼저 여쭌다.

### 12단계: 오류와 언어

- `raise ValueError("code")` 209곳을 `AppError`로, `"error_code": str(exc)` 변환 8곳을 `error_result`로 바꾼다. 응답 모양은 그대로다.
- 주석과 docstring을 영어로 옮긴다(한국어 docstring 73개 모듈). 도구 docstring은 이미 영어이며 건드리지 않는다.
- 사용자에게 보이는 한국어 메시지는 `message_ko`로 유지한다.
- `audit/`와 `audits/` 이름 충돌을 `audits/` → `quality_ledger/`로 풀지 여부는 진행 중인 감사 작업이 끝났는지 보고 정한다.

### 13단계: 테스트와 타입

- 가짜 위키 클래스 27개를 `tests/support/fake_wiki.py` 하나로, DB·세션 준비를 `conftest.py` fixture로 모은다.
- 테스트 모듈 간 import 69곳을 `tests/support/`로 옮긴다.
- `mcp._tool_manager`에 직접 닿는 13개 파일을 도구 호출 헬퍼 하나로 바꾼다.
- 이름에 remediation 회차가 붙은 테스트(`test_photo_backfill_round3.py` 등)를 주제별로 합친다.
- mypy를 `core`, `storage`, `wikitext`, `publication`, `documents`부터 CI에 넣는다.
- 커버리지 하한을 1단계 기준선으로 설정한다.

### 14단계: 공개 준비와 이력 재작성

코드 정리(이력 재작성 전, 일반 PR):

- `LICENSE`(AGPL-3.0), 영문 `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CHANGELOG.md`, `docs/architecture.md`
- 문서 통합: 인포박스 5개 → 1개, 게시 2개 → 1개, 이미지 3개 → 1개. 버전 숫자는 문서에 손으로 적지 않고 `core/versions.py`를 가리킨다.
- 삭제: `archive/`와 `test_archive_manifest.py`, 날짜 붙은 `docs/review-*`·`docs/reports/*`·`docs/evidence/*`, `docs/refactoring.md`, `.codex/config.toml`, `tools/`
- `docs/audits/**`(약 6.5MB)는 진행 중인 B001 감사의 산출물이다. 삭제 전에 감사 작업이 끝났는지 여쭌다.
- 일반화: `ops/`, `backup/`, `sffwiki/`, `.env.example`의 `/home/ubuntu/...` 경로, 운영 도메인, 관리자 이메일을 예시 값과 환경 변수로 바꾼다.
- fixture: 수집용 DCInside HTML과 그 테스트 삭제, `registration_gallog_*.html`을 가상 HTML로 교체, `test_plugin_request_log.py:15`의 IP를 문서용 대역으로 교체
- CI: `permissions:` 블록 추가, action을 SHA로 고정
- `shared/product_projection.json` 3벌 중 `filter-extension` 사본이 빠지므로 동기화 검사를 2벌 기준으로 고친다.

저장소 작업(되돌리기 어려우므로 **이 부분은 자동 진행하지 않고 실행 직전에 확인을 받는다**):

1. 현재 저장소 전체를 비공개 미러로 보존한다(롤백 지점).
2. `filter-extension/`을 이력과 함께 새 비공개 저장소로 추출하고, 서버의 필터 배포 절차를 새 저장소 기준으로 고친다.
3. `git filter-repo`로 `filter-extension/`, `archive/`, 실제 데이터 fixture, 삭제한 보고서를 이력에서 지우고 개인 이메일 작성자 14개 커밋을 noreply 주소로 바꾼다.
4. 재작성한 이력에서 비밀값·개인정보·서버 경로를 다시 검색한다.
5. 강제 푸시한다. 열린 PR이 없어야 하고, 서버의 옛 체크아웃은 쓰지 않는다(릴리스는 `git archive` 방식이라 영향 없음).
6. 저장소 공개 전환은 사용자가 GitHub에서 직접 한다.

## 하지 않는 것

- `frontend/` 내부 리팩토링, 이미지 상태 기계 재설계, 쓰는 테이블의 이름·열 변경
- 정책·스키마 버전 변경, 공개 위키 문서 수정
- `audits/` 품질 원장 로직 변경
- ORM·새 프레임워크 도입

## 검증

- **보존 단계(1·2·7~10·12·13):** 계약 fixture diff 없음, 해시 고정 테스트 통과, 전체 테스트 통과
- **변경 단계(3~6·11):** PR 본문에 제거한 도구·테이블·테스트 수를 적고, 병합 전 확인 항목의 운영 조회 결과를 붙인다
- **배포마다:** 백업 → 새 이미지를 백업 사본에서 시험 → 교체 → "배포 후 공통 확인" 6개 항목. 계약이 바뀐 단계는 ChatGPT metadata Refresh를 안내한다
- **끝:** 모듈 수·줄 수·도구 수·함수 안 import 수·테스트 수를 시작 기준선과 비교해 보고한다

## 진행 방식과 보고

- 단계마다 `main`에서 브랜치를 만들고, CI 통과 후 병합·배포한다. 한 단계의 운영 확인이 끝나야 다음 단계를 시작한다.
- 각 단계가 끝나면 무엇이 바뀌었는지, 운영 확인 결과, 다음 단계를 보고한다.
- 멈춰서 여쭙는 경우: 병합 전 확인 항목이 예상과 다를 때, 14단계의 저장소 작업, `docs/audits` 삭제, 11단계의 미처리 고아 작업
- 롤백: 코드는 이전 릴리스 디렉터리로 되돌리고, DB는 단계 전 백업을 복원한다.