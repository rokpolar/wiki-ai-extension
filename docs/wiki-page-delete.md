# MCP 문서 삭제

`delete_wiki_page`는 사용자가 명시적으로 지정한 일반 이름공간(0) 문서 한 개를 삭제한다.
기능 구현·검토, 중복 문서 발견, 제목 이동, Backfill 요청은 실제 삭제 승인이 아니다.
보류한 제품을 자동으로 삭제하지 않는다.

## 호출 계약

`get_wiki_page`로 실제 원본의 제목·`page_id`·`revision_id`를 먼저 읽는다.
아래 예시는 사전 점검이며, ID와 제목은 실제 조회한 값으로 바꿔야 한다.
기본값 `dry_run=true`는 조회만 하고 CSRF 토큰 조회나 삭제 POST를 하지 않는다.
실제 삭제는 정확한 문서에 대한 사용자 요청이 있을 때만 `dry_run=false`로 실행한다.

```json
{
  "page_title": "삭제가 승인된 문서",
  "expected_page_id": 123,
  "base_revision_id": 456,
  "reason": "사용자가 승인한 구체적인 삭제 사유",
  "dry_run": true
}
```

MCP 호스트의 쓰기 권한 정책을 적용한다. 별도 승인 Boolean은 없으며,
OAuth `wiki:write`, 연결 계정의 현재 로그인 정체·실제 MediaWiki `delete` 권한을
사전 점검에도 요구한다. 앱의 관리자 표지만으로 Wiki 권한을 대신하지 않는다.
`readOnlyHint=false`, `destructiveHint=true`, `idempotentHint=false`로 등록한다.

서버 정규화 제목을 사용하며, 없는 문서, 다른 page ID/revision,
불완전한 ID·revision·본문 조회, 파일·토론·틀 등 일반 이름공간 밖의 대상은 거부한다.
리다이렉트는 지정한 ID의 페이지 자체만 삭제한다. 연결 대상은 따라가지 않는다.
실행은 사용자 쿠키와 CSRF, `assert=user`, `assertuser=<연결 계정>`을 붙인
`action=delete`, `pageid=<검증한 ID>` POST 한 번이다. 토론·하위 문서·파일 삭제,
감시 목록 변경 및 별도 편집 요청은 수행하지 않는다.

## 결과 확인과 복구 경계

- `status=ready`, `ready=true`, `deleted=false`: 사전 점검만 통과했다.
- `status=deleted`, `deleted=true`, `verified=true`: 삭제 응답의 제목과 양수 `log_id`를
  확인하고, 제목과 원본 page ID를 각각 다시 조회하여 둘 다 명시적으로 없는 상태임을 확인했다.
- `status=delete_outcome_unknown`, `deleted=null`, `verified=false`: POST 응답 유실,
  서버 내부 오류, 응답·로그 ID 불완전, 삭제 후 읽기 실패, 문서 재생성 또는 남은 ID 등이다.
  이미 삭제됐을 수 있다. 알려진 삭제 로그 ID는 응답에 남기며, 자동 재시도하거나
  “변경 없음”으로 보고하지 않는다. 정확한 제목·원본 ID·삭제 로그를 읽고 먼저 확인한다.
- 명확한 인증/권한 거부와 `missingtitle`, `nosuchpageid`, `badtoken`, `invalidtitle` 같은
  API 거부는 오류로 처리하고 자동 재시도하지 않는다. 중복 실행 때 대상이 없거나
  다른 ID로 재생성됐으면 새 삭제 POST를 보내지 않는다.

[MediaWiki 삭제 API](https://www.mediawiki.org/wiki/API:Delete)는 `baserevid` 조건을 제공하지 않는다.
ID/revision 검사는 원자적 잠금이 아닌 사전 검사다. 검사 뒤 편집이 생기면 새 revision도
삭제 대상에 포함될 수 있고, 동시 이동 시 같은 ID의 바뀐 제목이 삭제될 수 있다.
ID를 사용하므로 같은 제목에 재생성된 다른 문서를 임의로 삭제하지 않는다.
실제 운영 삭제는 편집·이동·게시 작업이 겹치지 않는 통제된 시간에 별도로 승인받아 수행해야 한다.

문서 삭제는 공개 문서와 그 공개 이력의 접근을 바꾸는 작업이다. MediaWiki가 보관하는 삭제 이력의
복구는 별도 권한과 승인으로 `undelete`를 수행하는 작업이며 이 도구는 복구를 실행하지 않는다.
불확정 결과에서 자동 복구하거나 빈 문서를 재생성하지 않는다.

로컬 SQLite의 Canonical ID·별칭·Record·Draft·이미지/Work 큐·게시 영수증·기존 이력을
삭제하거나 수정하지 않는다. 따라서 기존 게시 완료 상태와 과거 제목·revision도 남는다.
이 상태를 현재 Wiki 문서 존재의 증거로 사용하지 않는다. 대기 중 게시 작업은 중단·재검토하고,
복구·재게시·큐 상태 정리는 별도 사용자 범위에서 다룬다. 이 도구 자체는 작업 큐를 취소하지 않는다.

## 검증과 운영 범위

`backend/tests/test_page_deletions.py`는 실제 HTTP를 차단한 fixture에서 기본 무변경,
계정·권한·OAuth scope, ID/revision 충돌, 리다이렉트 비추적, 이름공간 제한,
불완전한 조회·응답, 권한 변경, 응답 유실·내부 오류·검증 실패, 재생성·중복 실행,
기존 로컬 SQLite 이력 파일의 바이트 불변성을 검사한다.

```sh
cd backend
.venv/bin/pytest -q
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python ../scripts/check-product-projection.py
```

fixture 테스트는 실제 삭제 또는 복구 성공의 증거가 아니다. 이번 구현에서는 실제 삭제·이동,
운영 Wiki/DB 접근·변경, 서버 배포·재시작을 수행하지 않는다. 나머지 11개 제품은 계속 보류한다.
서버와 호스트에 도구를 노출하려면 별도로 승인된 배포와
[도구 정의 새로고침](plugin-tool-refresh.md)이 필요하다.
