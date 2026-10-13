# Wiki AI Extension

텍스트·이미지를 받아 미디어위키(sffwiki) 문서를 AI로 작성·수정하는 도구입니다.
공개 URL: `https://sffwiki.org/ai-extension/`

## 구조

```
브라우저(Svelte SPA) → FastAPI(/api) → Celery(Redis) → OpenRouter → MediaWiki
                                     ↘ 가입 자동 승인(registration 큐)
```

| 경로 | 내용 |
| --- | --- |
| `backend/app/api` | HTTP 라우터 (`/api/*`, `/health`, SPA 화면 경로) |
| `backend/app/services` | 인증·권한, 호출 횟수 제한, 작업 등록/재시도, 틀 목록, 작업 상태 |
| `backend/app/tasks` | 문서 작업(생성·수정·디시 가져오기) Celery 태스크 |
| `backend/app/integrations` | MediaWiki(위키 상단 바, revision 확인 저장 포함), 디시인사이드, 외부 HTTP(SSRF 방어) |
| `backend/app/plugin` | ChatGPT MCP 플러그인 — OAuth(`auth_provider`, 로그인 화면 `login`, 등록 제한 `client_registration`), 위키 세션 확인(`sessions`), 도구(`tools`, 자료 읽기 `sources`), 요청 진단 로그(`request_log`, `redaction`) |
| `backend/app/storage` | Redis 저장소 (작업 기록, 임시저장, 사용량, 운영자 로그) |
| `backend/app/registration` | 디시 갤러리 글 기반 신규 가입 자동 승인 |
| `backend/app/core` | 설정(`config.py`), Redis 클라이언트, Redis 키 목록(`keys.py`), 오류 타입 |
| `frontend/src` | Svelte 5 UI (`pages/`, `components/`, 상태 모듈 `lib/*.svelte.js`) |
| `backend/static/ui` | UI 빌드 결과 (git에 커밋) |
| `tools/` | 위키 틀·페이지를 만드는 일회성 운영 스크립트 |
| `ops/`, `backup/`, `sffwiki/` | 서버 운영·백업 스크립트, 위키 설정 예시 |

## ChatGPT 플러그인 (MVP)

기존 AI Extension과 별도로 ChatGPT가 직접 추론·문서 작성을 담당하는 원격 MCP 플러그인을 제공합니다.

```
ChatGPT 모델 + 웹 검색
        ↓
https://sffwiki.org/mcp
        ↓
MCP 도구 서버 ── Redis(OAuth 세션)
        ↓
     MediaWiki
```

이 경로에서는 **OpenRouter를 호출하지 않습니다.** GPT가 텍스트·사진·웹 자료를 분석해
인포박스 필드와 MediaWiki wikitext를 만들고, 플러그인은 TemplateData 조회·현재 문서 조회·
파일 업로드·문서 저장 같은 위키 I/O만 수행합니다. 기존 `/ai-extension/` 웹 UI와
OpenRouter 기반 작업 큐는 그대로 유지됩니다.

### 단일 제품 draft-only 처리 (MCP 0.5.0)

전체 MCP 초안은 `/ai-extension/mcp-drafts`에서 관리한다. 승인과 게시 버튼은 별개이며, MCP 승인 채널이 없으면 같은 계정의 웹 승인으로 이어진다. 자세한 계약은 [초안 승인·게시 문서](docs/draft-publication.md)를 참고한다.

Excel seed의 한 제품은 `get_single_product_workflow`로 최신 계약을 읽고,
Product Record 저장 → 연결된 비공개 Draft 저장 → `complete_product_draft`의 Preview 검증으로 처리합니다.
`get_product_draft_status`로 중단 단계를 확인하고, Record 갱신은 비교 hash를 사용합니다.
문단 patch, 오류·검토 상태, API 예제와 DB 복사본 마이그레이션은
[단일 제품 파이프라인 문서](docs/single-product-pipeline.md)를 참고하세요.
실행 기록의 누락 유형은 [seed 분석 보고서](docs/seed-pipeline-findings.md)에 정리했습니다.

### 문서 생성 흐름

1. GPT가 `list_wiki_templates` / `get_wiki_template`로 사용할 틀과 TemplateData를 확인합니다.
2. 사용자가 준 텍스트·사진 또는 URL의 실시간 자료를 GPT가 분석합니다.
3. GPT가 `fields`와 `body_wikitext`를 작성합니다.
4. 사용자가 저장을 의도한 경우 `create_wiki_page`를 호출합니다.
5. 대표 사진·갤러리 사진은 ChatGPT 파일 입력을 통해 사용자 권한으로 위키에 업로드합니다.

디시인사이드 글 링크는 `read_dcinside_post`가 제목과 본문을 추출합니다. 그 밖의 URL은
ChatGPT의 웹 기능으로 읽고, 서버에서 본문을 직접 가져와야 할 때만 `fetch_source_url`을 씁니다.
사용자가 만들라고 하면 새 문서를 만들고, 고치라고 하면 기존 문서를 수정합니다.

### 문서 수정 흐름

문서 수정은 단순 덮어쓰기가 아니라 revision lock을 사용합니다.

1. `get_wiki_page`가 현재 전체 wikitext, `revision_id`, 섹션 목록을 반환합니다.
2. GPT가 본문의 섹션을 보고, 새 정보를 주제와 맞는 섹션 안에 넣습니다. 관련 없는 문단은 그대로 둡니다.
3. `update_wiki_page(page_title, base_revision_id, new_wikitext)`로 저장합니다.
4. 읽은 뒤 다른 사용자가 먼저 편집했다면 revision이 달라져 저장을 거부합니다. GPT가 최신 문서를 다시 읽고 수정안을 재적용해야 합니다.

### SFFWiki 인증

ChatGPT 대화에 SFFWiki 비밀번호를 전달하지 않습니다. 플러그인 연결 시
`sffwiki.org`의 OAuth 로그인 화면에서만 위키 아이디·비밀번호를 입력하고,
서버가 기존 MediaWiki `clientlogin`으로 검증합니다. 비밀번호는 저장하지 않으며,
로그인 결과인 MediaWiki 세션 쿠키만 OAuth access/refresh token과 함께 Redis에 서버 측으로 보관합니다.

기존 승인 정책도 재사용하여 `pending` 사용자는 차단하고 승인된 `user` 그룹만 연결할 수 있습니다.

### 배포

1. `sffwiki.org`의 HTTPS 서버에서 `/mcp`, OAuth 경로와 `/.well-known/` 경로를 `127.0.0.1:49218`로 reverse proxy합니다. 별도 호스트를 쓸 경우 `ops/nginx-chatgpt-plugin.conf.example`을 참고하고 `PLUGIN_PUBLIC_URL`도 그 호스트로 변경합니다.
2. `.env`에 `PLUGIN_PUBLIC_URL=https://sffwiki.org`를 설정합니다.
3. `docker compose up -d --build plugin redis`로 MCP 서비스를 실행합니다.
4. ChatGPT 개발자 모드에서 `https://sffwiki.org/mcp`를 연결해 OAuth 로그인을 테스트합니다.

Plugin Creator용 패키지 메타데이터는 `chatgpt-plugin/plugin.json`,
원격 MCP 설정은 `chatgpt-plugin/mcp.json`에 있습니다.
`.codex-plugin/plugin.json`과 `.mcp.json`은 기존 Codex 호환 설정입니다.

### 요청 로그

플러그인은 요청마다 요약 한 줄을 `docker compose logs plugin`에, 헤더·본문·판단 근거(`notes`)를 담은
상세 기록을 `plugin_log_data` 볼륨의 `requests.jsonl`(20MB × 5개 순환)에 남깁니다. 비밀번호는 남기지 않고,
client secret·code·토큰·transaction은 `sha256` 앞 12자리와 길이만 남깁니다. 컨테이너 헬스체크는 제외합니다.

```bash
docker compose exec plugin tail -n 50 /data/plugin_logs/requests.jsonl
```

## 권한

- 위키 계정으로 로그인합니다 (아이디·비밀번호 또는 브라우저의 위키 로그인 쿠키).
- `pending` 그룹 사용자는 운영자 목록에 있어도 사용할 수 없습니다.
- 위키에서 계정 상태를 확인할 수 없으면 요청을 거부합니다(503).
- 운영자는 `sysop`·`bureaucrat` 그룹이거나 `ADMIN_USERNAMES`에 있는 사용자입니다. 운영자만 디시 가져오기, 실패 대기열, 대시보드를 쓸 수 있습니다.
- 로그인 시도는 IP·계정별로, 문서 작업은 사용자별로 횟수를 제한합니다 (`*_RATE_LIMIT`). Redis에 닿지 않으면 요청을 거부합니다.
- 화면 맨 위에는 위키 대문의 Vector 상단 바를 그대로 가져와 씁니다. 검색, 사용자 메뉴, 로그아웃, 테마는 위키 기능을 따릅니다.

## 로컬 개발

```bash
# 백엔드 (Python 3.11)
cd backend
python3.11 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
cp ../.env.example .env        # MW_SITE_URL, OPENROUTER_API_KEY 등 입력
.venv/bin/uvicorn app.main:app --reload            # http://127.0.0.1:8000
# macOS에서는 기본 prefork 풀이 동작하지 않으므로 --pool=solo를 쓴다
.venv/bin/celery -A app.celery_app worker -Q celery,registration --pool=solo

# 프런트엔드 (Node 22) — /api·/static은 8000번 백엔드로 프록시된다
cd frontend
npm ci
npm run dev
```

Redis가 필요합니다. 로컬에서는 `docker run -p 6379:6379 redis:7-alpine`으로 띄우면 됩니다.

## 테스트·검사

```bash
cd backend && .venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/pytest -q
cd frontend && npm run check && npm test && npm run build
```

- 백엔드 테스트는 Redis·위키·네트워크 없이 돌아갑니다 (fakeredis, 실제 HTTP 요청은 차단).
- CI(`.github/workflows/ci.yml`)는 위 명령을 모두 실행합니다. 커밋된 `backend/static/ui`가 소스와 다르면 실패합니다.

## UI 배포

UI를 고쳤으면 `frontend`에서 `npm run build`를 실행하고, 바뀐 `backend/static/ui`를 함께 커밋합니다.
빌드 결과는 매번 같게 나오며 해시 파일명을 씁니다.

- `/static/ui/assets/*`: 1년간 캐시합니다 (`immutable`).
- `index.html`: 요청할 때마다 브라우저가 재검증합니다 (`no-cache`).

화면 경로를 추가하면 `frontend/src/lib/routes.js`와 `backend/app/api/spa.py`의 `SPA_ROUTES`를 함께 고칩니다.

## 서버 실행

`docker compose up -d --build`로 실행합니다.

| 서비스 | 역할 |
| --- | --- |
| `api` | 웹 서버. `127.0.0.1:49215`로만 열리고, 호스트의 nginx가 `/ai-extension/`으로 프록시합니다. |
| `worker` | 문서 작업 |
| `registration_worker` | 가입 자동 승인 |
| `beat` | 주기 작업 스케줄러 |
| `redis` | 큐·저장소 |

코드는 `./backend`를 컨테이너에 마운트해서 씁니다. 코드를 바꾼 뒤에는 `docker compose restart`를 실행합니다.

## 설정

전체 목록과 기본값은 `backend/app/core/config.py`, 예시는 `.env.example`에 있습니다. 주요 설정은 다음과 같습니다.

| 이름 | 설명 |
| --- | --- |
| `MW_SITE_URL` / `MW_PUBLIC_URL` | 서버가 접속할 위키 주소 / 브라우저용 공개 주소 |
| `OPENROUTER_API_KEY`, `AI_MODEL`, `AI_MODEL_FALLBACK` | 문서 작업용 모델 (429면 fallback으로 전환) |
| `REDIS_URL` | 앱 데이터·세션·Celery 공용 Redis |
| `AI_EXTENSION_BASE_PATH` | 공개 경로 접두사 (예: `/ai-extension`) |
| `ADMIN_USERNAMES` | 추가 운영자 (쉼표 구분) |
| `PAGE_CONFLICT_POLICY` | 같은 제목 문서가 있을 때: `reject`·`suffix`·`append`·`overwrite` |
| `USER_JOB_RATE_LIMIT`, `LOGIN_*_RATE_LIMIT` 등 | 호출 횟수 제한 |
| `AUTO_APPROVAL_*`, `MW_APPROVAL_*` | 가입 자동 승인 (처음에는 `AUTO_APPROVAL_DRY_RUN=true`). 실제 승인에는 userrights 권한이 있는 Bot Password가 필요합니다. |

## API 요약

모든 API는 `/api` 아래에 있습니다. 오류 응답은 항상 `{"error": "메시지", "code": "코드"}` 형태입니다.

| 엔드포인트 | 설명 |
| --- | --- |
| `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me` | 로그인 세션 |
| `POST /api/generate`, `POST /api/append`, `POST /api/dcimport`(운영자) | 작업 등록 → `task_id` |
| `GET /api/tasks/{task_id}` | 작업 진행 상태 (본인 작업만) |
| `GET /api/templates`, `GET /api/pages`, `GET /api/limits` | 틀 목록, 문서 제목 검색, 입력 제한 |
| `/api/drafts` | 임시저장 (생성용·수정용 따로 관리) |
| `/api/admin/queue/*` | 실패 작업 목록·재시도·삭제 |
| `/api/admin/dashboard/*` | 호출량 통계, 작업 기록, 로그 |
| `GET /api/wiki-chrome/header` | 위키 상단 바 HTML (위키 로그인 쿠키 반영) |
| `GET /health` | 헬스 체크 (인증 없음) |

## 운영 도구

```bash
cd backend
.venv/bin/python -m app.cli.approval_check <data-uid>   # 갤로그 활동량 확인
.venv/bin/python -m app.cli.migrate_redis_keys          # 리팩토링 전 Redis 키 이름을 새 이름으로 이전 (1회)
```

`tools/`의 스크립트:

- `audit_part_templatedata.py`, `create_tabletpc_wiki_pages.py`: `backend`에서 `.venv/bin/python ../tools/<스크립트>`로 실행하며 `backend/.env`의 위키 설정을 씁니다. `create_tabletpc_wiki_pages.py`는 Bot Password 계정(`MW_APPROVAL_*`)이 필요합니다.
- `create_review_wiki_pages.py`, `setup_dev_journal_pages.py`: 서버에서 `sffwiki` 컨테이너에 직접 명령을 실행합니다.

### 대표 이미지 업로드 정책과 검증

사진 업로드는 ChatGPT의 write-action 보호를 사용하며, 검증된 외부 이미지 업로드는
MCP elicitation에 의존하지 않습니다. 출처 표시는 재사용 허가를 대체하지 않습니다.
[라이선스 정책](docs/image-license-policy.md),
[변경 이유·migration·회귀 테스트 및 실제 ChatGPT 확인 절차](docs/image-upload-change.md),
[배포 후 Plugin Refresh](docs/plugin-tool-refresh.md)를 참조하세요.
