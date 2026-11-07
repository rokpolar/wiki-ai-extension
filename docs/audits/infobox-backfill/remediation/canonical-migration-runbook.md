# Canonical Product ID 마이그레이션 Runbook

실행 환경: SFFWiki 운영 백엔드 / GitHub `rokpolar/wiki-ai-extension`.
상태: 별도 승인 후 운영 DB 교체·main 배포 및 7건 조회 검증 완료. 공개 Wiki 수정 미실행. [실제 운영 결과](production-migration-2026-11-07.md)와 이전 [사본 검증 보고서](backup-copy-validation-2026-11-07.md) 참고.
이 문서는 [정규 ID 계획](canonical-product-id-plan.json)을 기준으로 한다. 기존 302개 감사 큐와 7개 ID 계보를 삭제하지 않는다.

## 결정된 기준

- 정규 ID는 `category:identity_key(official manufacturer):identity_key(official model)`을 사용한다. 임의의 판매명, 색상, 지역 번역명은 식별자의 일부로 넣지 않는다. 제품 번호와 모델을 구별하는 숫자는 유지한다.
- 7건 중 **5건**은 이미 게시 ID가 규칙에 맞으므로 그대로 사용한다(ASUS Z890-I, Fractal Terra, LIAN LI A3-mATX/A4-H2O, Phanteks T30-120).
- **2건**은 공식 영문 모델 기준 신규 ID를 사용한다: `motherboard:msi:mpgb850iedgetiwifi`, `gpu:nvidia:rtxa4000`. 두 ID 모두 사전 조회 시 `not_started`였다. 같은 제품을 뜻하는 과거 한국어/유통명 ID는 별칭으로 보존한다.
- 공개 위키 문서는 제품당 1개만 유지한다. 제목을 나중에 고치더라도 기존 주소에는 리다이렉트를 둔다. 색상/패키징/라이저 옵션은 `skus`, 하드웨어 리비전 변경은 `revisions`로 구분한다.

## 기술적 선행 조건

이전 운영 코드 `5cc00b384bc7`/`3cb572fc5e2c`는 원본 Product ID를 제목별로 합쳤다. 현재 배포 `f2ffdde9…`는 별칭을 먼저 해석한다. 구 코드에 새 DB만 연결하면 실제 사본에서 7개 제목 모두 `ambiguous`가 되므로 코드와 DB를 함께 적용해야 한다.

따라서 단순히 `save_product_record`를 7회 호출하지 않는다. 다음 처리가 배포되어야 한다.

1. 현재 저장소의 `owner` 단위 별칭 저장소 `product_identity_aliases`: `legacy_id -> canonical_id`, Wiki 제목, 기록 시각을 보존한다. 운영 시 단일 Wiki 연결을 전제로 하며 이관 함수는 `owner`/`account_id`/`wiki_id` 영수증을 모두 검증한다. 하나의 legacy ID를 두 canonical ID로 매핑하는 행위는 거부한다.
2. 읽기 경로: `product_ids_for_title` 및 `workflow.status`에서 별칭을 정규 ID로 해석한 뒤 후보 수를 계산. 과거 게시 이력은 원본 Product ID와 `submission_id`를 변경하지 않으면서 정규 ID 조회에 함께 표시한다.
3. 쓰기 경로: 검증된 병합 Record를 정규 ID의 새 행으로 생성하고, 원본 Legacy Record 행과 `record_hash`, 출처, 이력은 삭제하지 않는다. 원본 ID는 별칭 등록 후 신규 Record·Draft 저장을 차단한다. Wiki의 더 최신 구성별 사양과 SKU를 검증 후 병합하며 last-write-wins를 금지한다.
4. `BEGIN IMMEDIATE` 단일 트랜잭션 안에서 제3 ID·기존 활성 Draft·미확정 게시 시도·제출한 Wiki revision 증거·원본 Record hash·게시 영수증을 검사한 후 별칭/Record 생성. 현재 서버 Wiki revision의 실시간 재조회는 별도 운영 단계에서 수행해야 하며 이 스크립트는 입력 revision 일치만 검증한다. 실패 시 백업 복사본을 삭제한다.
5. 기존 이미지 작업·작업 큐·완료 이력의 원본 ID 참조를 보존한다. 실제 사본에서 기존 이미지 작업 5건의 Canonical ID 조회를 검증했다. 이미지 작업/후보의 기존 ID 결합은 유지하며 Work 큐 비교와 저장 진행은 별칭을 해석한다. 실제 대상 큐/완료/Draft 링크는 0건이므로 큐별칭과 중복 차단은 fixture로 검증했다. 공개 게시 영수증과 완료 기록은 일괄 UPDATE하지 않는다.
6. 새 Record가 없는 이전 ID로 직접 조회해도 정규 ID를 반환하도록 하되, 과거 ID와 기록은 사용자에게 추적 가능하게 제공한다.

## 공식 사양 검증 및 구성명 병합

- [제조사 공식 자료 재검증 보고서](official-fact-verification-2026-11-07.md)에서 7개 제품의 URL별 확인 항목을 관리한다.
- 정규화 후보 7개 모두 스키마 검증 통과. **7개 전부** `approved` + `approval_scope=backup_copy_only`다. RTX A4000은 공식 자료 간 140W/160W 차이를 유지하되 사용자 편집 결정에 따라 160W를 기준값으로 선택했다. 이 사본 검토 승인과 구별되는 별도 운영 승인 후 실제 이전을 완료했다. [운영 결과](production-migration-2026-11-07.md)를 참고한다.
- Fractal Terra는 옛 구성 2개와 공개 구성 2개의 중복을 제조사 Spine 1·7 수치로 확인한 후 합쳤다. 정규화 후보에는 5개 대표 구성만 남기되, 7단계×GPU 높이 2종의 전체 호환성 표를 `official_spine_reference`에 유지하고 구 구성명은 `approved_configuration_aliases`에서 대응시킨다.
- `identity_migration._preserve_facts`는 이제 단순히 SKU/구성 이름의 존재만 확인하지 않고, **SKU 옵션·색상, 각 구성의 조건·수치까지 비교**한다. 동일 이름으로 내용을 변경하거나 누락하면 차단한다. 구성명을 바꾸는 경우에도 동일 수치와 20자 이상의 제조사 근거가 포함된 별칭 매핑이 있어야 한다.
- A3-mATX 기본형 SKU는 `A3-mATX BLACK`/`A3-mATX WHITE` 두 개로 보충했다. Wood Edition과 Glass Edition은 현재 기본형 스틸 재질 사양에서 제외해 별도 버전/옵션 적용 범위를 추후 결정한다.
- NVIDIA RTX A4000 공식 자료는 140 W(제품 페이지·gtcs21 PDF)와 160 W(products/workstations PDF)로 상충한다. **사용자의 명시적 결정으로 `board_power=160 W`를 채택**하고, 140 W 공식 자료는 정규 Record의 `sources`, `unmapped_facts.board_power_official_document_discrepancy`, 원본 Record 스냅샷과 검토 근거에 보존한다. 기존 Wiki도 160 W이므로 자동 수정하지 않는다.


### 변경 근거 적용 전 체크

- [필드별 출처 검증 결과](canonical-merged-record-candidates.json)는 32개의 근거가 연결된 공통 필드 차이를 구분하며 NVIDIA 보드 전력은 160W로 편집 확정했다. 단, NVIDIA의 서로 다른 공식 자료(140W/160W)는 출처 차이로 별도 보존한다.
- A4-H2O는 공식 유통사 [Dirac 제품 사양](https://dirac.co.jp/a4h2o/)에서 PCIe 3.0/4.0 출시형을 확인했다. 라이저 세대는 SKU별 `option`에 기록하고 섀시 하드웨어 리비전이라고 단정하지 않는다.
- MSI `MPG B850I EDGE TI WIFI`와 NVIDIA `RTX A4000`의 기존 공개 문서 출처에 들어 있던 한국어·유통명 적용 범위를 덮어쓰지 않는다. 현재 후보는 기존 출처 `applies_to`를 보존하며, 새 제조사 공식 모델의 필드는 이미 검증된 다른 공식 출처에 연결한다.
- `identity_migration._preserve_facts`가 위키 투영과 후보의 SKU·구성 세부값, Revision, 미정규 사실, source scope를 직접 검사한다. 회귀 테스트 `test_all_seven_real_candidates_preserve_live_projection`가 모든 후보에서 이를 확인하도록 추가됐다.
- 후속 사용자 결정에 따라 NVIDIA까지 포함한 **7개 모두** `approved`·`backup_copy_only`로 전환했다. 160W가 제조사 자료 간 차이를 없애지는 않는다. 복사본 승인과 운영 DB·위키 쓰기 승인은 별개다.


## 69개 정규화 필드 및 위키 이력 메모 분리

- [필드 검토 기록](field-evidence-review-2026-11-07.md) 및 [병합 후보](canonical-merged-record-candidates.json)에서 69개 항목을 검토했다. 확정/unknown 69개는 변경 차이 32(160W로 편집 선택한 NVIDIA `board_power` 포함), 양쪽 일치 22, 제조사 근거 단독 필드 9, unknown 6개다. 140W 공식 자료와 이전 저장 Record는 역사적 근거로 보존한다.
- NVIDIA RTX A4000의 기존 `unmapped_facts` 14개에는 실제 기술 사실 13개와 오래된 위키 revision 102를 언급한 관리 메모 1개가 혼재했다. 공개 Wiki 현재 revision은 821이며 과거 메모를 최신 리비전 증거로 해석하지 않는다.
- 새로운 `gpu:nvidia:rtxa4000` Record 후보에는 기술적 `unmapped_facts` **13개**와 공식 전력 자료 차이에 대한 **출처 이력 메모 1개**를 포함한다. 별도의 과거 Wiki 관리 메모 원문은 `historical_evidence_note.original_entry`와 원래 Legacy Record에 남긴다.
- `approved_unmapped_fact_extractions.wiki_identity_note`는 명시적 사유와 `evidence_destination=immutable_original_record_snapshot`을 갖는다. 백업 복사본 마이그레이션에서 원본 `record_json` 전체를 `product_identity_migrations.original_record_json`에 보관한다. 누락 사유가 없는 `unmapped_facts` 삭제나 동일 이름 값 변경은 거부한다.
- `review_status=approved` **및** `approval_scope=backup_copy_only` 검사는 후보가 격리된 DB 사본에서만 사용되는 범위임을 제한한다. NVIDIA도 DB **사본** 검증 대상이지만 운영 DB와 위키는 수정하지 않는다.
- 별도 위키 사양 수정은 이 단계 밖의 작업이다. NVIDIA의 160 W Wiki 표기는 이미 선택한 값과 동일해 수정하지 않으며, [공식 자료 차이 이력](nvidia-rtx-a4000-official-power-conflict.md)을 삭제하거나 140 W를 잘못된 출처라고 주장하지 않는다.

## 적용 전 필수 검증

- `canonical-product-id-plan.json`의 7개 `canonical_product_id`가 서로 고유하고 실제 위키 현재 revision이 manifest와 일치하는지 확인한다.
- 기존 저장 Record의 `record_hash`, 게시 영수증 `submission_id`/revision이 계획과 다르면 적용 중단.
- MSI와 NVIDIA의 새 ID에 예상 밖의 활성 Record/Draft/게시 이력이 생겼으면 적용 중단.
- SKU/옵션 손실 검사를 한다: Fractal Terra 3색 SKU와 5개 대표 구성, A4-H2O X3/A3(PCIe 3.0)·X4/A4(PCIe 4.0)·X5/A5(PCIe 5.0) 총 6개 SKU, Phanteks T30-120 단품/3팩 및 3개 모드.
- 사양 출처 이력을 검증한다: NVIDIA 공식 제품 페이지 및 gtcs21 PDF는 140 W, products/workstations PDF는 160 W이다. **SFFWiki 편집 기준 160 W**를 기록하고 140 W 자료·기존 저장 Record 140 W를 이력으로 보존한다. 이 결정만으로 운영 이전을 승인하지 않는다.
- 기존 게시 ID 재사용을 선택한 5건도 **Record 이전 전에는** 제목 기준 조회가 `ambiguous`일 수 있다. 계획만으로 서버 상태가 해결됐다고 보고하지 않는다.


## 구현 파일과 실제 실행 조건

- 구현: `backend/app/plugin/identity_aliases.py`, `backend/app/plugin/identity_migration.py`, `backend/app/plugin/workflow.py`, `backend/app/plugin/publication_history.py`, `backend/app/plugin/store.py`.
- 회귀 테스트: `backend/tests/test_identity_migration.py`. 기존 product ID 조회가 두 ID를 반환하던 경우에도 정상 등록된 별칭은 정규 ID 한 건으로 해석한다.
- 입력 병합 후보: [canonical-merged-record-candidates.json](canonical-merged-record-candidates.json). 스키마 검증 7/7 통과, 복사본 전용 승인 7/7. 전체 7개 실행도 복사본에 한해서 허용되며 모든 데이터/범위 검사는 동일하게 적용된다.
- 7개 후보 모두 `review_status=approved` 및 `approval_scope=backup_copy_only`다. 실행 시 Wiki revision·Record hash·게시 영수증·계정 범위를 다시 확인하고, 새 SQLite 복사본에서만 적용한다. NVIDIA 공식 자료 차이는 편집 선택과 구별해 이력으로 보존한다.
- 운영 백엔드 코드에 없는 별칭 기능을 플러그인 도구만으로 우회하려 하지 않는다. PR #50을 검증·배포하기 전 `save_product_record` 7회 호출은 금지한다.

운영 원본의 확인된 경로는 호스트 `/var/lib/docker/volumes/wiki_ai_extension_plugin_data/_data/plugin.sqlite3`와 컨테이너 `/data/plugin/plugin.sqlite3`다. 현재 배포에는 PR #50/#53의 구현이 포함돼 있다. 재실행 시에도 운영 파일을 직접 변경하는 대신 새 원본 사본과 격리 환경에서 검사한다.

SQLite Backup API로 만든 비공개 원본 사본을 준비한 뒤, PR #50 체크아웃의 격리 환경에서 다음 명령을 사용한다. 실제 검증도 이 두 단계로 수행했다. `<...>`에는 확인된 비공개 경로/계정 범위를 넣는다. 출력은 원본과 다른 새 파일이어야 한다.

```bash
cd backend
python -m app.plugin.identity_migration \
  --source '<sqlite-backup-api-snapshot>' \
  --output '<new-private-review-copy>' \
  --plan ../docs/audits/infobox-backfill/remediation/canonical-product-id-plan.json \
  --reviewed-records ../docs/audits/infobox-backfill/remediation/canonical-merged-record-candidates.json \
  --owner 'Sffwikibot' \
  --wiki-id '<verified-wiki-id>' \
  --account-id '<verified-account-id>' \
  --queue-indices 140 175 245 246 257 261 269
```

`--source`와 `--output`이 같은 경로이거나 출력/출력 보조 파일이 이미 있으면 거부한다. CLI는 읽기 전용 원본 연결에서 64페이지씩 백업하고 BUSY/LOCKED 또는 10초 초과 시 중단한다. 데이터 검증에 실패하면 연결을 닫고 신규 출력과 생성된 보조 파일을 삭제한다. 기존 DB는 변경하지 않는다. 백업 복사본 실행 성공은 운영 배포 승인이 아니다.


## 전체 7건 사본 이전: NVIDIA 160 W 편집 선택 포함

- 사용자 결정(2026-11-07)으로 queue 261은 `board_power=160 W`를 적용한 `approved` / `backup_copy_only`로 전환했다. 기존 위키 160 W는 그대로 두고 운영 DB 원본은 수정하지 않는다.
- 선택 대상은 `140, 175, 245, 246, 257, 261, 269`으로 명시한다. `--queue-indices` 생략도 현재 7건 전체를 선택하지만, 운영 검증 기록에는 명시 선택을 권장한다.
- NVIDIA 공식 페이지·gtcs21 PDF의 140 W와 workstations PDF의 160 W가 서로 다르다는 사실은 유지한다. 이전 저장 Record의 140 W는 불변 원본 Record 및 마이그레이션 이력에 남고, Canonical Record의 `unmapped_facts.board_power_official_document_discrepancy`에도 근거를 기록한다.
- 현재 `normalize_record`는 `source_conflicts`에 활성 optional 충돌이 있으면 대상 확정 필드를 렌더링에서 제거한다. 그러므로 신규 Canonical Record의 활성 `source_conflicts`에서 해당 항목을 비우고, 근거 차이는 `sources`, `unmapped_facts`, 검토 메타데이터 및 불변 원본 스냅샷에 보존한다.
- 7건 전체 실행이라도 단일 트랜잭션·Wiki revision·원본 Record hash·게시 영수증/owner/account/wiki/제3 ID 검사·출처 보존은 완화하지 않는다.
- 실제 원본 SQLite 경로와 7건의 단일 owner/account/wiki 범위를 확인하고 사본 검증을 완료했다. 전체 계정 식별자는 비공개 로그에 보관한다. 운영 배포·DB 원본 교체·Wiki 수정은 별도 승인 후 처리한다.

## 적용 순서 및 되돌리기

1. 운영 DB 백업 및 연결 계정/위키 범위 재확인.
2. 읽기 전용 Dry-run으로 7개 변경 전·후 ID, Wiki revision, 출처별 값 차이, SKU/옵션 유지 여부 출력.
3. `backend/app/plugin/identity_migration.py`를 사용해 **백업 복사본만** 생성한다. 각 건의 원본 Record와 게시 영수증은 원본 행 그대로 보존하고 신규 매핑 이력만 추가한다. 이미지 작업 등 기타 참조 테이블은 변경하지 않는다.
4. **운영 서버와 분리된 SQLite 복사본에서만** 검증한다. 원본 대비 (a) 새 canonical Record 7건, (b) 지정 legacy ID의 정규 별칭, (c) `product_identity_migrations` 이력 7건, (d) `document_publications`의 원본 영수증/리비전 보존, (e) 원본 Record 7건·Draft·이미지 작업 데이터 불변, (f) `PRAGMA integrity_check` 결과를 확인한다. 예상 별칭 증가량은 9건(기존 Record ID 7개 + MSI/NVIDIA의 기존 게시 ID 각 1개)이며 기존 별칭 수와 **차이값**으로 비교한다. 정규화 결과가 모두 단일 ID로 해석되는지는 복사본에 연결한 격리 테스트에서 확인한다.
5. **운영 SFFWiki 도구 호출은 복사본 검증을 대체하지 못한다.** 복사본을 만들기만 한 상태에서 `get_product_draft_status(wiki_title=...)`는 여전히 운영 원본 DB를 읽으므로 `ambiguous`가 유지될 수 있다. 이를 복사본 이전 실패로 판정하지 말고, 복사본 SQL/격리 테스트 결과와 구분해 보고한다.
6. 복사본 검증을 통과해도 운영 적용은 자동으로 승인되지 않는다. PR 코드 리뷰, 별칭 의존 조회 경로(이미지/작업 큐 등) 검사, 배포 창구 및 운영 DB 교체·복구 계획을 별도 승인받는다. **승인된 운영 적용 이후에만** SFFWiki 도구로 제목/옛 ID/새 ID를 재조회하여 canonical ID 1건과 기존 게시 기록 보존을 확인한다.
7. 공개 표제/사양 및 나머지 구성별 보완은 별도 위키 편집 승인과 최신 revision guard 이후 적용한다. NVIDIA RTX A4000은 위키 기준 160 W로 선택했으나 Wiki 자동 편집은 수행하지 않으며, 공식 140 W 이력은 보존한다. 기존 문서를 중복 생성하지 않는다.
8. 복사본 검증 실패 시 복사본을 폐기한다. 향후 별도 승인된 운영 배포에서 실패하면 사전 백업으로 복구하고 결과를 이력에 추가한다. 원본 게시 영수증 revision은 유지한다.

## 회귀 테스트

- 7개 정상 mapping 조회 및 5개 기존 ID 유지/2개 신규 ID 전환. NVIDIA Canonical Record 전력 160 W와 legacy Record 140 W의 동시 보존을 검증.
- 각 과거 ID로 조회 시 동일 canonical ID에 도달하고 게시 영수증 원본 ID/revision은 보존.
- 동일 마이그레이션 재실행 시 무변경(idempotent).
- 중간에 새 Record/세 번째 ID/새 Draft/실패한 hash/달라진 Wiki revision/미완료 게시 시도가 있으면 트랜잭션 중단.
- SKU 수량/옵션과 조건별 수치, `revisions`, `configurations`, `sources`와 원본 `applies_to`, `source_conflicts`, `unmapped_facts`, 과거 `aliases`가 손실되지 않음.
- 서로 다른 공식 모델/하드웨어 리비전으로의 잘못된 alias 생성 거부.
- 위키 쓰기와 이미지 업로드가 마이그레이션 과정에서 발생하지 않음.

2026-11-07의 초기 점검은 [사전 점검 기록](backup-copy-preflight-2026-11-07.md)에, 이후 실제 운영 사본 검증(7개 Record/7개 원장/별칭 9개 증가, 비대상 52개 테이블 동일)은 [최종 검증 보고서](backup-copy-validation-2026-11-07.md)에 기록했다. 원본과 공개 Wiki는 변경하지 않았다.

이 문서의 초기 준비 단계를 거쳐 별칭 기능과 7건 이전을 운영에 적용했다. Legacy Record와 게시 영수증은 보존했으며 Wiki 문서는 변경하지 않았다. 최신 상태는 [운영 결과](production-migration-2026-11-07.md)에 있다.

## 운영 교체와 롤백 — 별도 승인 후 실행

아래 절차는 별도 승인 후 2026-11-07 운영 적용에 사용했다. 구체적인 실행/실패 복구 결과는 [운영 보고서](production-migration-2026-11-07.md)에 있다. 향후 재실행도 별도 승인과 새 원본 백업이 필요하며, 이전 검증 사본을 운영 파일에 그대로 덮어쓰지 않는다.

1. 최종 PR HEAD의 CI와 운영 적용 승인을 확인한다. 유지보수 시간에 외부 쓰기 진입과 큐 소비를 막고 진행 중인 게시/이미지 작업을 정리한다. 확인된 DB 공유 컨테이너는 `ai_extension_plugin`, `ai_extension_api`, `ai_extension_source_worker`다. 추가 컨테이너·호스트 작업·SQLite 연결이 있는지 다시 조사한다.
2. 모든 DB 작성자를 중단하고 기존 SQLite 연결이 닫혔는지 확인한다. 파일 경로만 바꾸면 기존 프로세스는 이전 inode와 WAL을 계속 사용할 수 있다. 실행 중 파일 교체나 일부 서비스만의 순차 재시작을 허용하지 않는다.
3. 중단 시점의 실제 경로, 파일 uid/gid/mode, DB/WAL 상태, owner/account/wiki 범위를 다시 확인한다. SQLite Backup API로 별도 0700 디렉터리에 새로운 원본 백업을 만들고 0600으로 보관한다. `integrity_check=ok`, 원본 Record hash 7개와 최신 게시 영수증, 양쪽 게시 원장, 활성/미확정 작업을 재검사한다. 백업 API가 커밋된 WAL 페이지를 포함하므로 원본 main 파일만 복사하는 방법으로 대체하지 않는다.
4. 중단된 상태에서 새 백업으로만 마이그레이션 CLI를 실행한다. 신규 Record/원장/별칭은 한 트랜잭션에 생성된다. 초기화에 따른 스키마 준비는 사본에서 그 전에 실행된다. 이전 검증 보고서의 고정 사본은 이 시점의 새 운영 데이터 대신 사용할 수 없다.
5. 원본 백업 대비 기존 모든 행을 비교하고 신규 7/7/9 증가량, SKU·구성·Revision·출처, NVIDIA 신규 160W/기존 140W, `integrity_check`를 검사한다. 출력에 연결한 격리 코드로 제목·옛 ID·새 ID와 이미지/큐 참조를 확인한다. 외부 Wiki의 현재 revision 7개는 마이그레이션 직전과 교체 직전에 읽는다. CLI 자체는 실시간 Wiki API를 조회하지 않으므로 이 검사를 생략하지 않는다. 하나라도 달라지면 교체를 중단하고 재검토한다.
6. 사본을 연 검증 프로세스까지 모두 종료한다. SQLite Backup API로 검증된 출력에서 별도 설치용 DB 이미지를 생성하고 연결을 닫는다. WAL에만 남은 데이터를 누락한 파일을 설치하지 않는다. 설치 이미지의 무결성·전체 행·파일 해시와 운영 uid/gid/mode를 확인한다.
7. 구 코드 release와 중단 시점 원본 백업을 한 복구 세트로 보존한다. DB를 바꿀 때 기존 main/WAL을 서로 일치하는 세트로 격리한다. 이전 DB의 `-wal`/`-shm`/`-journal`을 새 main 옆에 남기거나 새 DB의 보조 파일과 섞지 않는다. 새 DB는 새 연결에서 필요한 보조 파일을 만들게 한다. SHM은 복원할 데이터 스냅샷으로 취급하지 않는다.
8. 새 코드와 설치 DB를 함께 적용한 뒤 외부 쓰기와 worker 소비는 계속 막는다. 필요한 API/plugin만 시작해 상태·별칭·원본 영수증/해시·NVIDIA 출처·DB 무결성을 읽기 전용으로 확인한다. 모든 검사가 통과한 뒤 나머지 worker와 외부 쓰기를 연다. 실제 Wiki 편집/게시 승인은 이 배포 승인에 포함하지 않는다.
9. 쓰기를 열기 전에 실패하면 모든 새 연결을 닫고 실패한 DB 세트를 보존한다. 중단 시점 백업에서 SQLite Backup API로 복구용 이미지를 만들고 구 코드와 함께 복원한다. 새 DB의 WAL/SHM을 복구 이미지에 붙이지 않는다. 무결성, 기존 행·receipt/revision·원본 ID 조회를 검사한 뒤 재개한다. 구 코드만 되돌리고 Canonical DB를 남겨 두면 7건의 `ambiguous`가 재현된다.
10. 쓰기를 다시 연 뒤 실패하면 오래된 백업으로 즉시 덮어쓰지 않는다. 먼저 쓰기를 중단하고 사건 시점 DB를 SQLite Backup API로 보존한다. 백업 이후 새 게시 영수증·Record·이미지/큐 작업을 대조해 복구 계획을 별도로 결정한다. 추가 쓰기를 확인하지 않은 복구는 신규 데이터를 잃을 수 있으므로 중단한다.

초기 사본 검증 단계에서는 오프라인 복구까지만 확인했다. 이후 별도 승인된 운영 단계에서 실제 서비스 중단·새 백업·DB 교체·재시작·운영 조회를 검증했다. DB 교체 전 검증 환경 오류에서는 기존 서비스를 복구했고, 공개 재개 후 worker 검사 지연에서는 새 DB를 유지한 채 pong/큐 소비를 재확인했다. 향후에도 공개 재개 후에는 신규 쓰기를 잃는 자동 원복을 하지 않는다.

유지보수 프록시는 Nginx 재로드 명령 종료만으로 판단하지 않고 실제 503 응답이 안정될 때까지 확인한다. 검증 컨테이너에는 새 backend의 `PYTHONPATH`를 명시한다. source worker는 시작 직후 한 번의 ping 무응답만으로 실패를 확정하지 않고, ready 이후 제한 시간 안에 ping과 `sources` 큐를 재검사한다. 실제 공개 AI readiness 경로는 `/ai-extension/readyz`이며 `/api/health` 경로를 가정하지 않는다.
