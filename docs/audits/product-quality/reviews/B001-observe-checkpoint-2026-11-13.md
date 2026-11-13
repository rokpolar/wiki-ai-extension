# B001 revision OBSERVE 정식 체크포인트 — 2026-11-13 KST

기존 브랜치 `docs/62-b001-live-audit-2026-11-12`의 Draft PR #85에 보존하는 GitHub 전용 감사 기록이다. 기준 commit은 `28aba1009ceadf9ef10ebf781db97613d61da5f0`이며, 이 보고서를 포함한 작업 commit은 PR #85와 Issue #62에 기록한다. 기존 사전검사·조사 보고서는 당시 기록으로 보존한다. 현재 상태는 이 보고서와 CLI가 우선한다.

## 실제 실행 결과

- 실행 전 `validate`, `next`, `batch --batch B001` 성공. 전체 312개, B001 35개, 이벤트 0개, B001 READY·활성 세션 없음. 관찰 7건 모두 미적용이며 제목·기존 revision·저장된 Web 조회 결과와 충돌 없음.
- 아래 `observe` 명령을 한 번 실행하여 7건 성공·0건 실패. 중복 관찰 이벤트 없음.
- 새 이벤트: [`events/00000001.json`](../events/00000001.json), type `OBSERVE`, sequence `1`.
- 이전 head: `5d62c0f050958536b975032e1f17bea979ed418a91905ae0ec71ba5b5672525b`.
- 새 head: `51f230e70d797d5fe7da9e87b567a64836634dfbb5a577a2a4943529b2069cd3`.

```sh
cd backend
.venv/bin/python -m app.cli.product_quality_audit observe \
  --file ../docs/audits/product-quality/reviews/B001-revision-observations-2026-11-12.json \
  --expected-head 5d62c0f050958536b975032e1f17bea979ed418a91905ae0ec71ba5b5672525b
```

위 명령은 실행 이력이다. 같은 관찰 패킷을 다시 실행하지 않는다.

| page_id | 제품 | 이전 → 반영 revision |
|---:|---|---:|
| 110 | Fractal Terra | 817 → 839 |
| 141 | CORSAIR SF750 Platinum ATX 3.1 | 809 → 837 |
| 142 | CORSAIR SF1000 Platinum ATX 3.1 | 810 → 841 |
| 143 | CORSAIR SF850 Platinum ATX 3.1 | 807 → 838 |
| 147 | SSUPD MESHROOM D | 815 → 842 |
| 150 | LIAN LI A4-H2O | 814 → 836 |
| 153 | Phanteks T30-120 | 816 → 840 |

7개 모두 `review_status=RECHECK_REQUIRED`, `projection_valid=null`, `projection_validation_status=RECHECK_REQUIRED`로 전환됐다. 식별·사양·출처·SKU·이미지 검증은 모두 `NOT_VERIFIED`다. Web의 이전 구조 정상 기록만으로 현재 감사 큐의 재검사를 건너뛰지 않는다.

## 상태와 보존 검증

| 범위 | 현재 상태 |
|---|---|
| 전체 제품 | 312개: PENDING 305 / RECHECK_REQUIRED 7 / COMPLETED 0 |
| B001 | 35개: PENDING 28 / RECHECK_REQUIRED 7 / COMPLETED 0 |
| 배치 | 9개 모두 READY, B001 session_id=null |
| 다음 재개 | B001, 미완료 35개 |

실행 후 `validate`, `status`, `next`, `batch --batch B001` 모두 exit 0. 이벤트 predecessor·hash 및 queue/progress head가 일치한다. 실행 전 이벤트는 0개였으며 이력 삭제·수정은 없다. 변경 없는 B001 28개와 전체 나머지 305개 제품 객체는 그대로다. 312개 모두 초기 identity, Product ID, Canonical/alias, 게시 영수증 revision, 결과 이력을 보존했다. 기존 감사 파일 중 queue/progress 외 91개는 파일 SHA-256까지 동일하다. `inventory.json`, 초기 스냅샷, 기존 보고서도 변경하지 않았다.

기계 검증 44항목과 35개 재개 목록은 [검증 JSON](B001-observe-validation-2026-11-13.json)에 기록했다. CLI와 비교 검사는 오프라인이며, 저장된 Web 관찰의 연결을 검증한다. Wiki 서버의 현재 revision이나 제조사 사실·이미지 권리를 새로 조회한 결과가 아니다.

## 테스트

- 요청에 적힌 `tests/test_quality_*.py` 경로는 현재 브랜치에 없어 첫 명령은 exit 4, 테스트 미실행.
- 실제 경로 `tests/audits/` 실행은 처음에 70 passed / 1 failed. 초기 준비 상태 테스트가 실제 감사 자료의 sequence를 항상 0으로 가정한 것이 원인이다.
- 해당 초기 상태 검사는 전체 312개를 임시 fixture에 초기화하여 기존 보장을 유지했다. 별도 실제 체크포인트 테스트는 제품 집합·초기 identity·ID·별칭·영수증 보존을 검사한다. 테스트를 맞추기 위한 감사 데이터·해시·CLI 구현 수정은 없다.
- 최종 `.venv/bin/pytest -q tests/audits/test_quality_identity.py tests/audits/test_quality_workflow.py`: 72 passed.
- 변경 테스트 파일의 Ruff check 및 format 검사 통과. 전체 백엔드 테스트는 실행하지 않았다.

## ChatGPT Web 재개 지점

1. 이 브랜치의 최신 GitHub 상태를 받고 `validate → next → batch --batch B001`로 실제 head를 확인한다. 최신 head로 Web 소유 session을 `start`하고 GitHub에 체크포인트를 보존한다.
2. 위 7개 재검사 제품부터 Wiki 최신 page ID·제목·revision·구조를 다시 조회한다. B001 35개 모두 제품별 5-check는 아직 미완료다. 전체 목록은 검증 JSON의 `resume.review_targets`에 있다.
3. 남은 사양·출처 claim/locator·SKU/revision 조건·이미지 모델/재사용 권리를 확인한다. 사전 구조 감사는 35개 source_links를 검사하지 않았고 이미지 권리도 완료하지 않았다. 108/130/136/150/152 이미지 파일의 존재 확인은 재사용 허가가 아니다.
4. 우선 후속: 106 A3-mATX 에디션별 소재·포함품/SKU, 108 Z5i PCIe 3.0 연장 케이블, 130 Fractal North 브래킷·간섭 조건 서술, 136 RTX PRO 5000 48GB ID 연결, 147 Meshroom D USB 세대 명칭 충돌, 148 ZOTAC 원문 접근 제한. 108/130은 편집 후보 기록만 있고 이번 단계에서 편집하지 않았다. Issue #66 검증기 필드 소실 회귀도 해결됐다고 판단하지 않는다.
5. 완료 결과 확정 직전 `latest_wiki_read`를 기록한다. 추가 revision 변화가 있으면 새 관찰을 먼저 반영하고, 실제 다섯 항목을 충족한 제품만 결과 import한다.

Wiki·Record·운영 DB·이미지·Product ID·Canonical·게시 영수증 쓰기, main 직접 커밋, 배포, PR 병합은 수행하지 않았다. PR #85는 Draft로 유지하며 Issue #62는 열린 상태로 둔다.
