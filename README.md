# AutoDocs

텍스트·이미지·지시사항을 입력하면 AI가 미디어위키 틀(Template) 필드를 추출하고 위키 문서를 자동 생성·업로드하는 서비스입니다.

## 아키텍처

```
브라우저(UI) → FastAPI → Celery(Redis) → OpenRouter AI → MediaWiki
```

## 사전 요구사항

- Docker & Docker Compose
- [OpenRouter](https://openrouter.ai/) API 키
- (선택) 미디어위키 봇 계정 — 없으면 Mock 모드로 동작

## 빠른 시작

```bash
# 1. 환경 변수 설정
cp .env.example .env
# .env 파일을 열어 OPENROUTER_API_KEY 등을 입력

# 2. 실행
docker compose up --build

# 3. 접속
# 테스트 UI: http://localhost:49215
# API 문서:   http://localhost:49215/docs
```

## 환경 변수

| 변수 | 필수 | 설명 |
|------|------|------|
| `OPENROUTER_API_KEY` | ✅ | OpenRouter API 키 |
| `AI_MODEL` | | 사용할 AI 모델 (기본: `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`) |
| `OPENROUTER_RETRY_DELAY_SEC` | | OpenRouter 실패 시 재시도 간격 초 (기본: `10`) |
| `MW_SITE_URL` | | 위키 API URL (예: `https://wiki.example.com/w/`) |
| `MW_BOT_USERNAME` | | 봇 사용자명 |
| `MW_BOT_PASSWORD` | | 봇 비밀번호 |
| `MOCK_MODE` | | `true`면 미디어위키 업로드 생략 |
| `PAGE_CONFLICT_POLICY` | | `reject` / `suffix` / `append` / `overwrite` |

MW 설정이 placeholder이거나 `MOCK_MODE=true`이면 실제 위키 업로드 없이 Mock URL을 반환합니다.

## API

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/health` | Redis 연결 상태 확인 |
| `GET` | `/templates` | 미디어위키 틀 목록 + 로컬 스키마 (병합) |
| `POST` | `/generate` | 문서 생성 작업 큐 등록 (틀 기반) |
| `POST` | `/import/dcinside` | 디시인사이드 글 URL → 위키 문서 import |
| `GET` | `/status/{task_id}` | 작업 상태·결과 조회 |
| `GET` | `/dcimport` | 디시 import 테스트 UI |

### POST /import/dcinside (application/json)

- `url` (필수): `gall.dcinside.com` 디시 글 URL
- `instruction` (선택): AI 추가 지시
- `page_title` (선택): 위키 제목 강제

### POST /generate (multipart/form-data)

- `text` (필수): 원본 설명
- `template_name` (필수): 미디어위키 틀 이름
- `page_title` (필수): 저장할 위키 문서 제목
- `instruction` (선택): AI 추가 지시사항
- `images` (선택): 참고 이미지, 최대 4장

## 로컬 테스트 (Docker 없이)

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest
```

## 프로젝트 구조

```
autodocs/
├── backend/
│   ├── main.py           # FastAPI API
│   ├── worker.py         # Celery 작업
│   ├── config.py         # 설정
│   ├── wikitext.py       # 위키텍스트 변환
│   ├── ai_client.py      # OpenRouter 호출
│   ├── mediawiki_client.py
│   ├── template_loader.py
│   └── templates/schemas.json
├── docker-compose.yml
└── .env.example
```
