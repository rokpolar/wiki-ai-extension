# Canonical Product ID 마이그레이션 Runbook

실행 환경: SFFWiki 운영 백엔드 / GitHub `rokpolar/wiki-ai-extension`.
상태: **PR #50에 구현/테스트 및 병합 후보 기록, 운영 DB 마이그레이션과 위키 수정 미실행**.
이 문서는 [정규 ID 계획](canonical-product-id-plan.json)을 기준으로 한다. 기존 302개 감사 큐와 7개 ID 계보를 삭제하지 않는다.

## 결정된 기준

- 정규 ID는 `category:identity_key(official manufacturer):identity_key(official model)`을 사용한다. 임의의 판매명, 색상, 지역 번역명은 식별자의 일부로 넣지 않는다. 제품 번호와 모델을 구별하는 숫자는 유지한다.
- 7건 중 **5건**은 이미 게시 ID가 규칙에 맞으므로 그대로 사용한다(ASUS Z890-I, Fractal Terra, LIAN LI A3-mATX/A4-H2O, Phanteks T30-120).
- **2건**은 공식 영문 모델 기준 신규 ID를 사용한다: `motherboard:msi:mpgb850iedgetiwifi`, `gpu:nvidia:rtxa4000`. 두 ID 모두 사전 조회 시 `not_started`였다. 같은 제품을 뜻하는 과거 한국어/유통명 ID는 별칭으로 보존한다.
- 공개 위키 문서는 제품당 1개만 유지한다. 제목을 나중에 고치더라도 기존 주소에는 리다이렉트를 둔다. 색상/패키징/라이저 옵션은 `skus`, 하드웨어 리비전 변경은 `revisions`로 구분한다.

## 기술적 선행 조건

현재 `backend/app/plugin/workflow.py:status()`는 `product_records`와 `document_publications`의 **원본** Product ID를 제목별로 합친다. 기존 Record를 새로운 ID로 단순 복제하면 상태가 계속 `ambiguous`가 된다.

따라서 단순히 `save_product_record`를 7회 호출하지 않는다. 다음 처리가 배포되어야 한다.

1. 현재 저장소의 `owner` 단위 별칭 저장소 `product_identity_aliases`: `legacy_id -> canonical_id`, Wiki 제목, 기록 시각을 보존한다. 운영 시 단일 Wiki 연결을 전제로 하며 이관 함수는 `owner`/`account_id`/`wiki_id` 영수증을 모두 검증한다. 하나의 legacy ID를 두 canonical ID로 매핑하는 행위는 거부한다.
2. 읽기 경로: `product_ids_for_title` 및 `workflow.status`에서 별칭을 정규 ID로 해석한 뒤 후보 수를 계산. 과거 게시 이력은 원본 Product ID와 `submission_id`를 변경하지 않으면서 정규 ID 조회에 함께 표시한다.
3. 쓰기 경로: 검증된 병합 Record를 정규 ID의 새 행으로 생성하고, 원본 Legacy Record 행과 `record_hash`, 출처, 이력은 삭제하지 않는다. 원본 ID는 별칭 등록 후 신규 Record·Draft 저장을 차단한다. Wiki의 더 최신 구성별 사양과 SKU를 검증 후 병합하며 last-write-wins를 금지한다.
4. `BEGIN IMMEDIATE` 단일 트랜잭션 안에서 제3 ID·기존 활성 Draft·미확정 게시 시도·제출한 Wiki revision 증거·원본 Record hash·게시 영수증을 검사한 후 별칭/Record 생성. 현재 서버 Wiki revision의 실시간 재조회는 별도 운영 단계에서 수행해야 하며 이 스크립트는 입력 revision 일치만 검증한다. 실패 시 백업 복사본을 삭제한다.
5. 기존 이미지 작업·작업 큐·완료 이력의 원본 ID 참조를 보존한다. 이 경로들은 아직 완전한 alias-aware 조회로 검증되지 않았으며 운영 적용 전 점검이 필요하다. 공개 게시 영수증 테이블은 일괄 UPDATE하지 않는다.
6. 새 Record가 없는 이전 ID로 직접 조회해도 정규 ID를 반환하도록 하되, 과거 ID와 기록은 사용자에게 추적 가능하게 제공한다.

## 공식 사양 검증 및 구성명 병합

- [제조사 공식 자료 재검증 보고서](official-fact-verification-2026-11-07.md)에서 7개 제품의 URL별 확인 항목을 관리한다.
- 정규화 후보 7개 모두 스키마 검증 통과. 공식 근거를 대조한 6개는 `approved` + `approval_scope=backup_copy_only`, NVIDIA 1개는 공식 출처 충돌로 `blocked_official_source_conflict`다. 운영 DB 승인/이전은 아직 없다.
- Fractal Terra는 옛 구성 2개와 공개 구성 2개의 중복을 제조사 Spine 1·7 수치로 확인한 후 합쳤다. 정규화 후보에는 5개 대표 구성만 남기되, 7단계×GPU 높이 2종의 전체 호환성 표를 `official_spine_reference`에 유지하고 구 구성명은 `approved_configuration_aliases`에서 대응시킨다.
- `identity_migration._preserve_facts`는 이제 단순히 SKU/구성 이름의 존재만 확인하지 않고, **SKU 옵션·색상, 각 구성의 조건·수치까지 비교**한다. 동일 이름으로 내용을 변경하거나 누락하면 차단한다. 구성명을 바꾸는 경우에도 동일 수치와 20자 이상의 제조사 근거가 포함된 별칭 매핑이 있어야 한다.
- A3-mATX 기본형 SKU는 `A3-mATX BLACK`/`A3-mATX WHITE` 두 개로 보충했다. Wood Edition과 Glass Edition은 현재 기본형 스틸 재질 사양에서 제외해 별도 버전/옵션 적용 범위를 추후 결정한다.
- NVIDIA RTX A4000 공식 자료는 140 W(제품 페이지·gtcs21 PDF)와 160 W(products/workstations PDF)로 상충한다. 위키 160 W를 오기라고 단정할 수 없으므로 후보 board_power를 확정하지 않고 `source_conflicts`에 두 값/출처를 보존한다. 위키 수정은 보류한다.


### 변경 근거 적용 전 체크

- [필드별 출처 검증 결과](canonical-merged-record-candidates.json)는 31개의 근거가 연결된 공통 필드 차이와 **NVIDIA 보드 전력 1개 공식 자료 충돌**을 별도로 구분한다. NVIDIA 140/160 W 중 어떤 값을 채택할지는 정하지 않는다.
- A4-H2O는 공식 유통사 [Dirac 제품 사양](https://dirac.co.jp/a4h2o/)에서 PCIe 3.0/4.0 출시형을 확인했다. 라이저 세대는 SKU별 `option`에 기록하고 섀시 하드웨어 리비전이라고 단정하지 않는다.
- MSI `MPG B850I EDGE TI WIFI`와 NVIDIA `RTX A4000`의 기존 공개 문서 출처에 들어 있던 한국어·유통명 적용 범위를 덮어쓰지 않는다. 현재 후보는 기존 출처 `applies_to`를 보존하며, 새 제조사 공식 모델의 필드는 이미 검증된 다른 공식 출처에 연결한다.
- `identity_migration._preserve_facts`가 위키 투영과 후보의 SKU·구성 세부값, Revision, 미정규 사실, source scope를 직접 검사한다. 회귀 테스트 `test_all_seven_real_candidates_preserve_live_projection_without_approval`가 모든 후보에서 이를 확인하도록 추가됐다.
- 후속 검토에서 비충돌 6개는 `approved`·`backup_copy_only`로 전환했고, NVIDIA는 계속 보류했다. 복사본 승인과 운영 DB·위키 쓰기 승인은 별개다.


## 69개 정규화 필드 및 위키 이력 메모 분리

- [필드 검토 기록](field-evidence-review-2026-11-07.md) 및 [병합 후보](canonical-merged-record-candidates.json)에서 69개 항목을 검토했다. 확정/unknown 68개는 변경 차이 31, 양쪽 일치 22, 제조사 근거 단독 필드 9, unknown 6개이며 NVIDIA `board_power` 1개는 공식 출처 140/160W 충돌로 별도 보류한다.
- NVIDIA RTX A4000의 기존 `unmapped_facts` 14개에는 실제 기술 사실 13개와 오래된 위키 revision 102를 언급한 관리 메모 1개가 혼재했다. 공개 Wiki 현재 revision은 821이며 과거 메모를 최신 리비전 증거로 해석하지 않는다.
- 새로운 `gpu:nvidia:rtxa4000` Record 후보에는 기술적 `unmapped_facts` **13개만** 포함한다. 관리 메모 원문은 `historical_evidence_note.original_entry`와 원래 Legacy Record에 남긴다.
- `approved_unmapped_fact_extractions.wiki_identity_note`는 명시적 사유와 `evidence_destination=immutable_original_record_snapshot`을 갖는다. 백업 복사본 마이그레이션에서 원본 `record_json` 전체를 `product_identity_migrations.original_record_json`에 보관한다. 누락 사유가 없는 `unmapped_facts` 삭제나 동일 이름 값 변경은 거부한다.
- `review_status=approved` **및** `approval_scope=backup_copy_only` 검사는 후보가 격리된 DB 사본에서만 사용되는 범위임을 제한한다. NVIDIA는 승인 대상이 아니며, 운영 DB와 위키는 수정하지 않는다.
- 별도 위키 사양 수정은 이 단계 밖의 작업이다. NVIDIA 160 W를 140 W로 자동 교정하지 않으며, [공식 출처 충돌](nvidia-rtx-a4000-official-power-conflict.md)이 해소될 때까지 전력 표기를 그대로 유지한다.

## 적용 전 필수 검증

- `canonical-product-id-plan.json`의 7개 `canonical_product_id`가 서로 고유하고 실제 위키 현재 revision이 manifest와 일치하는지 확인한다.
- 기존 저장 Record의 `record_hash`, 게시 영수증 `submission_id`/revision이 계획과 다르면 적용 중단.
- MSI와 NVIDIA의 새 ID에 예상 밖의 활성 Record/Draft/게시 이력이 생겼으면 적용 중단.
- SKU/옵션 손실 검사를 한다: Fractal Terra 3색 SKU와 5개 대표 구성, A4-H2O X3/A3(PCIe 3.0)·X4/A4(PCIe 4.0)·X5/A5(PCIe 5.0) 총 6개 SKU, Phanteks T30-120 단품/3팩 및 3개 모드.
- 사양 충돌 검사를 한다: NVIDIA 공식 제품 페이지 및 gtcs21 PDF는 140 W, products/workstations PDF는 160 W이므로 하나를 유일한 정답으로 채택하지 않는다. `source_conflicts`의 양쪽 대체값을 보존하며 GPU 이관은 보류한다.
- 기존 게시 ID 재사용을 선택한 5건도 **Record 이전 전에는** 제목 기준 조회가 `ambiguous`일 수 있다. 계획만으로 서버 상태가 해결됐다고 보고하지 않는다.


## 구현 파일과 실제 실행 조건

- 구현: `backend/app/plugin/identity_aliases.py`, `backend/app/plugin/identity_migration.py`, `backend/app/plugin/workflow.py`, `backend/app/plugin/publication_history.py`, `backend/app/plugin/store.py`.
- 회귀 테스트: `backend/tests/test_identity_migration.py`. 기존 product ID 조회가 두 ID를 반환하던 경우에도 정상 등록된 별칭은 정규 ID 한 건으로 해석한다.
- 입력 병합 후보: [canonical-merged-record-candidates.json](canonical-merged-record-candidates.json). 스키마 검증 7/7 통과, 복사본 전용 승인 6/7. `--queue-indices`를 생략한 전체 7개 실행은 보류 중인 NVIDIA 항목 때문에 `merged_record_review_required`로 실패한다.
- 공식 검토를 통과한 6개 후보만 `review_status=approved` 및 `approval_scope=backup_copy_only`다. 실행 시 Wiki revision·Record hash·게시 영수증·계정 범위를 다시 확인하고, 새 SQLite 복사본에서만 적용한다. NVIDIA 공식 전력은 미해결이다.
- 운영 백엔드 코드에 없는 별칭 기능을 플러그인 도구만으로 우회하려 하지 않는다. PR #50을 검증·배포하기 전 `save_product_record` 7회 호출은 금지한다.

운영자에게 승인된 검증 파일과 DB 백업이 준비된 뒤, 다음 명령으로 **원본을 변경하지 않는 복사본**을 만든다. 값 `<...>`은 실제 연결/운영 정보를 확인한 뒤 채운다.

```bash
cd backend
python -m app.plugin.identity_migration \
  --source /srv/sffwiki/data/plugin.sqlite3 \
  --output /srv/sffwiki/data/identity-migration-review.sqlite3 \
  --plan ../docs/audits/infobox-backfill/remediation/canonical-product-id-plan.json \
  --reviewed-records ../docs/audits/infobox-backfill/remediation/canonical-merged-record-candidates.json \
  --owner '<verified-owner>' \
  --wiki-id '<verified-wiki-id>' \
  --account-id '<verified-account-id>' \
  --queue-indices 140 175 245 246 257 269
```

`--source`와 `--output`이 같은 경로이거나 출력 파일이 이미 있으면 거부한다. 데이터 검증에 실패하면 신규 출력 파일을 삭제하며 기존 DB는 변경하지 않는다. **백업 복사본 실행 성공이 운영 배포를 의미하지는 않는다.**


## 부분 이관: NVIDIA 공식 출처 충돌 제외

- [NVIDIA 공식 PDF 출처 충돌](nvidia-rtx-a4000-official-power-conflict.md)을 확인했으므로 queue **261**은 `blocked_official_source_conflict` 상태이며 GPU 이관과 위키 전력 자동 수정이 금지된다.
- 이 버전의 마이그레이터는 `--queue-indices`로 **선택한 항목만** 새 SQLite 복사본에서 이관할 수 있다. 261을 제외한 대상은 140, 175, 245, 246, 257, 269이다.
- `--queue-indices`를 주지 않으면 기존과 같이 7건 전체를 선택하며, 261의 승인 상태가 보류돼 있으므로 실패해야 정상이다.
- 부분 이관도 원본 DB를 수정하지 않는다. 빠진 제품의 구 Record/게시 영수증은 원본대로 남겨두며, 다른 6건은 동일한 트랜잭션과 원본 해시·위키 revision 검사를 통과해야 한다.
- `--queue-indices 140 175 245 246 257 269`는 운영 DB를 직접 수정하는 명령이 아니라 **새 SQLite 사본만 생성하는 명령**이다.
- 실서버 원본 SQLite 파일과 `owner`/`account_id`/`wiki_id`를 이 대화에서 직접 확보하지 못했다. 운영 배포·DB 원본 교체·wiki 수정은 별도 검증 후 처리한다.

## 적용 순서 및 되돌리기

1. 운영 DB 백업 및 연결 계정/위키 범위 재확인.
2. 읽기 전용 Dry-run으로 7개 변경 전·후 ID, Wiki revision, 출처별 값 차이, SKU/옵션 유지 여부 출력.
3. `backend/app/plugin/identity_migration.py`를 사용해 **백업 복사본만** 생성한다. 각 건의 원본 Record와 게시 영수증은 원본 행 그대로 보존하고 신규 매핑 이력만 추가한다. 이미지 작업 등 기타 참조 테이블은 변경하지 않는다.
4. **운영 서버와 분리된 SQLite 복사본에서만** 검증한다. 원본 대비 (a) 새 canonical Record 6건, (b) 지정 legacy ID의 정규 별칭, (c) `product_identity_migrations` 이력 6건, (d) `document_publications`의 원본 영수증/리비전 보존, (e) 원본 Record·비대상 NVIDIA Record·Draft·이미지 작업 데이터 불변, (f) `PRAGMA integrity_check` 결과를 확인한다. 예상 별칭 증가량은 7건(기존 Record ID 6개 + MSI의 기존 게시 ID 1개)이며 기존 별칭 수와 **차이값**으로 비교한다. 정규화 결과가 모두 단일 ID로 해석되는지는 복사본에 연결한 격리 테스트에서 확인한다.
5. **운영 SFFWiki 도구 호출은 복사본 검증을 대체하지 못한다.** 복사본을 만들기만 한 상태에서 `get_product_draft_status(wiki_title=...)`는 여전히 운영 원본 DB를 읽으므로 `ambiguous`가 유지될 수 있다. 이를 복사본 이전 실패로 판정하지 말고, 복사본 SQL/격리 테스트 결과와 구분해 보고한다.
6. 복사본 검증을 통과해도 운영 적용은 자동으로 승인되지 않는다. PR 코드 리뷰, 별칭 의존 조회 경로(이미지/작업 큐 등) 검사, 배포 창구 및 운영 DB 교체·복구 계획을 별도 승인받는다. **승인된 운영 적용 이후에만** SFFWiki 도구로 제목/옛 ID/새 ID를 재조회하여 canonical ID 1건과 기존 게시 기록 보존을 확인한다.
7. 공개 표제/사양 및 나머지 구성별 보완은 별도 위키 편집 승인과 최신 revision guard 이후 적용한다. NVIDIA RTX A4000은 공식 사양 충돌 해소 전 이관·자동 편집 금지. 기존 문서를 중복 생성하지 않는다.
8. 복사본 검증 실패 시 복사본을 폐기한다. 향후 별도 승인된 운영 배포에서 실패하면 사전 백업으로 복구하고 결과를 이력에 추가한다. 원본 게시 영수증 revision은 유지한다.

## 회귀 테스트

- 7개 정상 mapping 조회 및 5개 기존 ID 유지/2개 신규 ID 전환.
- 각 과거 ID로 조회 시 동일 canonical ID에 도달하고 게시 영수증 원본 ID/revision은 보존.
- 동일 마이그레이션 재실행 시 무변경(idempotent).
- 중간에 새 Record/세 번째 ID/새 Draft/실패한 hash/달라진 Wiki revision/미완료 게시 시도가 있으면 트랜잭션 중단.
- SKU 수량/옵션과 조건별 수치, `revisions`, `configurations`, `sources`와 원본 `applies_to`, `source_conflicts`, `unmapped_facts`, 과거 `aliases`가 손실되지 않음.
- 서로 다른 공식 모델/하드웨어 리비전으로의 잘못된 alias 생성 거부.
- 위키 쓰기와 이미지 업로드가 마이그레이션 과정에서 발생하지 않음.

2026-11-07 SFFWiki 재조회 결과(위키 리비전 7/7, 저장 Record 해시 7/7 일치, 조회 상태 7/7 ambiguous)와 운영 DB 미접근 상태는 [복사본 이전 사전 점검 기록](backup-copy-preflight-2026-11-07.md)을 참고한다.

이 문서는 **적용 준비 문서**다. 현재 서버에는 아직 별칭 기능/마이그레이션이 배포되지 않았으며 SFFWiki의 Product Record와 위키 문서는 변경하지 않았다.
