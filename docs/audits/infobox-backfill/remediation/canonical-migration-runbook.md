# Canonical Product ID 마이그레이션 Runbook

실행 환경: SFFWiki 운영 백엔드 / GitHub `rokpolar/wiki-ai-extension`.
상태: **설계/사전 검증 완료, DB 마이그레이션 및 위키 수정 미실행**.
이 문서는 [정규 ID 계획](canonical-product-id-plan.json)을 기준으로 한다. 기존 302개 감사 큐와 7개 ID 계보를 삭제하지 않는다.

## 결정된 기준

- 정규 ID는 `category:identity_key(official manufacturer):identity_key(official model)`을 사용한다. 임의의 판매명, 색상, 지역 번역명은 식별자의 일부로 넣지 않는다. 제품 번호와 모델을 구별하는 숫자는 유지한다.
- 7건 중 **5건**은 이미 게시 ID가 규칙에 맞으므로 그대로 사용한다(ASUS Z890-I, Fractal Terra, LIAN LI A3-mATX/A4-H2O, Phanteks T30-120).
- **2건**은 공식 영문 모델 기준 신규 ID를 사용한다: `motherboard:msi:mpgb850iedgetiwifi`, `gpu:nvidia:rtxa4000`. 두 ID 모두 사전 조회 시 `not_started`였다. 같은 제품을 뜻하는 과거 한국어/유통명 ID는 별칭으로 보존한다.
- 공개 위키 문서는 제품당 1개만 유지한다. 제목을 나중에 고치더라도 기존 주소에는 리다이렉트를 둔다. 색상/패키징/라이저 옵션은 `skus`, 하드웨어 리비전 변경은 `revisions`로 구분한다.

## 기술적 선행 조건

현재 `backend/app/plugin/workflow.py:status()`는 `product_records`와 `document_publications`의 **원본** Product ID를 제목별로 합친다. 기존 Record를 새로운 ID로 단순 복제하면 상태가 계속 `ambiguous`가 된다.

따라서 단순히 `save_product_record`를 7회 호출하지 않는다. 다음 처리가 배포되어야 한다.

1. `owner`/Wiki 단위 별칭 저장소 `product_identity_aliases`: `legacy_id -> canonical_id`, 근거, 대상 Wiki 제목/리비전, 기록 시각을 보존. 같은 legacy ID가 두 canonical ID를 가리키면 거부한다.
2. 읽기 경로: `product_ids_for_title` 및 `workflow.status`에서 별칭을 정규 ID로 해석한 뒤 후보 수를 계산. 과거 게시 이력은 원본 Product ID와 `submission_id`를 변경하지 않으면서 정규 ID 조회에 함께 표시한다.
3. 쓰기 경로: 기존 Product Record를 정규 ID로 이동하되 기존 `record_json`, `record_hash`, 출처 및 값 상태를 별도 스냅샷으로 남긴다. Wiki의 더 최신 구성별 사양과 SKU를 검증 후 병합. last-write-wins 금지.
4. `BEGIN IMMEDIATE` 단일 트랜잭션 안에서 대상 ID의 충돌·기존 활성 Draft·`publishing/uncertain` 시도·현재 Wiki revision·저장 Record hash를 재검증한 후 별칭/Record 이동을 함께 기록. 실패 시 롤백.
5. 기존 제품 이미지 작업/작업 큐/완료 이력의 참조가 새 ID로 재조회되는지 점검. 공개 게시 영수증 테이블을 일괄 UPDATE하지 않는다.
6. 새 Record가 없는 이전 ID로 직접 조회해도 정규 ID를 반환하도록 하되, 과거 ID와 기록은 사용자에게 추적 가능하게 제공한다.

## 적용 전 필수 검증

- `canonical-product-id-plan.json`의 7개 `canonical_product_id`가 서로 고유하고 실제 위키 현재 revision이 manifest와 일치하는지 확인한다.
- 기존 저장 Record의 `record_hash`, 게시 영수증 `submission_id`/revision이 계획과 다르면 적용 중단.
- MSI와 NVIDIA의 새 ID에 예상 밖의 활성 Record/Draft/게시 이력이 생겼으면 적용 중단.
- SKU/옵션 손실 검사를 한다: Fractal Terra 3색 SKU와 5개 현재 구성, A4-H2O X5/A5 두 SKU, Phanteks T30-120 단품/3팩 및 3개 모드.
- 사양 충돌 검사를 한다: NVIDIA RTX A4000의 위키 `board_power=160 W`는 공식 제품 페이지 및 NVIDIA 공식 데이터시트 **모두 140 W**인 것과 다르므로 별도 revision-guarded Wiki 수정 필요. 160 W를 새 Record에 복사하지 않는다.
- 기존 게시 ID 재사용을 선택한 5건도 **Record 이전 전에는** 제목 기준 조회가 `ambiguous`일 수 있다. 계획만으로 서버 상태가 해결됐다고 보고하지 않는다.

## 적용 순서 및 되돌리기

1. 운영 DB 백업 및 연결 계정/위키 범위 재확인.
2. 읽기 전용 Dry-run으로 7개 변경 전·후 ID, Wiki revision, 출처별 값 차이, SKU/옵션 유지 여부 출력.
3. 검증된 마이그레이터로 별칭과 Record를 원자적으로 이전. 각 건의 원본 Record/이미지 작업/게시 이력 스냅샷을 기록.
4. `get_product_draft_status(wiki_title=...)`와 옛/새 Product ID 조회를 재실행하여 각 제목의 정규 ID는 **1개**이고 이전 게시 이력/Record 사실은 보존됐는지 확인한다.
5. MSI/NVIDIA의 공개 표제/사양 및 나머지 구성별 보완은 별도 위키 편집 승인 절차와 현재 revision guard를 거쳐 적용한다. 이 과정에서도 기존 문서 대신 새 문서를 만드는 것은 금지.
6. 검증 실패 시 운영 DB를 백업/마이그레이션 전 상태로 되돌리고 결과를 이력에 추가. 과거 게시 영수증은 원래 revision 그대로 둔다.

## 회귀 테스트

- 7개 정상 mapping 조회 및 5개 기존 ID 유지/2개 신규 ID 전환.
- 각 과거 ID로 조회 시 동일 canonical ID에 도달하고 게시 영수증 원본 ID/revision은 보존.
- 동일 마이그레이션 재실행 시 무변경(idempotent).
- 중간에 새 Record/세 번째 ID/새 Draft/실패한 hash/달라진 Wiki revision/미완료 게시 시도가 있으면 트랜잭션 중단.
- SKU, revisions, configurations, sources, source_conflicts가 손실되지 않음.
- 서로 다른 공식 모델/하드웨어 리비전으로의 잘못된 alias 생성 거부.
- 위키 쓰기와 이미지 업로드가 마이그레이션 과정에서 발생하지 않음.

이 문서는 **적용 준비 문서**다. 현재 서버에는 아직 별칭 기능/마이그레이션이 배포되지 않았으며 SFFWiki의 Product Record와 위키 문서는 변경하지 않았다.
