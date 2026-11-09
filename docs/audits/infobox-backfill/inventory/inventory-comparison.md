# 인포박스 전수조사 비교 — 2026-11-08 KST

상태: PREPARE_ONLY. 공개 API GET 및 로컬 검증만 수행했다. 조사 시각은 [JSON](before-backfill-2026-11-08.json)의 `execution.checked_at`(UTC)을 기준으로 한다.

## 실행 기준

- PR [#55](https://github.com/rokpolar/wiki-ai-extension/pull/55) 병합 main: `757866a9f2f6093b68ed0ae25b72ac408a5dffb2`.
- 검토 중 수정: 다중 제품 템플릿 문서의 revision 누락, 숨겨지거나 누락된 main-slot 본문을 투영 누락으로 오분류하던 문제. 회귀 테스트에서 재현 후 `e652a85f4dcf9001e8ec18fc198871a417202d56`으로 수정했다.
- 실행 명령: `cd backend && python -m app.cli.infobox_inventory --output /tmp/sffwiki-infobox-inventory.json`.
- 종료 코드 0. 공개 `https://sffwiki.org/api.php`, 인증 없는 GET만 사용했다. 원본 CLI 출력 SHA-256은 JSON에 기록했다.
- JSON의 `execution`, `population_comparison`, 행별 `review_classification`·`identity_revision_review_required`·`supplemental_record_validation`은 후속 교차 검사 정보다. 원본 CLI의 상태/카운트/revision은 변경하지 않았다.

## 모집단과 결과

| 구분 | 이전 전체 감사 | 이번 embeddedin 검사 | 차이의 원인 |
|---|---:|---:|---|
| namespace 0 전체 | 345 | allpages 별도 조회 345 | page ID 집합 동일 |
| 제품 문서 | 322 | 322 | 동일 |
| 제품 템플릿을 가진 테스트 문서 | 16 | 16 | 모두 자동 후보 제외 |
| 제품 템플릿 없는 일반/연결 테스트 문서 | 7 | 0 | 조사 모집단에서 제외 |
| 제품 템플릿을 가진 문서 합계 | 338 | 338 | 동일 |
| 제품의 유효 투영 | 308 | 308 | 동일 |
| 제품의 투영 누락 | 14 | 14 | 기존 큐와 제목·revision 모두 동일 |
| 테스트 문서의 투영 누락 | 16 | 16 | 제품 Backfill 14건에 더하지 않음 |
| 오래되거나 잘못된 투영 | — | 0 | 현재 표시 해시 기준 |
| 다중 제품 템플릿 | 0 | 0 | 동일 |
| 페이지/revision 누락, 본문 누락, audit_error | — | 각 0 | 조회 실패 없음 |

CLI의 `legacy_without_projection=30`은 제품 14개와 테스트 16개의 합이다. `valid_projection=308`, `agent_ready_candidates=308`은 제조사 사양 검증 수가 아니다. 필드 출처 ID 연결 및 투영 구조의 후보 분류다.

기존 345개와 현재 allpages의 page ID 집합은 같다. 전체 345개 본문도 별도로 조회했다. 이전 감사와 비교한 revision 변경·삭제·신규 문서는 없었다. 16개 테스트 제목을 기존 감사 및 현재 명시 상태와 대조했으며, 이름만으로 일반 제품을 삭제하거나 검사에서 빼지 않았다. 행의 모델/revision 검토 플래그는 기존 감사 이슈를 포함한 넓은 검토 표식이다. 모델 오류 확정 또는 게시 승인 표시가 아니다.

## 제외된 7개 문서

| 제목 | 현재 revision | 제품 템플릿 검사 |
|---|---:|---|
| AutoDocs 연결 테스트 | 12 | 인물정보만 사용 |
| CsrfTestPage10 | 100 | 제품 템플릿 없음 |
| 김테스트(SF작가) | 13 | 인물정보만 사용 |
| 대문 | 444 | 제품 템플릿 없음 |
| 파이프라인테스트 | 14 | 인물정보만 사용 |
| 폼검증 테스트케이스 | 75 | 제품 템플릿 없음 |
| 후기 틀 테스트 | 148 | 후기만 사용 |

## 템플릿 별칭과 중첩 출처

namespace 10의 `allredirects`와 각 redirect 원문을 조회했다. 별칭별 embeddedin을 canonical 제품 템플릿 집합과 비교했다.

| 별칭 → 목적 틀 | 별칭 embeddedin 수 | 추가 문서 |
|---|---:|---:|
| 메인보드 → Motherboard | 2 | 0 |
| 팬 → Fan | 1 | 0 |
| 모니터 → Monitor | 1 | 0 |
| 노트북 → Laptop | 1 | 0 |
| 미니PC → MiniPC | 1 | 0 |
| 케이스 → Case | 0 | 0 |
| 태블릿PC → TabletPC | 1 | 0 |

별칭 경로로 빠진 문서는 없었다. 유효 투영 308개의 실제 embedded identity를 복원해 `normalize_record`를 실행하고 fields/configurations/SKU/revisions의 중첩 `source_ids`도 재검사했다. 308개 모두 정규화 성공 및 참조 무결성 검사를 통과했다. 이것도 출처 문장의 진위나 최신 제조사 사양을 독립 검증한 결과는 아니다.

제조사 재검증과 실제 Backfill 준비 상태는 [14개 준비 보고서](../remediation/backfill-readiness-report.md)에서 따로 판단한다.


## 2026-11-09 KST — 삭제·제목 이동 후 최신 비교

실행 모드: AUDIT_ONLY + GITHUB_DOCS_ONLY. 위 2026-11-08 절은 과거 준비 시점의 이력으로 보존한다. 현재값은 [삭제 후 보고서](../remediation/post-deletion-reconciliation-2026-11-09.md), [날짜별 JSON](after-deletion-2026-11-09.json), [latest](latest-inventory.json)을 따른다.

게시 3건 후 338개와 현재 328개를 page ID로 대조했다. 정확히 기존 대상 10개가 삭제됐고 신규 제품 틀 ID는 없다. ID136은 NVIDIA의 제목 변경 및 revision235→832로 유지됐으며 투영은 false→true다. 이를 삭제+신규 생성으로 세지 않았다. ZOTAC827/G.Skill828/North829 및 나머지 생존 문서의 revision은 동일하다.

현재 제품312 / 테스트16, 유효 투영312 / 누락16(전부 테스트), 제품 누락0 / stale·invalid·다중 틀·조회 오류 각0이다. namespace0 전체336개 중 제품 틀 없는 문서는 기존7개+NVIDIA 이전 제목 리다이렉트1개다. 예상 밖 제품 문서 변경은0건이다. 전체 328개 ID·제목·revision을 마지막에 재조회했다.

312개 투영의 구조화 식별 정보와 중첩 출처 ID 연결은 확인했으나 제조사 사실 검증은 수행하지 않았다. 완전한 Product Record 정규화는 실제 ID가 있는9개 PASS, ID가 없는303개 NOT_EXECUTED_ID_ABSENT다. 신규 ID를 발급하거나 검사 기준을 완화하지 않았다.

최신 스냅샷은 완전한 CLI 결과로 교체했으며, 기존 latest는 [before-backfill-2026-11-08.json](before-backfill-2026-11-08.json)에 원본 바이트 그대로 보존했다. after-backfill-2026-11-08.json 및 기존 제안 자료는 수정하지 않았다.
