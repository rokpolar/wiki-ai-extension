# SFFWiki MCP Extension

Codex 또는 ChatGPT Work의 모델로 SFFWiki 문서를 조사·작성하고, 요청에 따라 초안 저장 또는 게시까지 처리하는 MCP 서버입니다. 서버는 LLM을 호출하지 않습니다.

[GPT Web·Work·Codex 실행과 MediaWiki 전환](docs/automation-mediawiki-native.md) · [병렬 수집 실행·재개](docs/codex-collection-runner.md) · [데이터 내보내기](docs/codex-automation.md#병렬-실행과-수집-데이터)

## 활성 구성

- MCP: OAuth 인증, 위키 조회·외부 수집·문서 작업·자동화 관리 도구, 검증·게시·복구.
- 문서 자동화: GPT Web Firefox, GPT Work 원격 MCP, Codex 병렬 실행기를 분리하고 제품 목록·모드·서버 원장을 공유.
- 공용 초안: 새 실행기는 공개 `초안:` 문서를 사용하고 기존 비공개 초안과 이력을 보존.
- 사양 원본: 최신 위키 인포박스·구성·SKU, Cargo 조회 색인, PageForms 편집. DB는 조사·검증 스냅샷 보관.
- 외부 수집 worker: 일반 HTML·동적 페이지·PDF·이미지 표와 한국어·영어 OCR. 가입 승인 큐와 분리.
- 웹: `/ai-extension/mcp-drafts`, 로그인·위키 헤더, 운영자의 가입 자동 승인 로그.
- 수집: 제품 목록 기반 병렬 조사, 사실·출처·본문 보존, 자동 게시와 대표사진 보완 큐.
- Work: 원격 MCP 제품 배정·lease 갱신·체크포인트 복구·근거 기반 완료와 플러그인 작성 스킬.
- 가입 승인: 전용 Celery worker·Beat·SQLite 기록.
- Mac: 기본 3개 Codex 병렬 작업자, Excel seed 실행기, 체크포인트 재개와 검토 GUI.
- Work: 같은 Excel 허용 목록을 서버 큐로 가져와 MCP로 직접 처리하는 draft-only 경로(`work_import_seed`).

웹 OpenRouter 생성·수정·디시 가져오기는 [archive/web-ai](archive/web-ai/README.md)에, 갤러리 자동 실행은 [archive/mac-gallery-runner](archive/mac-gallery-runner/README.md)에 보관했습니다. 기존 작성 API는 `410 FEATURE_ARCHIVED`이며 기록·볼륨은 삭제하지 않습니다.

## 문서 작업

ChatGPT Web에서 “문서를 생성·작성·수정해줘”는 일반 본문 이름공간의 공개 작성입니다. `prepare_document`로 대상·계정·실행 의도를 고정하고, `validate_document`로 저장 없이 인포박스·본문을 검사한 뒤, `submit_document`로 게시하고 `get_document_submission`의 제목·URL·revision으로 완료를 확인합니다. 명시적 초안 요청만 draft이며, 검토·요약·자료 전달은 저장하지 않습니다. 별도 Product Record나 검토용 초안을 만들지 않습니다. 사용자 제공 데이터는 입력 근거로 구분하고, 선택 답변으로 사실·이미지 권리·쓰기 승인을 대신하지 않습니다. 여러 문서는 게시 완료·질문 대기·실패를 각각 집계합니다. 절차는 [Web 문서 게시](docs/web-document-publication.md)를 따릅니다.

제품은 `prepare_product(..., publication_intent="draft"|"publish", draft_backend="mediawiki")`로 계정·계약·기존 상태·중복 문서를 한 번에 받고 조사·작성 후 `submit_product(mode="publish"|"draft")`로 제출합니다. 서버가 저장·위키 미리보기·검증·요청한 게시·완료·임대를 처리합니다. 실행 시작 때 모드를 고정합니다. 정책은 실행당 한 번, 스키마는 범주당 한 번 전달합니다. `draft_reported`는 반환한 저장 방식의 초안 검증 완료이며 게시 성공은 실제 MediaWiki revision으로 확인합니다. 기존 입력의 기본값 legacy와 비공개 초안 경로는 유지합니다.

“작성해서 올려”라는 명시적 지시는 `mode="publish"`, “초안만”은 `mode="draft"`로 처리합니다. 통합 제출은 호스트의 도구 실행 확인을 사용하고 추가 서버 사전승인·반복 승인을 요구하지 않습니다. SFF 적합성 판정과 필수 검토 설명은 없으며 문체·구성은 비차단 경고입니다. 실제 계정 권한·핵심 출처·사양 충돌·내용 손실·리비전 검사는 유지합니다. 기존 `publish_wiki_draft`의 개별 문서 승인·웹 승인 경로는 호환용으로 유지합니다.

Web의 일반 문서 작성은 위의 공개 게시 흐름입니다. 직접 생성·수정은 사용자가 명시한 호환 작업과 승인된 이미지 전용 작업에만 사용하며, Draft/Work 완료 기록을 대신 만들지 않습니다. 직접 수정으로 위키 revision이 바뀌면 기존 Draft는 다시 비교해야 합니다.

`create_upload_preapproval`은 이름·입력을 호환용으로 남기되 `created=false`, `error_code=upload_preapproval_retired`를 반환합니다. 업로드 확인은 MCP 호스트가 담당합니다. 기존 승인 행은 보존하고 ID로 취소할 수 있으며, 새 문서용 게시 사전 승인은 별도로 유지합니다. 제품 추출의 필드 제안은 중앙 스키마 매핑을 사용하지만 검증된 Product Record가 아닙니다.

- [Web 문서 게시](docs/web-document-publication.md)
- [초안 승인·게시 계약](docs/draft-publication.md)
- [단일 제품 파이프라인](docs/single-product-pipeline.md)
- [이미지 권리 정책](docs/image-license-policy.md)
- [대표 이미지 확보와 백필](docs/photo-acquisition.md)
- [리팩토링 경계와 검증](docs/refactoring.md)
- [Excel 실행기](mac-chat-runner/README.md)
- [ChatGPT Work 실행·Excel 이관·예약 지침](docs/work-automation.md)
- [Codex 연결·Excel 문서 자동화](docs/codex-automation.md)
- [ChatGPT Work Excel seed 자동화](docs/work-seed-automation.md)
- [백업·복원](backup/README.md)

## 코드 경계

`plugin/tools.py`는 MCP 어댑터이며 저장 유스케이스는 `plugin/saving.py`, 검토는 `draft_management`, 게시·복구는 `publication`이 담당합니다. 웹도 같은 서비스를 사용합니다.

SQLite 연결·초기화는 `storage/pipeline.py`, 목록 배치 조회는 `storage/catalog.py`에 있습니다. 기존 테이블·ID·해시·승인·게시 이력은 보존합니다. 초기화는 DB 파일과 프로세스별 최초 연결에서 수행하며 프로세스 간 잠금을 사용합니다. 일반 조회마다 마이그레이션을 반복하지 않습니다. WAL을 사용하고 초기화 잠금은 초기화 구간에만 유지합니다. 목록은 접근 가능한 소유자를 먼저 확정하고 소유자별 정렬 인덱스로 조회합니다.

게시의 동기 HTTP·DB 작업은 AnyIO 스레드에서 처리하며 사람의 승인은 비동기로 기다립니다. 승인 후 revision·권한·Record 재검증과 게시 선점 트랜잭션은 유지합니다. 제품 제목 목록은 완전한 결과를 300초, 불완전한 결과를 30초 캐시하고 동시 갱신은 하나로 합칩니다. 후보 본문은 최대 50개씩 읽으며 불완전한 조회를 no-match로 처리하지 않습니다.

차단된 Work 항목은 자동 재개하지 않습니다. 서버 운영자가 원인과 연결 Draft의 게시 결과를 확인한 뒤, 같은 `PLUGIN_DB_PATH`를 사용하는 backend 환경에서 명시적으로 재개합니다. 진행 중이거나 결과가 불확실한 게시 시도가 있으면 먼저 그 시도를 확인해야 합니다.

```sh
python -m app.cli.work_queue requeue work_ID --operator 운영자명 --reason '원인 확인 및 조치 내용'
python -m app.cli.work_queue history work_ID
```

재개 상태는 기본 `discovered`이며 `--state unresolved` 또는 `--state eligible`도 가능합니다. 이전 차단 사유·오류·시도 횟수·Draft 연결은 복구 이력에 보존하고, 재개한 항목의 시도 횟수만 0부터 시작합니다. 이 CLI는 서버 접근 권한이 있는 운영자용이며 MCP 도구로 노출하지 않습니다.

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
backend/.venv/bin/python -m pytest -q mac-chat-runner/tests
node --test mac-chat-runner/tests/*.test.cjs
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
