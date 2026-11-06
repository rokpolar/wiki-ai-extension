# MCP 초안 승인과 게시

일반 ChatGPT Web의 문서 생성·수정은 [Web 공개 게시 흐름](web-document-publication.md)을 사용한다.
미저장 후보를 검증하고 현재 대화에서 질문한 뒤 정식 문서에 게시한다. 아래 Draft 승인·관리
절차는 명시적 초안과 기존 Work/Codex/배치·레거시 클라이언트의 호환 경로다.

0.9.0의 `submit_product(mode="publish")`는 명시적 작성·게시 지시에 사용하는 통합 경로다.
호스트의 도구 실행 확인을 사용하고 추가 서버 사전승인·elicitation·웹 승인을 요구하지 않는다.
서버는 정확한 Draft/hash/계정에 묶인 `host_action` 감사 기록을 생성하며 실제 위키 권한·
검증·출처·리비전 검사와 원자적 게시 선점·응답 유실 복구를 유지한다.
`mode="draft"`는 게시하지 않는다. 아래 절차는 기존 `publish_wiki_draft` 호환 경로다.

P0 서버 버전은 0.4.1, 전체 관리 화면을 추가한 P1은 0.5.0이다. 편집 정책 2026-10-12.2와 제품 스키마 2026-10-12.1을 사용한다.

`draft_reported`는 비공개 초안 검토 완료이며 위키 게시가 아니다. 게시 성공은 실제 MediaWiki revision을 확인한 뒤에만 반환한다.

2026-10-20.1부터 `PLUGIN_AUTOMATION_EDIT_ACCOUNTS`에 명시된 검증된 계정은 기존 제품 문서를 전체 수정·자동 게시할 수 있다. 서버가 해당 문서·내용·Record·기준 revision에 묶인 `automation_policy` 승인 기록을 만들며 모델이 승인 Boolean을 제출하지 않는다. 연결된 Record가 없거나 대상 제목이 다른 경우, 신규 문서, 공식 사양 충돌과 검증 오류에는 이 권한이 적용되지 않는다. 그 외 계정은 아래 개별 문서 승인 절차를 사용한다.

문체·구성·관련 문서 근거는 경고이며 별도 source_review/검토 해명을 요구하지 않는다.
SFF 적합성은 판정하지 않는다. 웹 게시 준비도 같은 기준으로 판단하며 출처 연결·모델/버전 충돌·
실제 내용 손실·권한·hash·현재 revision을 확인한다. 구형 초안은 원문을 보존한 재검증이 필요하고,
통합 제출은 이를 내부에서 한 번 수행한다. 이미지 권리·파일 검사는 유지한다.

## 사용자 흐름

1. `get_wiki_draft`로 원문, Diff 대상, 저장된 검증과 `publish_readiness`를 조회한다.
2. 구형 정책이면 `revalidate_wiki_draft(draft_id, expected_content_hash, idempotency_key)`로 원문을 보존한 새 버전을 만든다. 검토 증거는 같은 원문과 Record에만 이어진다.
3. `publish_wiki_draft`는 지원되는 MCP elicitation 응답을 사용한다. 모델이 입력하는 승인 Boolean이나 토큰은 받지 않는다.
4. 승인 채널이 없으면 `approval_required`, `approval_url`, `approval_fallback_reason`을 반환한다. SFFWiki의 `/ai-extension/mcp-drafts`에서 같은 계정으로 로그인하고 원문과 Diff를 확인한다.
5. 웹의 ‘문서 승인’은 15분 동안 유효한 서버 승인만 기록한다. 별도 게시 버튼 또는 같은 Draft/hash의 MCP 재시도로 게시한다.
6. 모든 승인 경로가 비활성화되면 `approval_unavailable`과 전체 위키텍스트 및 MediaWiki 편집 URL을 제공한다. 기존 직접 생성·수정 도구를 승인 우회 경로로 사용하지 않는다.

웹 POST는 세션, 동일 Origin, 세션별 CSRF를 요구한다. 관리자는 다른 계정의 MCP 초안을 읽을 수 없다. 승인 URL의 요청 ID는 식별자이며 게시 권한을 가진 증명이 아니다.

기존 Draft 클라이언트의 문서 생성·수정은 아래 경로를 유지한다. 직접 생성·수정 도구는 명시적 직접 작업과 승인된 이미지 전용 작업의 호환 경로이며 Draft 게시 실패를 우회하지 않는다. 직접 편집은 Draft/Work 게시 이력을 생성하지 않는다. 그 결과 기존 Draft의 기준 revision이 달라지면 정상적인 stale 충돌로 다시 검토한다.

Work 항목에 Draft를 연결할 때는 동일 계정과 제품을 검사한다. `wiki:` 키는 실제 제목(밑줄과 공백은 동등), 제품 ID는 연결된 Record ID, `sku:` 키는 Draft에 묶인 Record 버전의 모델 번호·SKU와 일치해야 한다. 모호한 별칭은 자동 확정하지 않고 blocked 처리한 후 운영자가 확정한 제품 키로 등록한다. 게시 완료에는 동일 제목·내용 hash, `published` Draft 상태와 일치하는 양수 revision 원장이 필요하다. 나중에 Record가 바뀌어도 게시 당시 SKU는 해당 Record 이력으로 확인한다.

## 상태와 실패

실제 MCP 응답을 기다리는 동안만 `awaiting_approval`을 사용한다. 기능 미지원과 사용자 거절을 구분한다. 과거 대기 상태에 승인 근거가 없으면 `legacy_unknown`으로 표시한다.

게시 전에는 권한, 내용 hash, 현재 Record hash, 정책, 실제 검증 오류와 기준 revision을 다시 검사한다. 별도 검토 설명의 유무는 게시 조건이 아니다. 신규 페이지 미존재는 정상이다. 새 페이지가 생기거나 기존 revision이 달라지면 충돌이다.

SQLite가 Draft별 게시 시도를 원자적으로 확보한다. MediaWiki에는 신규 `createonly`, 수정 `baserevid`/`nocreate`, 두 경우 모두 계정 assertion을 보낸다. 응답 유실은 서버 시도 표식, 작성자 ID, 부모 revision, 내용 hash가 모두 같은 실제 revision으로만 복구한다. 같은 본문이 있다는 사실만으로 성공 처리하지 않는다. 불명확한 실패는 기본 60초 뒤 같은 시도를 재시도하며 승인 만료 시 다시 승인한다.

## Work·초안 정합성

`python -m app.cli.work_reconcile report`는 모든 Work 항목과 초안을 공개 문서·게시 원장과 비교합니다. 쓰기는 없습니다.

| 분류 | 뜻 |
|---|---|
| `ledger_published` | 연결 초안의 게시 원장에 실제 revision이 있다 |
| `published_elsewhere` | 다른 경로의 게시 원장에 revision이 있고, 항목을 정리해도 되는 조건을 모두 만족한다 |
| `open` | 공개 문서와 게시 기록이 없다 |
| `needs_review` | 판단할 수 없다. `blockers`에 이유가 있다 |
| `not_checked` | 위키를 읽지 못했다 |

같은 본문은 게시 증거가 아닙니다. 게시 원장의 양수 revision만 인정합니다.

`apply --operator NAME --reason TEXT`는 `published_elsewhere`만 삭제합니다. `awaiting_approval` 상태의 `gallery` 항목이고, lease가 없고, 연결 초안이 `mode=new`이며 게시·승인·게시 시도·버전 기록이 없고, 공개 문서가 원장 revision 이상일 때만 삭제합니다. 삭제 직전 쓰기 잠금 안에서 다시 검사하므로 두 번 실행해도 결과가 같습니다. 승인 상태는 바꾸지 않습니다.

삭제되는 행은 `work_items`, `drafts`, `draft_products`, `draft_completions`, `draft_fingerprints`입니다. 전체 내용은 삭제 전에 `work_item_recoveries.previous_json`(`to_state=retired`)에 남습니다. `product_records`, `dataset_snapshots`, `photo_backfill`은 제품 자료이므로 유지합니다. 실행 전 백업을 만듭니다.

`list_wiki_drafts`의 `stale_reasons`는 모든 stale 사유를 돌려줍니다. `stale_reason`은 호환을 위해 첫 사유만 유지합니다.

## 목록과 버전

`list_wiki_drafts`와 `GET /api/mcp-drafts`는 현재 계정의 전체 상태를 대상으로 최근 수정 순 20건을 반환한다. 최대 100건이며 상태, category, title, mode, ISO 8601 생성·수정일 범위와 실제 게시 완료 여부로 필터한다. `next_cursor`에는 같은 필터를 사용한다. cursor의 기준 시각 뒤에 바뀐 행은 새로고침에서 다시 조회한다. 위키 조회 실패는 `stale=null`이다. 제목/revision은 최대 50개씩 묶어서 조회하며, [MediaWiki 다중 페이지 조회 계약](https://www.mediawiki.org/wiki/API:Revisions)에 따라 단일 페이지 전용 `rvlimit`를 보내지 않는다.

`get_wiki_draft`는 본문, 원본 인포박스, Record와 출처, 검증, 승인·게시 이력과 연결된 전체 버전 계열을 반환한다. 게시 후 Record 연결 revision이 바뀌어 해시가 달라져도 이전 게시 기록은 유지된다.

`save_wiki_draft`의 `source_draft_id`와 `expected_content_hash`는 비교한 이전 버전을 지정한다. 본문·정책·Record·검증이 같으면 같은 초안을 재사용하고, 달라지면 새 ID를 만든다. 게시 완료 버전은 수정하지 않는다. 최신 위키 revision을 읽은 `mode=edit` 새 버전의 부모로만 참조할 수 있다. 복수의 독립된 초안 후보는 자동 병합·선택하지 않는다.

## 운영

설정: `PLUGIN_WEB_APPROVAL_ENABLED=true`, `PLUGIN_APPROVAL_TTL_SEC=900`, `PLUGIN_APPROVAL_TIMEOUT_SEC=60`, `PLUGIN_PUBLISH_RETRY_GRACE_SEC=60`.

API와 MCP 컨테이너는 기존 `plugin_data` 볼륨을 공유한다. API 컨테이너의 DB 경로도 `/data/plugin/plugin.sqlite3`이다. 기존 작성 폼 임시저장은 별도 저장소이다.

배포 전 SQLite backup API로 운영 DB를 복사한다. 새 코드로 다음을 실행한다.

```sh
python -m app.plugin.migrate_pipeline backup.sqlite3 migration-preview.sqlite3 --evidence-log requests.jsonl
```

사본의 행 수, Draft ID/본문/hash, Record 원문, 게시 원장과 무결성을 확인한다. 운영 DB에는 같은 추가 테이블만 만든다. `repair_approval_failures`는 로그의 정확한 실패 호출/hash에 대응하는 `awaiting_approval`만 복구하며 승인을 생성하지 않는다. 나머지 과거 대기 상태는 재확인 대상으로 둔다.

Compose 프로젝트 `wiki_ai_extension`과 기존 볼륨을 재사용하고 `PLUGIN_BUILD_COMMIT`을 주입한다. `frontend`에서 `npm run build`를 실행한 추적된 `backend/static/ui`를 포함한다. 헬스체크와 OAuth `get_profile`의 버전, commit, tool contract hash를 확인한다.

실제 ChatGPT 연결에서는 metadata Refresh 후 새 대화에서 상세·재검증 도구와 승인 경로를 확인해야 한다. mock/Inspector 성공은 실제 호스트 승인 성공의 증거가 아니다. 사람의 실제 웹 승인 없이 Meshlicious를 게시하지 않는다.

## 웹에서 위키 화면으로 검토·수정

`/ai-extension/mcp-drafts`에서 초안을 열면 위키텍스트 편집기와 SFFWiki의 실제
`action=parse` 결과가 나란히 표시된다. 작은 화면에서는 세로로 배치한다.
인포박스·이미지·각주·분류와 Vector 2022 스타일을 사용하며, 스크립트·폼은 실행하지 않는
sandbox iframe으로 앱과 분리한다. 외부 문서 링크는 새 탭에서, 각주는 미리보기 안에서 연다.

- 본문 수정 후 **미리보기 갱신**으로 저장 전 내용을 확인한다. 마지막으로 렌더링한 내용과
  편집 내용이 다르면 갱신 필요 상태를 표시하며 Diff도 마지막 미리보기 기준임을 안내한다.
- **수정 내용 새 버전으로 저장**은 기존 저장·검증 경로를 사용하고 원래 초안과 계열 이력을
  보존한다. Record·출처 연결과 기준 revision을 유지하며, 위키가 바뀌면 저장을 거절한다.
- 미저장 수정이 있는 동안 승인·게시·초안 전환을 막는다. 저장된 새 버전은 기존 버전의
  승인을 물려받지 않는다. 문서 승인은 승인 기록만 남기며 실제 위키 저장은 별도 게시 버튼이다.
- 게시 완료 버전이나 게시 결과 확인 중인 버전은 읽기 전용이다. 실패해도 편집 내용은 유지한다.

`GET /api/mcp-drafts/{draft_id}/render`는 저장된 초안을 렌더링한다.
`POST .../render`는 `expected_content_hash`, `wikitext`로 미저장 내용을 렌더링하고 Diff를
반환한다. `POST .../edit`는 같은 필드와 `idempotency_key`로 새 버전을 저장한다.
모든 응답은 private/no-store이며, POST는 기존 세션·동일 출처·CSRF·계정 권한 검사를 적용한다.
비공개 원문은 URL 쿼리에 넣지 않고 위키 parse API에 POST로 전달한다.
