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
| `backend/app/integrations` | MediaWiki(위키 상단 바 포함), 디시인사이드, 외부 HTTP(SSRF 방어) |
| `backend/app/storage` | Redis 저장소 (작업 기록, 임시저장, 사용량, 운영자 로그) |
| `backend/app/registration` | 디시 갤러리 글 기반 신규 가입 자동 승인 |
| `backend/app/core` | 설정(`config.py`), Redis 클라이언트, Redis 키 목록(`keys.py`), 오류 타입 |
| `frontend/src` | Svelte 5 UI (`pages/`, `components/`, 상태 모듈 `lib/*.svelte.js`) |
| `backend/static/ui` | UI 빌드 결과 (git에 커밋) |
| `tools/` | 위키 틀·페이지를 만드는 일회성 운영 스크립트 |
| `ops/`, `backup/`, `sffwiki/` | 서버 운영·백업 스크립트, 위키 설정 예시 |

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
