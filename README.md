# Wiki AI Extension 

미디어위키 기반으로 텍스트와 이미지를 입력받아 위키 글을 작성하는 AI에이전트입니다
공개 URL: `https://sffwiki.org/ai-extension/`

## 아키텍처

```
브라우저(UI) → FastAPI → Celery(Redis) → OpenRouter AI → MediaWiki
                      ↘ Redis 대기열 (실패 시 입력 보존 + 재시도)
```
## 대기열

OpenRouter 호출 실패 시 입력은 Redis 대기열(`ai_extension:queue:*`)에 7일간 보관됩니다.

- `GET /queue` — 내 대기열 작업 목록
- `POST /queue/{queue_id}/retry` — 저장된 입력으로 재실행
