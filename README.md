# Wiki AI Extension (+ sffwiki 설정)

텍스트·이미지·지시사항을 입력하면 AI가 미디어위키 틀(Template) 필드를 추출하고 위키 문서를 자동 생성·업로드하는 서비스입니다.

공개 URL: `https://sffwiki.org/ai-extension/`

GitHub: [rokpolar/wiki-ai-extension](https://github.com/rokpolar/wiki-ai-extension) (private)

## 레포 구조

```
backend/          FastAPI + Celery API
frontend/         Svelte UI 소스
backup/           MediaWiki + AI Extension 백업 스크립트·systemd
sffwiki/          MediaWiki Docker 설정·테마 (DB/이미지/extensions 제외)
scripts/          배포·마이그레이션 스크립트
docker-compose.yml
```

## 아키텍처

```
브라우저(UI) → FastAPI → Celery(Redis) → OpenRouter AI → MediaWiki
                      ↘ Redis 대기열 (실패 시 입력 보존 + 재시도)
```

## AI Extension 빠른 시작

```bash
cp .env.example .env
# OPENROUTER_API_KEY 등 입력

docker compose up --build
# 로컬: http://localhost:49215
# 프로덕션: https://sffwiki.org/ai-extension/
```

## 프론트엔드 배포

```bash
./scripts/deploy-ai-extension-ui.sh
```

## sffwiki 설정

`sffwiki/` 디렉터리는 프로덕션 `/home/ubuntu/projects/sffwiki_docker` 의 설정 백업입니다. 자세한 내용은 [sffwiki/README.md](sffwiki/README.md), 백업 절차는 [backup/README.md](backup/README.md) 를 참고하세요.

## 대기열 (실패 시 입력 보존)

OpenRouter 실패 시 입력은 Redis 대기열(`ai_extension:queue:*`)에 7일간 보관됩니다.

- `GET /queue` — 내 대기열 작업 목록
- `POST /queue/{queue_id}/retry` — 저장된 입력으로 재실행

## 환경 변수

| 변수 | 설명 |
|------|------|
| `AI_EXTENSION_BASE_PATH` | 공개 URL 접두사 (예: `/ai-extension`) |
| `OPENROUTER_API_KEY` | OpenRouter API 키 |
| `QUEUE_JOB_TTL_SEC` | 대기열 보관 TTL (기본 7일) |

`.env`, `sffwiki/.env`, `LocalSettings.php` 는 Git에 올리지 마세요.
