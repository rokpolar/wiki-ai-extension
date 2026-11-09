# SFFWiki 제품 품질 전수조사 — Phase 2

ChatGPT Web이 제품을 조사하고 GitHub에 근거·진행률을 남기며 중단·재개할 수 있는 기반이다. 현재는 `AUDIT_PREPARATION + GITHUB_ONLY`이고 실제 제품 품질 검증은 **0/312**다. 준비 완료 READY와 조사 완료 COMPLETED를 구분한다.

## 현재 상태와 이전 단계

| 항목 | 준비 기준 |
|---|---:|
| 실제 제품 / 제외 테스트 / 제외 삭제 문서 | 312 / 16 / 10 |
| 제품의 구조적 유효 투영 / 누락 | 312 / 0 |
| embedded ID 없음 / 과거 Product ID 큐 | 303 / 302 |
| 기존 게시 ID 근거 / embedded-only / 연결 미확인 | 305 / 6 / 1 |
| 기록된 Canonical 이전 / alias edge | 7 / 9 — 이미 완료된 과거 이력 |
| 초기 배치 | 9개: B001–B006 각35개, B007–B009 각34개 |
| 실제 조사 완료 / 배치 준비 | 0개 / 9개 READY |

[PR #53](https://github.com/rokpolar/wiki-ai-extension/pull/53)은 Canonical7건 운영 이전, [PR #57](https://github.com/rokpolar/wiki-ai-extension/pull/57)은 게시3건, [PR #61](https://github.com/rokpolar/wiki-ai-extension/pull/61)은 삭제 후 인벤토리와 이전14개 종료 상태를 기록했다. [Issue #58](https://github.com/rokpolar/wiki-ai-extension/issues/58)은 NVIDIA 과거 이동/출처 충돌 이력, [Issue #60](https://github.com/rokpolar/wiki-ai-extension/issues/60)은 삭제10개 완료, [Issue #62](https://github.com/rokpolar/wiki-ai-extension/issues/62)는 이번 진행 허브다. Issue #58의 예전 BLOCKED_MOVE 문구로 완료된 이동을 다시 만들지 않는다.

이번 자료는 main `031392b649188c15fe25f27d055ec9572a79fb88`의 저장소 snapshot에서 만들었다. Wiki·MCP·운영 DB·제조사 사이트에 접근하지 않았다. ID의 과거 근거와 현재 운영 확인을 구분한다. 구조적 투영 유효성은 사양·출처·SKU·이미지의 사실/권리 검증이 아니다.

## 파일과 권한

- [inventory.json](inventory.json): page ID, 제목/revision, 제조사/모델/variant, embedded/게시/Canonical ID, alias 계보, 소스 파일 SHA-256. immutable 기준 자료다.
- [quality-audit-queue.json](quality-audit-queue.json): 제품별 현재 검토 상태. 원본은 inventory와 events이며 직접 편집하지 않는다.
  `initial_identity`는 최초 page ID·제목·revision과 제조사/모델/variant/hardware_revision/model_number다. 호환성을 위해 남긴 최상위 identity 값도 `identity_fields_scope=INITIAL_SNAPSHOT`이다. 최신값으로 해석하지 않는다. `observed_identity`는 Web이 실제 읽은 값·page ID·제목·revision·조회 시각·근거를 별도로 보존하며, 미관찰 상태는 null이다.
- [progress.json](progress.json): 전체/배치 진행률·현재 session·다음 재개 배치·오류/주의 항목·checkpoint head. 준비 READY는 조사 완료가 아니다.
- [audit-policy.md](audit-policy.md): 체크리스트·판정·우선순위·근거/질문 규칙.
- [result.schema.json](result.schema.json): 이후 Web 결과 입력 계약.
- [identity-integrity-report.md](identity-integrity-report.md), [follow-ups.md](follow-ups.md): 과거 완료 이전, 현재 미확인 연결과 운영 후속 범위.
- [audit-config.json](audit-config.json): immutable 입력/스키마 해시와 배치 정책.
- `events/NNNNNNNN.json`: start/pause/retry/관찰/검토 결과를 보존하는 append-only hash-chain. 실제 결과는 IMPORT 이벤트의 payload.results에 보존된다. 현재 이벤트는0개다.
- [batches/B001.md](batches/B001.md) 등: Web용 초기 제품 목록. 현재 queue/CLI packet이 초기 Markdown보다 우선한다.

저장소의 파일만 바꾼다. Wiki 생성·수정·삭제·게시, Record/Draft/운영 DB/alias/게시 영수증 변경, 이미지 업로드/삭제, 새 Product ID, Canonical 이전 재실행, 배포·재시작, main 직접 커밋·자동 병합은 금지다. Web의 검증 후 Wiki 수정도 별도 사용자 지시·권한·최신 revision 검사가 필요하다.

## 시작과 재개

이전 대화 내용은 필요하지 않다. GitHub의 최신 감사 파일과 Issue #62를 기준으로 한다. 준비 PR 검토 중에는 `docs/product-quality-audit-phase2`를 사용한다. 병합 후 실제 조사 결과는 최신 main에서 별도 `docs/62-product-quality-<batch>` 작업 브랜치를 만들며 main에 직접 커밋하지 않는다. progress의 source_commit/preparation_branch는 준비 근거이고 현재 결과 commit을 가리키는 self-SHA가 아니다. 파일을 포함한 Git commit과 Issue 댓글이 실제 작업 버전이다.

1. 현재 브랜치의 원격 변경을 pull하고 미커밋 체크포인트를 먼저 확인한다. 기존 파일을 버리거나 덮어쓰지 않는다.
2. backend의 기존 가상환경에서 다음 명령을 실행한다. 새 서비스나 의존성은 필요 없다.

```sh
cd backend
.venv/bin/python -m app.cli.product_quality_audit validate
.venv/bin/python -m app.cli.product_quality_audit next
.venv/bin/python -m app.cli.product_quality_audit batch --batch B001 > /tmp/B001-packet.json
```

`next_resume_batch`가 현재 재개 지점이다. 활성 session이 있으면 해당 배치를 먼저, 없으면 가장 이른 READY 배치를 제시한다. HELD/FAILED/NEEDS_USER_INPUT은 `attention_required_page_ids`에 남으며 자동 재실행하지 않는다. 다음 배치가 null이어도 모든 제품이 완료라는 뜻은 아니다. 보류 목록과 verified_products도 확인한다.

3. [B001 목록](batches/B001.md)과 packet의 `review_targets`를 Web에 전달한다. packet의 `completed_page_ids`는 다시 조사하지 않는다. 실제 SFFWiki 도구를 사용할 수 있는 Web 세션에서 page ID/현재 제목/revision을 읽고 정책의 다섯 항목을 조사한다. 모델은 서버 광고 목록만으로 도구 호출 가능성을 단정하지 않는다. 도구가 없으면 미수행 상태로 중단한다.
4. 조사를 시작할 때 작업 session을 명시적으로 기록한다. 아래 `<head>`는 바로 앞 validate/progress의 실제 checkpoint_head를 붙여 넣는다. 매 변경 후 head가 바뀌므로 이전 값을 재사용하지 않는다. session은 로컬 감사 소유자 이름이며 OAuth token이 아니다.

```sh
.venv/bin/python -m app.cli.product_quality_audit start --batch B001 --session web-b001-session-001 --expected-head <head>
```

같은 session의 start는 재개다. 다른 session은 활성 배치를 빼앗을 수 없다. GitHub에 start 체크포인트를 커밋한 후 장시간 검토를 진행한다. 다른 결과가 들어왔으면 최신 상태를 pull/validate하고 자신의 session·현재 revision을 다시 대조한다. 도구는 로컬 파일에만 기록하므로 커밋 전 결과를 GitHub 저장 완료라고 보고하지 않는다.

## revision 관찰과 결과 저장

CLI는 네트워크를 쓰지 않으므로 실제 현재 Wiki를 확인하지 못한다. Web은 조사 직전과 결과 확정 전에 현재 revision/제목/존재를 읽어야 한다. 변경이 있으면 결과를 넣기 전에 observation JSON과 체크포인트를 기록한다. 형식:

```json
{"observations":[{"page_id":136,"wiki_title":"현재 조회한 정확한 제목","wiki_revision_id":833,"wiki_exists":true,"evidence_refs":["https://sffwiki.org/index.php?oldid=833"]}]}
```

위833은 형식 예시이며 실제 관찰이 아니다. 읽은 값과 실제 근거로 교체한다. 없는 페이지는 `wiki_exists=false`, `wiki_revision_id=null`이다. page ID로 연결하므로 제목 이동을 신규 제품으로 만들지 않는다. 알려진 revision보다 오래된 관찰은 거부한다.

실제로 identity도 관찰했다면 observation에 `observed_identity`와 RFC3339 `observed_at`을 함께 넣는다. identity 객체에는 manufacturer/model/variant/hardware_revision/model_number 다섯 키를 모두 넣고 모르는 값은 null로 둔다. 기존 inventory 값을 현재 관찰값으로 복사하지 않는다. observation의 evidence_refs에는 실제 조회 근거 URL을 넣는다. 이는 `WEB_REPORTED` 관찰 기록이며 제조사 사실 검증 완료를 뜻하지 않는다.

```sh
.venv/bin/python -m app.cli.product_quality_audit observe --file /tmp/current-observations.json --expected-head <head>
```

변경은 이전 결과를 지우지 않고 현재 체크를 NOT_VERIFIED, 구조를 null/RECHECK_REQUIRED로 바꾼다. 같은 배치의 claim을 해제하고 미완료 작업을 재개 가능하게 돌린다. 해당 배치를 다시 start한다. 사라진 제품은 HELD로 보존하며 자동 삭제/재생성하지 않는다.

제목/revision/존재가 바뀌면 이전 `observed_identity`도 현재값으로 재사용하지 않는다. 새 관찰에 identity가 없으면 null로 비우고 이전 관찰·결과는 이벤트에 남긴다. 같은 revision이라도 서로 다른 identity를 관찰하면 재검증을 요구한다. `initial_identity`와 기존 Product ID/게시 이력은 그대로 유지한다.

Web은 제품별 결과를 `{"results":[<result>, ...]}` 형식으로 만든다. result.schema.json의 필수 정보는 다음과 같다.

- schema_version1, 고유 result_id, 실제 page_id/제목/revision, batch_id, 소유 session_id.
- reviewer.execution_path=CHATGPT_WEB, 담당자 이름, timezone 포함 RFC3339 checked_at, 실제 관찰 projection_valid.
- checks.identity/facts/sources/sku/images: status, 구체적인 details, 실제 evidence_id 참조.
- evidence: evidence_id/kind/실제 HTTP(S) URL/locator/checked_at/scope. 토큰·쿠키·자격증명 URL 금지. 기존 정적 ID 근거를 제조사 사실 검증으로 재사용하지 않는다.
- review_status=COMPLETED/HELD/FAILED/NEEDS_USER_INPUT. priority는 미해결 findings의 최고 심각도이며, 미조사는 UNASSESSED, 조사 완료·문제 없음은 null이다.
- findings: 식별자·심각도·내용·증거·OPEN/RESOLVED. questions: 원래 질문·OPEN/ANSWERED·사용자 답·user_decision 근거. 같은 revision에서 retry할 때 열린 문제/질문을 삭제해 완료할 수 없다.

`COMPLETED`에는 `latest_wiki_read`가 필수다. Web이 결과 확정 직전에 revision을 지정하지 않은 최신 페이지 조회를 수행하고 다음을 기록한다.

| 필드 | 규칙 |
|---|---|
| lookup_kind | `LATEST_PAGE_QUERY`. 과거 revision만 조회한 것은 해당하지 않는다. |
| page_id / wiki_title / wiki_revision_id | 실제 응답 값이며 결과 및 현재 큐와 일치해야 한다. |
| wiki_exists | true |
| checked_at | 실제 조회 시각. timezone을 포함한 RFC3339이며 결과 checked_at보다 늦을 수 없다. |
| evidence_ref | evidence의 `wiki_snapshot` 항목 ID. 두 checked_at은 같은 시각이어야 한다. locator/scope에는 사용한 조회 도구·최신 조회 방식·응답의 page ID/revision 위치를 기록한다. |
| observed_identity | 선택 사항. 실제 관찰한 다섯 identity 키를 넣으면 현재 관찰값으로 저장한다. 미관찰 값은 null이며 초기값을 대신 쓰지 않는다. |

근거 URL은 해당 조회에서 확인한 페이지/스냅샷을 가리킨다. oldid 링크는 응답 보존용으로 쓸 수 있지만 링크만으로 최신 조회를 증명하지 못한다. Web은 최신 조회 후 결과 확정 사이 변경 여부를 확인하고 바뀌었으면 observe와 재검증을 수행한다. HELD/FAILED/NEEDS_USER_INPUT은 이 기록 없이 남길 수 있으며 완료 건수에 포함하지 않는다. 어떤 상태라도 latest_wiki_read를 제공했다면 동일한 연결·시각 검사를 받는다.

검증기는 기록의 필수 여부·연결·시각 순서만 확인한다. Web이 실제 조회했는지, 서버가 현재도 같은 revision인지, 기록이 참인지는 오프라인에서 확인할 수 없다. 조회 당시 최신이었다는 판단은 Web 담당자의 책임이며 완료를 영구적인 최신 상태 보장으로 해석하지 않는다.

```sh
.venv/bin/python -m app.cli.product_quality_audit import-results --file /tmp/B001-results.json --expected-head <head>
.venv/bin/python -m app.cli.product_quality_audit validate
```

실제 Web 결과가 없는 현재는 입력 결과/완료 예시를 생성하거나 import하지 않았다. fixture의 완료 데이터는 tests의 tmp_path에서만 사용한다. Web에서 GitHub/CLI를 쓸 수 없으면 결과 JSON과 근거·현재 revision을 전달하고, Codex가 같은 작업 브랜치에서 입력 검증/커밋만 수행할 수 있다. 이 인계가 Codex에 제조사 조사를 대신 수행할 권한을 주지는 않는다.

동일 result_id·동일 본문의 재입력은 중복 이벤트를 만들지 않는다. 같은 ID의 다른 본문, 완료된 제품의 새로운 결과, 잘못된 제품/배치/session/제목/revision, 근거 없는 완료·우선순위, 닫히지 않은 질문은 거부한다. 배치 입력 중 하나라도 잘못되면 이벤트가 하나도 추가되지 않는다. 이 검증은 구조/참조/상태만 확인하며 URL의 주장 진위를 독립 검증하지 않는다.

## 보류·실패와 중단 후 재개

일부 결과를 import한 뒤 멈춰도 완료 제품과 원문 결과는 유지된다. 미완료 배치를 넘기려면 소유 session으로 pause하고 커밋한다.

```sh
.venv/bin/python -m app.cli.product_quality_audit pause --batch B001 --session web-b001-session-001 --expected-head <head>
.venv/bin/python -m app.cli.product_quality_audit retry --page-id <held-page-id> --expected-head <new-head>
```

retry는 pause된 배치의 HELD/FAILED/NEEDS_USER_INPUT만 명시적으로 재개한다. 완료 제품에는 사용할 수 없다. 새 start 후 새 result_id로 결과를 넣으며 과거 결과와 열린 질문·finding을 보존하고 답/해결 근거를 기록한다. Wiki revision이 바뀐 결과는 observe 경로로 재검증한다. 완료된 같은 revision에 새 충돌 자료가 발견되면 입력 오류를 무시하거나 과거 JSON을 고치지 않고 별도 재검토 범위를 Issue #62에 기록한다.

## GitHub 체크포인트와 복구

매 의미 있는 start/import/pause/retry/observe 뒤 `validate`를 실행하고 inventory/config/schema/events/queue/progress와 실제 근거를 함께 리뷰·커밋·push한다. 최초 입력 후 inventory/config/schema는 변경하지 않는다. 승인된 snapshot 갱신은 별도 계획이 필요하다. Web 조사에서 새로운 제품을 발견해도 이312개를 조용히 교체하지 않는다.

Issue #62에는 commit/PR 링크, 배치·제품별 완료/보류/실패 수, 검사 명령/결과, 다음 resume 지점을 남긴다. GitHub에 기록되지 않은 작업을 완료라고 보고하지 않는다. 리뷰용 PR을 만들며 자동 병합하지 않는다.

로컬 writer는 flock과 expected-head CAS로 보호한다. 서로 다른 checkout/GitHub 브랜치의 동시 작성은 자동으로 합쳐지지 않는다. 최신 branch를 pull하고 단일 기록 담당자가 입력한다. 같은 sequence의 다른 이벤트가 충돌하면 Git으로 원본을 보존하고 결과 JSON을 새 head에서 다시 검증한다. force-push/이력 삭제로 해결하지 않는다.

이벤트 파일의 원자적 no-overwrite 저장이 논리적 commit point이고 queue/progress는 파생 파일이다. 이벤트 저장 후 파생 파일 저장 도중 장애가 나면 validate가 stale 오류를 낸다. 다음 명령은 남아 있는 유효 이벤트에서만 복구한다.

```sh
.venv/bin/python -m app.cli.product_quality_audit rebuild
.venv/bin/python -m app.cli.product_quality_audit validate
```

이벤트 누락/변조, hash-chain fork, 알려진 이전 checkpoint가 사라진 경우 rebuild도 거부한다. 먼저 Git에서 올바른 파일을 복구·대조한다. 파생 카운트를 수동으로 고쳐 완료율을 올리지 않는다. Git 권한자에 의한 파일·해시 동시 변조를 암호학적으로 방어하는 서비스는 아니므로 Git 리뷰/보존 정책이 필요하다. `.audit.lock`과 장애 시 잔류하는 `.audit-tmp-*`는 커밋하지 않는다.

## 검증 및 인계

신규71개 및 전체 백엔드1,743 passed / 1 skipped, Ruff·포맷·Product projection·schema meta 검사를 통과했다. 상세 범위/한계는 [검증 보고서](validation.md)와 [검증 JSON](validation.json)에 있다. 실제 품질 검증은 여전히0/312다.

```sh
cd backend
.venv/bin/pytest -q tests/test_quality_identity.py tests/test_quality_workflow.py
.venv/bin/python -m app.cli.product_quality_audit validate
.venv/bin/ruff check .
.venv/bin/ruff format --check .
```

최초 생성 명령 `init --batch-size 35`는 이미 실행했다. 기존 audit root에서 init을 다시 실행하면 이력을 덮어쓰지 않고 거부한다. 별도 격리 root에서 시험하려면 전역 `--root <new-directory>`를 subcommand 앞에 지정한다. 운영 DB 경로나 서비스 인증정보를 입력하지 않는다.

첫 실제 검토 대상은 [B001](batches/B001.md)의35개이며 현재 GitHub 준비 상태에서는 아직 시작하지 않았다. 남은 운영/자료 후속은 [follow-ups.md](follow-ups.md)로 구분한다. 전체 사양·출처·SKU·이미지 검토는 ChatGPT Web의 후속 작업이며 이번 기반 구축 완료 조건에 포함되지 않는다.
