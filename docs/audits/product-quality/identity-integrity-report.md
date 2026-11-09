# Product ID 정적 연결 대조 — 2026-11-09

범위: 저장소 파일만 사용했다. Wiki·MCP·운영 DB·제조사 자료에 접근하지 않았다. 모든 연결 근거는 `HISTORICAL_EVIDENCE_ONLY`이며 현재 운영 lookup은 `NOT_VERIFIED`다. 기준 main은 `031392b649188c15fe25f27d055ec9572a79fb88`이고 입력 파일별 SHA-256은 [inventory.json](inventory.json)의 `source_sha256`에 기록했다.

| 정적 연결 상태 | 제품 수 | 의미 |
|---|---:|---|
| HISTORICAL_CANONICAL_ALIAS_RESOLVED | 7 | 과거 운영 이전 PASS와 9개 alias edge 기록이 계획과 일치 |
| HISTORICAL_LEDGER_ONLY | 295 | 이전 게시 이력에서 기존 ID를 복구한 GitHub 근거 |
| HISTORICAL_PUBLICATION_AND_EMBEDDED_ID | 3 | 게시 결과와 현재 저장소 투영 ID가 일치 |
| EMBEDDED_ID_ONLY | 6 | 투영 ID는 있으나 이번 자료 집합에서 별도 게시 원장 연결은 미확인 |
| NOT_VERIFIED | 1 | NVIDIA RTX PRO 5000 48GB: 별도 ID/Record 연결 미확인 |
| 합계 | 312 | 테스트16개·삭제10개 제외, page ID 순 정렬 |

기존 게시 ID(`known_product_id`)는 305개, embedded ID는 9개, 명시적 Canonical 계획이 있는 제품은 7개다. 하나 이상의 기존 ID 근거가 있는 제품은 311개다. 이 수치들은 서로 겹치므로 합산하지 않는다. 다른 제품의 `canonical_product_id=null`은 ID 부재나 신규 발급 필요를 뜻하지 않는다. 공식 Canonical 지정 근거를 임의로 만들지 않았다는 뜻이다.

303개 투영에는 embedded ID가 없다. 이 중302개는 과거 Product ID 큐/게시 이력 연결이 있고, 나머지1개는 page ID136 NVIDIA다. 문자열·제목으로 ID를 생성하지 않았다. 기존 302개 큐와 그 과거 conflict·영수증은 변경하지 않았다.

## 완료된 Canonical 이전을 다시 만들지 않음

[PR #53](https://github.com/rokpolar/wiki-ai-extension/pull/53), [기존 계획](../infobox-backfill/remediation/canonical-product-id-plan.json), [운영 실행 결과](../infobox-backfill/remediation/production-migration-2026-11-07.json)의7개 Canonical ID와 완료 상태를 정적으로 대조했다. 기존 source Record ID·과거 게시 ID와 Canonical ID는 개별 필드로 남겼다. Canonical을 제외한 historical IDs를 alias edge로 보면9개다.

특히 MSI/NVIDIA의 기존 게시 ID는 새 Canonical ID와 다르다. 이는 완료된 alias 계보로 표현하며 새 `AMBIGUOUS`나 이전 실패로 되돌리지 않는다. 현재 운영 조회는 이번에 확인하지 않았으므로 `APPLIED_HISTORICAL_EVIDENCE_ONLY`다. 이전 재실행·원장 수정·새 ID 발급은0건이다. RTX A4000의160W 결정과 기존140W 근거는 기존 자료에 보존하며 이 준비 단계가 이를 다시 판정하지 않는다.

기록 간 다른 Canonical ID, 누락된 완료 제품, alias 수 불일치, 중복 page ID/이중 ledger 연결, 확인되지 않은 제목 연결이 발견되면 생성기는 오류로 중단한다. 서로 다른 embedded/ledger ID가 동일한 기록된 alias 계보로 설명되지 않으면 `AMBIGUOUS`로 표시한다. 현재 자료에는 해당 불일치가0건이다. 이것은 모델/SKU가 실제로 같다는 제조사 검증이 아니다.

## 원장 revision과 제목 이동

- queue205 Intel Core i5-12400F: 원래 영수증386과 snapshot393은 그대로 남겼다. 기존 이미지 추가 편집으로 설명된 이력을 표시하며 영수증을393으로 덮어쓰지 않았다.
- NVIDIA page ID136: 현재 저장소 제목 `NVIDIA RTX PRO 5000 Blackwell 48GB`, revision832와 이전 제목 리다이렉트 근거를 보존했다. 투영 구조는 유효하지만 별도 Record 저장/ID 연결은 미확인이다. [Issue #58](https://github.com/rokpolar/wiki-ai-extension/issues/58)의 과거 이동/메모리 버스 출처 충돌 문구를 현재 미완료 이동으로 오인하지 않는다. 실제 사양/출처 재검토는 ChatGPT Web의 후속 작업이다.
- 게시 결과의 `audit_index`는 page ID가 아니다. 게시3개는 기존 Backfill 큐의 page ID148/108/130으로 연결하고 revision827/828/829를 대조했다.

## 운영 확인이 필요한 후속 범위

현재 title/ID lookup, account/wiki binding, alias 연쇄와 운영 영수증, 저장 Record와 최신 Wiki 사양의 일치는 실제 읽기 권한·실시간 근거가 있는 후속 작업에서 확인한다. 정적 대조만으로 이를 현재 운영 PASS라고 보고하지 않는다. 삭제된 FormD `case:formd:t1-v2-1`은 제품 큐에 넣지 않고 별도 `ORPHAN_RECORD_REVIEW_REQUIRED`로 보존한다.
