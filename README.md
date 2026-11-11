# SFFWiki MCP Extension

Codex 또는 ChatGPT Work의 모델로 SFFWiki 문서를 조사·작성하고, 요청에 따라 초안 저장 또는 게시까지 처리하는 MCP 서버입니다. 서버는 LLM을 호출하지 않습니다.

## 활성 구성

- MCP: OAuth 인증, 위키 조회·외부 수집·문서 작업·자동화 관리 도구, 검증·게시·복구.
- 문서 작성: 제품과 일반 문서 모두 `prepare_document` → `validate_document` → `submit_document`로 처리하고 `get_document_submission`으로 결과 확인. 현재 MCP 도구는 37개입니다.
- 비공개 초안: SQLite에 저장하며 `list_wiki_drafts`·`get_wiki_draft`로 조회. 반환된 `management_url`의 웹 화면에서 수정·승인·게시.
- 사양 원본: 최신 위키 인포박스·구성·SKU, Cargo 조회 색인, PageForms 편집. DB는 조사·검증 스냅샷 보관.
- 출처 조회: `fetch_source_url`·`fetch_product_source`·`extract_product_for_template`로 일반 웹·제품 자료 조회와 필드 제안.
- 웹: 초안의 `management_url`, 로그인·위키 헤더, 운영자의 가입 자동 승인 로그.
- 데이터셋·사진 백필: `get_collection_dataset`·`get_photo_backfill`로 조회하며 이미지 작업의 목록과 통계는 `list_image_jobs`로 확인.
- 가입 승인: 전용 Celery worker·Beat·SQLite 기록.

웹 OpenRouter 생성·수정·디시 가져오기는 [archive/web-ai](archive/web-ai/README.md)에, 갤러리 자동 실행은 [archive/mac-gallery-runner](archive/mac-gallery-runner/README.md)에, Work·Excel seed·Codex 병렬 실행기와 운영자 큐 CLI는 [archive/work-automation](archive/README.md)에 보관했습니다. 기존 작성 API는 `410 FEATURE_ARCHIVED`이며 기록·볼륨은 삭제하지 않습니다.

## 문서 작업

ChatGPT Web에서 “문서를 생성·작성·수정해줘”는 일반 본문 이름공간의 공개 작성입니다. `prepare_document`로 대상·계정·실행 의도를 고정하고, `validate_document`로 저장 없이 인포박스·본문을 검사한 뒤, `submit_document`로 게시하고 `get_document_submission`의 제목·URL·revision으로 완료를 확인합니다. 명시적 초안 요청만 draft이며, 검토·요약·자료 전달은 저장하지 않습니다. 별도 Product Record나 검토용 초안을 만들지 않습니다. 사용자 제공 데이터는 입력 근거로 구분하고, 선택 답변으로 사실·이미지 권리·쓰기 승인을 대신하지 않습니다. 여러 문서는 모델이 문서별로 게시 완료·질문 대기·실패를 나눠 보고합니다. 절차는 [Web 문서 게시](docs/web-document-publication.md)를 따릅니다.

제품도 같은 문서 흐름을 사용합니다. 필요하면 `get_product_schema`·`normalize_product_record`로 입력을 확인하고, `find_matching_product_pages`에 제품 목록을 전달해 기존 문서를 찾습니다. 단일 제품은 목록에 1개를 넣습니다. 동결된 예전 제품 기록과 게시·초안 상태는 `get_product_draft_status`로 읽습니다.

명시적인 “초안만” 요청은 `submit_document(mode="draft")`로 비공개 저장합니다. 반환된 초안 ID로 `get_wiki_draft`를 호출하고 `management_url`에서 검토합니다. 게시 결과는 실제 제목·URL·양의 MediaWiki revision으로 확인합니다. 준비·검증·초안 저장만으로 게시 성공이라고 보고하지 않습니다.

Web의 일반 문서 작성은 위의 공개 게시 흐름입니다. 직접 생성·수정은 사용자가 명시한 호환 작업과 승인된 이미지 전용 작업에만 사용하며, Draft/Work 완료 기록을 대신 만들지 않습니다. 직접 수정으로 위키 revision이 바뀌면 기존 Draft는 다시 비교해야 합니다.

이미지 후보는 `register_external_image`로 등록하고 `review_image_candidate_rights`로 권리를 검토한 뒤 `upload_image_candidate`로 업로드합니다. 업로드의 호스트 확인은 이미지 권리 검사를 대신하지 않습니다. 제품 추출의 필드 제안은 중앙 스키마 매핑을 사용하지만 검증된 제품 기록은 아닙니다.

- [Web 문서 게시](docs/web-document-publication.md)
- [MCP 문서 제목 이동](docs/wiki-page-move.md)
- [MCP 문서 삭제](docs/wiki-page-delete.md)
- [초안 승인·게시 계약](docs/draft-publication.md)
- [이미지 권리 정책](docs/image-license-policy.md)
- [대표 이미지 확보와 백필](docs/photo-acquisition.md)
- [문서 품질 감사](docs/wiki-audit.md)
- [제품 품질 전수조사 Phase 2](docs/audits/product-quality/README.md)
- [리팩토링 경계와 검증](docs/refactoring.md)
- [백업·복원](backup/README.md)

## 코드 경계

`plugin/tools.py`는 MCP 어댑터이며 저장 유스케이스는 `plugin/saving.py`, 검토는 `draft_management`, 게시·복구는 `publication`이 담당합니다. 웹도 같은 서비스를 사용합니다.

SQLite 연결·초기화는 `storage/pipeline.py`, 목록 배치 조회는 `storage/catalog.py`에 있습니다. 기존 테이블·ID·해시·승인·게시 이력은 보존합니다. 초기화는 DB 파일과 프로세스별 최초 연결에서 수행하며 프로세스 간 잠금을 사용합니다. 일반 조회마다 마이그레이션을 반복하지 않습니다. WAL을 사용하고 초기화 잠금은 초기화 구간에만 유지합니다. 목록은 접근 가능한 소유자를 먼저 확정하고 소유자별 정렬 인덱스로 조회합니다.

게시의 동기 HTTP·DB 작업은 AnyIO 스레드에서 처리하며 사람의 승인은 비동기로 기다립니다. 승인 후 revision·권한·Record 재검증과 게시 선점 트랜잭션은 유지합니다. 제품 제목 목록은 완전한 결과를 300초, 불완전한 결과를 30초 캐시하고 동시 갱신은 하나로 합칩니다. 후보 본문은 최대 50개씩 읽으며 불완전한 조회를 no-match로 처리하지 않습니다.

## 로컬 개발과 검사

Python 3.11, Node 22와 Redis를 사용합니다. `.env.example`을 참고해 로컬 환경을 직접 설정하세요. 기존 `.env`를 덮어쓰지 마세요.

```sh
cd backend
python3.11 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn app.main:app --reload
# MCP는 별도 프로세스, 단일 worker
.venv/bin/uvicorn app.plugin.main:app --port 8001
# 가입 자동 승인만 소비
.venv/bin/celery -A app.celery_app worker -Q registration --pool=solo
```

```sh
cd backend
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pytest -q
cd ../frontend
npm ci
npm run check
npm test
npm run build
cd ..
```

UI 빌드 결과 `backend/static/ui`는 배포 계약상 추적합니다. 소스 변경 후 빌드 결과도 함께 반영합니다. archive는 활성 검사·빌드 대상이 아닙니다. 실행기 HTTP 테스트는 loopback 임시 포트 사용 권한이 필요합니다.

## 배포 경계

활성 서비스는 `api`, `plugin`, `redis`, `registration_worker`, `beat`입니다. 기존 Compose 프로젝트와 데이터 볼륨을 재사용합니다. API와 MCP는 `plugin_data`를 공유하며 MCP는 단일 worker로 실행합니다.

배포 전 백업·DB 사본 검증, 구형 문서 worker의 진행 중 작업 확인이 필요합니다. 구형 큐는 purge하지 않으며 가입 승인 worker가 대신 소비하지 않습니다. 제거된 worker가 있으면 이름을 확인해 별도로 중지해야 합니다. `down -v`나 volume prune은 사용하지 않습니다.

`PLUGIN_BUILD_COMMIT`을 실제 배포 커밋으로 주입하고 API·MCP를 함께 갱신합니다. 배포 후 헬스체크와 `get_profile`의 커밋·버전·도구 계약을 확인합니다.

## 메모리 제품군 필터

[메모리 배열·SKU 계약](docs/ram-family-specs.md)에 따라 다중 속도와 용량을 표시하며,
홈페이지의 메모리 필터는 실제 SKU 조합을 기준으로 검색한다. 필터 서비스의 활성 소스는
[filter-extension](filter-extension/README.md), 위키 틀·대문의 배포 원문은 `sffwiki/pages/`다.
