# MCP 문서 제목 이동

`move_wiki_page`는 사용자가 지정한 기존 제목에서 새 제목으로 일반 문서 한 개를 이동한다.
인포박스 Backfill이나 Canonical Product ID 마이그레이션과 별도 작업이다.
사용자가 코드 구현·검토만 요청한 경우에는 호출하지 않는다.

## 호출 계약

1. `get_wiki_page`로 실제 원본의 `page_id`, `revision_id`, 제목을 읽는다.
2. 사용자가 지정한 두 제목과 이동 사유로 아래 사전 점검을 호출한다.
3. 실제 이동이 승인된 경우에만 같은 인자에 `dry_run=false`를 명시한다.
   MCP 호스트의 쓰기 작업 권한 정책도 적용된다. 별도 승인 Boolean은 없다.

```json
{
  "page_title": "기존 제목",
  "new_title": "승인된 새 제목",
  "expected_page_id": 123,
  "base_revision_id": 456,
  "reason": "사용자가 승인한 제목 정리",
  "dry_run": true
}
```

ID는 예시다. 기본값 `dry_run=true`는 조회만 하며 CSRF 토큰 조회나 이동 POST를 하지 않는다.
사전 점검도 `wiki:write`와 연결 계정의 현재 MediaWiki `edit`, `move` 권한을 요구한다.
도구는 `readOnlyHint=false`, `destructiveHint=true`, `idempotentHint=false`로 등록한다.

원본·대상 제목은 MediaWiki 정규화 결과로 비교한다. 일반 이름공간(0)만 지원하며,
없는 원본, 리다이렉트 원본, 다른 page ID/revision, 기존 대상(리다이렉트 포함),
읽을 수 없는 본문·revision은 이동 전에 거부한다. 다른 이름공간이나 여러 문서를 한 번에
이동하는 인자는 제공하지 않는다.

실행은 사용자 쿠키·CSRF 토큰과 `assert=user`, `assertuser=<연결 계정>`을 붙인
`action=move`, `fromid=<확인한 page ID>` POST 한 번이다.
기존 제목에는 리다이렉트를 남긴다. 토론·하위 문서 이동, 리다이렉트 억제,
경고 무시 옵션을 보내지 않으며 감시 목록도 바꾸지 않는다.
본문을 새 페이지에 복사하거나 기존 페이지를 삭제하는 방식은 사용하지 않는다.

## 결과와 동시 작업 한계

- `status=ready`, `ready=true`, `moved=false`: 사전 점검만 통과했다.
- `status=moved`, `moved=true`, `verified=true`: 응답의 두 제목과 이동 후 대상의
  page ID·전체 본문 SHA-256, 원래 제목의 리다이렉트 및 실제 연결 대상을 확인했다.
  반환하는 `revision_id`는 이동 후 조회한 최신 revision이며, 이동으로 새 revision이
  생길 수 있어 기존 revision과 같다고 가정하지 않는다.
- `status=move_outcome_unknown`, `moved=null`, `verified=false`: POST 응답 유실,
  읽기 실패, 제목·ID·본문·리다이렉트 불일치다. 이미 이동됐을 수 있으므로 자동 재시도하거나
  “변경 없음”으로 보고하지 않는다. 두 제목, page ID, MediaWiki 이동 로그를 조회해 확인한다.
  권한 거부·명확한 API 충돌 오류는 그대로 실패로 처리한다.

[MediaWiki 이동 API](https://www.mediawiki.org/wiki/API:Move)는 `baserevid` 조건을 지원하지 않는다.
따라서 revision/대상 존재 검사는 사전 검사이며 원자적 잠금이 아니다. 검사 뒤 편집이 발생하면
이동 후 본문 대조에서 불확정 결과가 될 수 있다. 검사 뒤 대상 리다이렉트가 만들어지면
MediaWiki 자체 규칙으로 이동이 허용될 수도 있다. 사전 점검 성공만으로 동시 작업 안전성을
확정하지 않는다. 실제 운영 이동은 다른 편집·게시 작업과 겹치지 않는 시간에 수행하고,
불확정 결과에서 임의 역이동이나 삭제로 복구하지 않는다.

## 저장 이력 및 배포 경계

이 도구는 로컬 SQLite에 쓰지 않는다. Canonical Product ID, 별칭, Record,
Draft, Work/이미지 큐, 게시 영수증과 과거 제목·revision을 변경하지 않는다.
이전 제목의 리다이렉트가 과거 링크를 연결하지만 저장된 제목 자체는 갱신되지 않는다.
대기 중인 편집은 새 제목·최신 revision과 현재 Record를 다시 준비·검증해야 한다.
이동은 Draft 게시나 Work 완료를 뜻하지 않는다.

이번 구현 검증은 네트워크 차단 fixture에서만 수행한다. 실제 페이지 이동,
운영 Wiki/DB 변경, 서버 배포·재시작은 수행하지 않는다. 기존 보류 11개 제품도 그대로 보류한다.
PR 병합만으로 현재 서버나 열린 MCP 대화에 새 도구가 나타나지 않는다.
별도로 승인된 배포 뒤 [도구 새로고침 절차](plugin-tool-refresh.md)에 따라
서버 `tools/list`와 호스트에 실제 노출된 도구 정의를 확인해야 한다.

## 회귀 검증 범위

`backend/tests/test_page_moves.py`는 네트워크 차단 상태에서 다음을 검사한다.
기본 사전 점검의 POST/토큰 조회 없음, 정규화된 제목 비교, 연결 계정·OAuth scope·실제
이동 권한, 원본 ID/revision, 없는 원본·리다이렉트·이름공간·기존 대상 차단,
원본 조회 불완전성, POST 시 계정/권한 변경과 대상 생성 충돌,
응답 유실·비정상 응답·이동 후 조회 실패·ID/본문/리다이렉트 불일치,
중복 호출 차단, 조회 도구에서 받은 page ID로 이동 도구 호출, 로컬 DB 미생성을 확인한다.
기존 MCP 계약 해시는 유지하고 새 도구 계약만 추가한다.

실행 명령(저장소 `backend` 디렉터리):

```sh
.venv/bin/pytest -q
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python ../scripts/check-product-projection.py
```

fixture 통과는 실제 MediaWiki 이동 성공이나 운영 검증을 의미하지 않는다.
