# 삭제 후 인포박스·GitHub 큐 대조 — 2026-11-09 KST

실행 모드: `AUDIT_ONLY + GITHUB_DOCS_ONLY`. 공개 Wiki GET 전수조사와 명시적으로 요청된 운영 Record 메타데이터의 읽기 전용 조회만 수행했다. Wiki 생성·수정·삭제·게시, Product Record/Draft/이미지/큐/게시 영수증 쓰기, 운영 DB 마이그레이션·교체, 배포·재시작은 모두 0건이다. 이번 실행의 문서 삭제는 0건이며, 아래 10건은 앞선 승인 작업의 결과를 재검증한 것이다.

기준 main: `8f897b7f715a979046f746ad63ad39a2506a54ba`. 결과는 [날짜별 인벤토리](../inventory/after-deletion-2026-11-09.json), [최신 인벤토리](../inventory/latest-inventory.json), [증거 JSON](post-deletion-evidence-2026-11-09.json)에 기록했다. 정확한 UTC 조사 시각은 JSON의 `execution.checked_at`을 따른다.

## 전체 모집단과 검증 결과

| 항목 | 게시 3건 후 2026-11-08 | 삭제·NVIDIA 수정 후 현재 |
|---|---:|---:|
| 제품 틀 검사 대상 | 338 | 328 |
| 제품 문서 | 322 | 312 |
| 테스트 문서 | 16 | 16 |
| 유효 정규화 투영 | 311 | 312 |
| 투영 누락 합계 | 27 | 16 |
| 제품 투영 누락 | 11 | 0 |
| 테스트 투영 누락 | 16 | 16 |
| stale/invalid 투영 | 0 | 0 |
| 다중 제품 틀·페이지/revision/본문 누락·audit_error | 각 0 | 각 0 |

공개 namespace 0 전체는 336개다. 제품 틀이 없는 기존 일반/연결 테스트 7개와 NVIDIA 이전 제목의 리다이렉트 1개는 제품 틀 검사 대상에서 제외된다. 기존 345개에서 10개 삭제, 이동 시 이전 제목의 리다이렉트 1개가 생긴 차이다. 제외된 8개의 ID·revision도 증거 JSON에 남겼다.

`python -m app.cli.infobox_inventory`를 `--max-pages` 없이 실행했다. CLI는 CATEGORIES의 모든 제품 틀을 `embeddedin` continuation으로 열거하고, 공개 `prop=revisions` GET으로 모든 본문을 읽는다. 기존 CLI 코드는 수정하지 않았다. 그 후 전체 namespace 0 모집단과 본문을 교차 조회하고, 328개 ID·제목·최신 revision을 별도 최종 GET으로 다시 확인했다. 모두 조사 시점과 같았다. PR 전 최종 재조회에서도 namespace0 전체336개의 ID·제목·revision과 삭제된10개 ID 부재가 그대로임을 확인했다. CLI 원본 JSON SHA-256과 보조 검증의 구분은 execution 메타데이터에 기록했다.

투영 유효성은 표시 해시·스키마·인포박스 구조의 검증이며 제조사 사양의 사실 검증이 아니다. 312개 모두 category/manufacturer/model 구조와 알려진 출처 ID의 중첩 참조를 확인했다. 출처 ID 연결은 해당 자료가 실제로 그 주장·SKU를 뒷받침한다는 뜻이 아니다.

전체 Record 정규화는 투영과 구분했다. 실제 `product_id`가 포함된 9개는 `normalize_record`를 통과했고, ID가 없는 303개는 `NOT_EXECUTED_ID_ABSENT`로 기록했다. 검사를 통과시키려고 임시·신규 ID를 발급하지 않았다. ID 없는 303개는 기존 Product ID 큐 302개와 이번 NVIDIA 문서 1개다. 이 자체를 투영 오류로 분류하지 않는다.

## 이전 스냅샷과 page ID 기준 대조

- 신규 제품 틀 page ID: 0개.
- 삭제된 제품 틀 page ID: 정확히 10개. 아래의 삭제 로그와 일치한다.
- 살아 있는 문서의 제목/revision/투영 변화: page ID 136 한 개뿐이다.
- NVIDIA: 이전 제목 `NVIDIA RTX PRO 5000 48GB Blackwell` / revision235 → `NVIDIA RTX PRO 5000 Blackwell 48GB` / revision832. page ID 136은 유지됐고 `projection_valid=false→true`다. 이전 제목의 리다이렉트가 현재 ID 136으로 연결됨을 확인했다. 삭제+신규 생성으로 세지 않는다.
- ZOTAC827, G.Skill828, Fractal North829는 그대로 유지된다.
- 나머지 327개 생존 제품 틀 문서의 제목·revision·투영 상태는 게시 3건 후 스냅샷과 동일하다. 예상하지 못한 제품 틀 추가·삭제·수정은 0건이다.

`latest-inventory.json`은 검증된 328개 스냅샷으로 갱신했다. 이전 latest(338/유효308)는 [before-backfill-2026-11-08.json](../inventory/before-backfill-2026-11-08.json)에 원본 바이트 그대로 보존했다. [after-backfill-2026-11-08.json](../inventory/after-backfill-2026-11-08.json)과 기존 proposal/조사 결과는 변경하지 않았다.

## 14개 Backfill 대상의 현재 종료 상태

| 기존 대상 | page ID | 현재 상태 | 현재 revision / 삭제 로그 | Record 구분 |
|---|---:|---|---|---|
| ZOTAC RTX 4080 SUPER Trinity Black | 148 | PUBLISHED | revision827 | 기존 게시 결과 및 저장 Record 재확인 |
| G.Skill Z5i Mini-ITX | 108 | PUBLISHED | revision828 | 저장 Record 재확인 |
| Fractal North | 130 | PUBLISHED | revision829 | 저장 Record 재확인 |
| NVIDIA RTX PRO 5000 Blackwell 48GB | 136 | WIKI_UPDATED | revision832 | Wiki 수정 완료. 별도 Record 저장으로 세지 않음 |
| Colorful iGame RTX5050 Ultra OC 8GB | 96 | DELETED | 삭제 전185 / log517 | 이번 실행에서 정리하지 않음 |
| DAN C4-SFX | 86 | DELETED | 삭제 전153 / log518 | 동일 |
| FormD T1 V2.1 | 149 | DELETED | 삭제 전283 / log519 | ORPHAN_RECORD_REVIEW_REQUIRED |
| Fractal Ridge | 112 | DELETED | 삭제 전208 / log520 | 이번 실행에서 정리하지 않음 |
| LIAN LI DAN B4-mATX | 123 | DELETED | 삭제 전221 / log521 | 동일 |
| ARSYLID M24 pro | 121 | DELETED | 삭제 전219 / log522 | 동일 |
| Colorful RTX5070 mini | 44 | DELETED | 삭제 전77 / log523 | 동일 |
| LAOPENG LP-P6 | 117 | DELETED | 삭제 전302 / log524 | 동일 |
| LAOPENG LP-P8 | 119 | DELETED | 삭제 전217 / log525 | 동일 |
| 인텔 코어 Ultra7 270K Plus | 91 | DELETED | 삭제 전175 / log526 | 표준 영문 제목 문서 유지 |

게시 3건 page ID148/108/130은 증거 JSON과 최종 인벤토리로 교차 검증했다. [원래 게시 결과](backfill-publication-2026-11-08.md), [삭제 Issue #60의 완료 기록](https://github.com/rokpolar/wiki-ai-extension/issues/60#issuecomment-6729160061)을 보존한다. 삭제 로그 517–526의 공개 제목·종류·시각을 확인했고, 정확한 10개 제목과 원본 page ID가 각각 `missing=true`임을 재조회했다. 삭제 전 revision은 이전 인벤토리와 Issue의 기록을 대조했다. 삭제 보관 이력이나 이미지를 지우지 않았다.

보존 대상 `Intel Core Ultra 7 270K Plus`는 revision395로 존재한다. NVIDIA의 현재 제목/revision832도 존재한다.

[queue.json](queue.json)의 14개 행은 제거하지 않았다. `status`/`current_status`에 현재 종료 상태를 넣고, `original_status`, `preparation_status`, 기존 blockers·revision guard·출처를 역사적 근거로 남겼다. `current_totals`는 PUBLISHED3/WIKI_UPDATED1/DELETED10, terminal14/active backfill0이다. 기존 `totals`는 원래 조사 집계로 명시해 보존한다. 모든 행에 `terminal=true`, `automation_eligible=false`, `backfill_required=false`를 기록하여 삭제 문서를 재선택하지 않도록 했다. 종료는 사실 충돌 해결이나 새 게시 승인을 뜻하지 않는다.

## 별도 Product ID 큐와 잔여 Record

[product-id-queue.json](product-id-queue.json)의 기존 302개 행은 내용·상태 그대로 보존했다. 원래의 `completed_items=302`는 과거 preflight 조회 완료 수이며 Product ID 정합성 문제를 모두 해결했다는 뜻이 아니다.

302개 모두 이전 스냅샷의 page ID로 현재 존재함을 확인했고, 제목·revision 변화는 0건이다. 삭제 대상 10개와 이 큐의 겹침은 0건이다. 따라서 일괄 완료 처리나 행 삭제는 하지 않고 최신 존재 확인 요약만 추가했다. 행별 302개 대조 근거는 증거 JSON의 `product_id_queue_checks`에 있다.

다음 과거 증거는 계속 별도 검토 대상으로 보존한다.

- 이중 계보 이력: queue140/175/245/246/257/261/269. 이전 Canonical 마이그레이션·별칭 적용 기록과 함께 검토해야 한다. 이번 공개 페이지 존재 확인만으로 현재 운영 조회가 ambiguous라고 단정하거나 계보 문제를 해결 처리하지 않는다.
- 게시 revision 불일치 이력: queue205, Intel Core i5-12400F의 영수증386과 Wiki393. 기존 이미지 편집 차이의 설명 및 과거 영수증을 유지한다. 새 revision을 영수증에 덮어쓰지 않는다.
- NVIDIA48GB는 현재 Wiki 구조가 유효하지만 별도 Product Record 저장은 수행하지 않았다. 기존 302개에 임의로 추가하거나 새 ID를 발급하지 않는다. Record 저장이 필요한지는 별도 정책·승인으로 결정한다.

운영 SQLite는 `mode=ro`와 연결의 `query_only=ON`으로 열었다. 애플리케이션 저장소 초기화/마이그레이션 함수를 호출하지 않았고 SQL 쓰기는 0건이다. 정확한 14개 원래/현재 제목과 알려진 FormD Product ID만 조회했다. 계정·토큰·Record 본문·전체 DB는 내보내지 않았다.

FormD `case:formd:t1-v2-1`은 여전히 존재하며 저장 연결 revision283, 출처1개, 기존 Record history2개를 관찰했다. 삭제된 Wiki page ID149와 연결되므로 `ORPHAN_RECORD_REVIEW_REQUIRED`로 분류했다. Record나 이력·별칭·게시 영수증은 삭제하지 않았다. 다른 삭제 제목의 exact-title Record 매치는 없었지만, 이 조회는 전체 alias/Draft/이미지/게시 관계 전수검사가 아니다. 이를 모든 관련 이력 부재의 증거로 사용하지 않는다. 증거의 raw record_json SHA-256은 정규화된 Record content hash와 다른 해시 방식이다.

## 검증 상태와 미완료 경계

- PASS: 기존 CLI 전체 실행, 328개 ID 중복·합계·분류·최종 revision 재확인, 10개 삭제 로그/제목/ID 부재, NVIDIA 이동/투영 및 Intel 보존, 302개 존재·revision 대조.
- PASS: 기존 인벤토리13개 및 준비18개 테스트(합계31), 전체 백엔드1,672 passed / 1 skipped, JSON·큐·분류·원본 보존 검사10개, Ruff lint/format 및 Product projection 계약 검사. 결과는 [검증 JSON](post-deletion-validation-2026-11-09.json)에 기록했다.
- 준비 테스트의 역사적 데이터 결합 수정: `test_backfill_preparation.py`의 `test_inventory_population_is_complete_and_tests_are_never_candidates`가 `latest-inventory.json`을 과거 338/308 자료로 고정해 읽는다. 최신 스냅샷으로 교체하면 `population_comparison` KeyError(및 이전 수치 가정)가 발생한다. 수정 전 재현은 1 failed / 17 passed였다. 사용자의 명시적 추가 승인으로 테스트 입력 경로 한 줄만 보존된 과거 스냅샷으로 바꿨고, 검사 조건은 그대로 유지했다. 수정 후 기존 인벤토리13개와 준비18개를 함께 실행하여 31 passed를 확인했다. CLI·운영 코드는 수정하지 않았다.
- NOT EXECUTED: 제조사 사양 전수 사실 검증, 출처 원문의 claim/SKU 적용 범위 검증, 이미지 품질·권리 전수검사, 새 Product ID 발급, 신규 Record 저장, 고아 Record 정리.

데이터 관점에서 기존 14개 Backfill 대상의 활성 작업은 0개다. 이는 Wiki 구조 누락 대상의 종료 상태이며 전체 제품의 사양·출처·SKU·이미지 품질 보증과 구분한다. 이번 문서 PR은 자동 병합하지 않는다.

## 후속 작업 제안 — 실행 승인 아님

1. 현재 312개 제품을 category/model/hardware revision/variant/SKU 기준으로 나눠 제조사·직접 검토 근거와 실제 표시를 대조한다. 미상 값과 조건별 최대치를 합치지 않는다.
2. 출처 URL의 접근성·locator·날짜 및 각 claim의 적용 모델·지역·SKU를 확인한다. ID 참조 통과와 출처 내용 검증을 구분한다.
3. 기존 Product ID 큐의 계보·영수증 불일치는 별도 범위에서 마이그레이션/별칭 이력과 읽기 전용으로 대조한다.
4. FormD 고아 Record는 별도 보존·상태 표기·관계 정리 정책을 먼저 정한다. 자동 삭제·재게시하지 않는다.
5. NVIDIA의 별도 Record 필요 여부와 16개 테스트 문서의 유지 정책을 독립적으로 결정한다. 테스트 문서를 제품 Backfill로 넣지 않는다.
6. 대표 이미지의 정확한 모델·버전·해상도·중복·권리·provenance를 검사한다. 이번 작업은 이미지 변경을 승인하지 않는다.

## 산출물 재검증

[검증 JSON](post-deletion-validation-2026-11-09.json)은 실제 실행한 합계·분류·이력 보존 검사를 기록한다. 저장소 루트에서 다음 오프라인 검사를 재실행할 수 있다. 네트워크·운영 DB를 사용하지 않는다.

```python
import json
from pathlib import Path
from collections import Counter

root = Path("docs/audits/infobox-backfill")
read = lambda path: json.loads(path.read_text())
current = read(root / "inventory/latest-inventory.json")
old = read(root / "inventory/after-backfill-2026-11-08.json")
queue = read(root / "remediation/queue.json")
evidence = read(root / "remediation/post-deletion-evidence-2026-11-09.json")
ids = {row["page_id"] for row in current["rows"]}
assert len(ids) == len(current["rows"]) == current["total_pages"] == 328
assert Counter(row["status"] for row in current["rows"]) == current["counts"]
assert sum(current["counts"].values()) == 328
assert (root / "inventory/latest-inventory.json").read_bytes() == (
    root / "inventory/after-deletion-2026-11-09.json"
).read_bytes()
products = [row for row in current["rows"] if row["review_classification"] == "product_document"]
tests = [row for row in current["rows"] if row["review_classification"] == "test_document"]
assert len(products) == 312 and all(row["projection_valid"] for row in products)
assert len(tests) == 16 and all(not row["agent_ready_candidate"] for row in tests)
deleted = {row["page_id"] for row in evidence["deletions"]}
assert len(deleted) == 10 and not deleted & ids
assert {row["page_id"] for row in old["rows"]} - ids == deleted
assert len(queue["items"]) == 14
assert Counter(row["current_status"] for row in queue["items"]) == {
    "PUBLISHED": 3, "WIKI_UPDATED": 1, "DELETED": 10
}
assert all(row["terminal"] and not row["automation_eligible"] for row in queue["items"])
assert all(row["wiki_exists"] and not row["revision_changed"] for row in evidence["product_id_queue_checks"])
assert len(evidence["product_id_queue_checks"]) == 302
assert evidence["operational_record_observation"]["formd_record_exists"]
assert evidence["operational_record_observation"]["sql_writes"] == 0
assert evidence["wiki_writes"] == evidence["operational_db_writes"] == 0
print("PASS: inventory, terminal queue, deletion and read-only evidence")
```
