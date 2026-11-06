# 대표 이미지 확보와 백필

서버 버전 `0.14.0`, 편집 정책 `2026-11-01.1`, Web 문서 계약 `2026-11-01.1`.

## 원인

Web 게시는 문서를 저장한 뒤 사진 보완 목록을 남기지 않았다. 탐색을 어디까지 실행했는지도 기록되지 않았고, 제품명이나 공식 페이지라는 이유만으로 이미지를 고를 수 있었다. 업로드 결과와 인포박스 반영이 분리되어 있어, 응답이 사라진 뒤 같은 파일을 다시 올리거나 사진 수정이 본문 전체를 바꿀 수 있었다.

## 기록

이미지 처리 이벤트는 `image_events`에 바꾸지 않고 추가한다. `photo_backfill`은 연구 결과의 현재 목록이고, `image_jobs`는 계정·Wiki·대상 문서별 현재 작업이다. 기존 행은 `image_jobs`로 옮기지 않고 원본 그대로 보존하며, 확정할 수 없는 행은 목록에 `migration_review`로 표시한다.

제품 일치와 사용 권리는 `verified`, `needs_review`, `rejected`다. 파일 존재, 업로드, 문서 반영과는 따로 둔다. 실패는 `search_not_performed`, `no_candidate_found`, `rights_unverified`, `model_mismatch`, `upload_failed`, `source_unavailable`로 구분한다. 일부 단계만 실행했거나 조회 시간이 끝난 것은 탐색 완료가 아니다. 호출자가 보낸 완료·검증 값은 서버 판정이 아니다.

`dataset_outcomes`는 그대로 두고, 결과 ID로 같은 이벤트를 한 번만 연결한다. `repair_photo_backfill`은 결과를 메모리에서 다시 계산해 검증한 뒤 트랜잭션으로 반영한다. 진행 중 잠금과 재시도 체크포인트는 유지한다.

Wiki에 쓰기 전에는 복구 가능한 의도를 저장한다. 그 저장이 실패하면 쓰기를 시작하지 않는다. 쓰기 뒤의 추적 실패는 게시 성공을 실패로 바꾸지 않는다.

## 작성 경로

`get_photo_backfill(include_image_jobs=true)`는 현재 계정·Wiki의 이미지 작업과 구형 백필을
합친 뒤 페이지를 나눈다. 완료된 이미지 작업에 대응하는 오래된 pending 백필도 제외한다.
동일 제품의 다른 문서는 page ID·제목을 확인해 구분한다. 저장된 후보 스냅샷은 조회 시에도
현재 후보의 소유자·계정·Wiki·제품 ID를 대조하며, 미연결·다른 Wiki의 후보 URL은 노출하지 않는다.

기본 조회와 통합 조회는 기존 DB를 `mode=ro`, `query_only`로 열며 초기화·마이그레이션을
호출하지 않는다. DB나 해당 테이블이 없으면 빈 목록을 반환한다. 구형 자료 이전은 쓰기
경로에서 명시적으로 수행한다. 검증된 후보의 재연결은 같은 ID·해시의 오래된 항목을
갱신하고 중복을 합친다. 같은 검토를 반복하면 작업 내용·갱신 시각은 변하지 않는다.

`prepare_document`가 이미지 작업을 만들거나 재사용한다. 기존 위키 파일 확인은 기본 3회, 5초이며 `PHOTO_PREPARE_MAX_LOOKUPS`와 `PHOTO_PREPARE_TIMEOUT_SEC`로 조정한다. 공식 URL이 없으면 외부 탐색은 미수행으로 남는다.

`acquire_representative_image`는 호출자가 실제로 연 URL을 다시 읽는다. 순서는 기존 위키 파일, 공식 제품 페이지, 공식 미디어, Commons와 외부 후보다. `upload=true`일 때만 기존 권한 검사와 업로더를 사용하고, 제품 일치·권리·바이트가 모두 확인된 후보만 올린다. 응답이 사라지면 같은 파일명으로 기존 결과를 먼저 복구한다.

`validate_document`는 저장하거나 업로드하지 않는다. 서버가 검증한 파일이 있으면 빈 사진 칸에 반영한 최종 본문으로 해시를 계산한다. `submit_document`는 그 본문, 해시, 선택 근거가 그대로인지 다시 확인하고 게시 결과와 보완 작업을 연결한다.

Record·Collection은 기존 `dataset.finish` 경로로 같은 이벤트를 남긴다. Draft 게시와 직접 생성은 탐색을 수행하지 않은 상태를 기록한다. 직접 사진 수정은 최신 본문과 사진 외 필드가 같을 때만 빈 사진 칸을 채운다.

백필 적용은 한 번에 기본 5건이고 쓰기는 한 건씩이다. 일시 오류는 `PHOTO_BACKFILL_RETRY_SEC` 뒤에 다시 시도한다. 권리·제품 일치 검토는 새 근거가 생기기 전에는 반복하지 않는다.

백필의 `photo_apply_leases`는 계정·Wiki·대상 문서별 실행 소유권을 원자적으로 획득한다.
Manifest가 달라도 같은 문서는 동시에 처리하지 않는다. 잠금은 300초이며 실행 중 갱신한다.
`--resume`도 유효한 잠금을 우회하지 않는다. 프로세스가 종료되면 만료 후에만 회수하고,
이전 소유자의 토큰으로는 후속 쓰기나 체크포인트 갱신을 할 수 없다.

업로드 전에 후보 SHA256과 `upload_intent`를 저장하고, 응답 직후 실제 파일명을 저장한다.
응답 전에 중단된 작업은 같은 manifest로 재개한다. 기존 원본의 SHA256을 확인한 뒤
MediaWiki의 파일 해시 검색으로 실제 업로드 파일을 찾고, 파일 바이트의 SHA256과
출처 설명을 확인·복구한다. 결과를 확정할 수 없으면 `upload_outcome_unknown`으로
재확인을 예약하며, 새 업로드를 반복하지 않는다. 원본 변경은 `upload_candidate_changed`로 보류한다.

문서 쓰기 전과 완료 판정 직후에는 Wiki 파일의 SHA256을 후보와 비교한다.
Revision 충돌 뒤에는 최신 사진을 다시 조회한다. 다른 편집자의 유효한 사진이나
검증할 수 없는 사진은 보존한다. 자동 백필은 비어 있는 사진 필드만 채우며, 깨진 파일명도
별도 검토 없이 교체하지 않는다.
Product ID를 생략한 준비 요청은 기존 정규화 규칙으로 ID를 생성한다. 같은 대상의
기존 빈 ID도 채우되, 이미 연결된 다른 제품의 ID는 변경하지 않는다.

## 실행

읽기 전용 계획은 데이터베이스를 초기화하거나 위키를 수정하지 않는다.

```sh
cd backend
MW_SITE_URL=https://sffwiki.org/ MW_PUBLIC_URL=https://sffwiki.org/ \
  python -m app.cli.photo_backfill \
  --revision-range 731:802 \
  --dry-run \
  --output ../var/photo-backfill-731-802.json \
  --manifest ../var/photo-backfill-731-802.manifest.json
```

`--manifest … --apply`는 저장된 연결의 편집·업로드 권한을 확인한 뒤에만 실행한다. Manifest의 판정 문구는 근거로 쓰지 않고, 최신 revision·바이트·권리·제품 일치를 다시 검사한다. 달라진 항목은 기존 계획을 적용하지 않는다. `--resume`은 완료 체크포인트 이후만 진행한다. 토큰과 쿠키는 인자나 결과에 넣지 않는다.

연결이나 권한이 없으면 적용하지 않고 `connection_or_permission_missing`과 필요한 조건을 반환한다.

큐 재구축은 위키에 쓰지 않는다.

```sh
cd backend
python -m app.cli.repair_photo_backfill --owner ACCOUNT
python -m app.cli.repair_photo_backfill --owner ACCOUNT --apply
```

## 배포

1. 운영 데이터베이스를 백업한다.
2. 백업 사본에서 서버를 한 번 기동하거나 마이그레이션을 열어 `image_events`, `image_jobs`가 생기고 기존 `photo_backfill` 행이 유지되는지 확인한다.
3. 계정·Wiki·대상 문서를 확정할 수 없는 행은 `get_photo_backfill` 목록에 `migration_review=true`로 표시되는지 확인한다. 기존 행은 `image_jobs`로 옮기지 않는다.
4. 서버 버전 `0.14.0`, 편집 정책 `2026-11-01.1`, Web 계약 `2026-11-01.1`과 도구 계약 hash를 확인한다.
5. 연결된 계정의 실제 편집·업로드 권한을 확인한 뒤에만 `--apply`를 실행한다.

## 다중 후보 추출과 파일 품질 검사

제품 페이지에서 `src`, `srcset`, Lazy Loading, `picture/source`, Open Graph,
JSON-LD Product.image, 원본 다운로드 링크를 각각 후보로 수집한다. 첫 이미지나
페이지 전체 제품 설명을 후보의 제품 일치 근거로 사용하지 않는다. 동일 URL은
출처 위치를 합치고, 파일·제품·권리는 각각 검사한다.

파일은 기존 SSRF 방어 HTTP 계층으로 받은 뒤 Pillow로 구조 확인과 실제 디코딩을
수행한다. 후보 등록과 업로드 직전 모두 같은 검사를 사용한다. 검사만 수행하며
업로드할 원본을 리사이즈하거나 재인코딩하지 않는다.

- `PHOTO_MIN_LONG_EDGE=600`, `PHOTO_MIN_SHORT_EDGE=300`: 대표 사진의 기본 최소 해상도.
- `PHOTO_MAX_ASPECT_RATIO=5`: 검토가 필요한 가로·세로 비율의 경계.
- `PHOTO_MAX_CANDIDATES=20`: 한 수집 호출에서 다운로드할 후보 상한. 초과하면 탐색은 `partial`이다.

저해상도 실물 사진은 `low_resolution`으로 보존하고 업로드를 보류한다. 추적 픽셀,
완전 투명 이미지, 손상된 파일은 실패로 기록한다. 일반 첨부 파일의 구조 검사에는
대표 사진 최소 해상도를 적용하지 않는다. 저해상도 관리자 예외 승인은 후속 권한
증거 PR에서 제공하며, 이 단계에서는 예외 없이 보류한다.

기존 `status`와 `error_code`는 호환성을 유지한다. 상세 결과는 `file_validation`의
`result`로 구분한다: `valid_image`, `low_resolution`, `placeholder_image`,
`invalid_format`, `invalid_dimensions`, `http_not_found`, `download_failed`,
`file_corrupted`, `image_changed`. HTTP 코드·선언 MIME·실제 MIME·최종 URL·리다이렉트·
해상도·크기·해시·검증 시각을 함께 기록한다. SQLite에는 추가형
`image_candidates.file_validation_json` 컬럼을 사용하며 기존 행의 판정을 추정하지 않는다.

회귀 Fixture의 32개 제품 URL은 2026-11-02 큐 조회 결과다. HTTP 404 및 크기 기대값은
보고된 장애 관찰에 기반한다. 테스트는 합성 HTML과 실제 디코딩 가능한 작은 파일로
응답을 재현한다. 제조사 이미지 재배포나 현재 원격 URL 상태의 검증을 뜻하지 않는다.

적용 전에 기존 SQLite backup API로 사본을 만들고, 사본에서 스키마 추가·전체 테스트를
확인한다. 조회는 마이그레이션을 실행하지 않는다. 롤백 시 새 컬럼과 검사 이력을
삭제하지 않으며, 이전 릴리스로 돌아간 동안 이미지 쓰기는 중지한다.

## 제품 식별과 검토 순서

정식 SKU/MPN, 제조사, 색상, 시리즈, 세대, Revision의 모순은 규칙 기반으로
검사한다. ATX 2.4와 3.1, 출시 연도는 별도 식별 정보이며, 필요한 세대 근거가
없으면 `needs_review`로 보류한다. 같은 URL에 여러 JSON-LD Product가 연결되면
공통 시리즈 사진으로 검토하며 URL 중복만으로 거부하지 않는다.

후보의 `product_match`에 reason_code·비교 필드·실제 캡션을 보존한다.
`quality_score`는 검토 순서에만 쓰며 파일·제품·권리 필수 검사를 대체하지 않는다.
AI 확장은 `ImageEvidenceProvider` 인터페이스로 연결하고, `advisory_evidence`는
판정 값을 제거한다. AI 관찰만으로 제품 검증이나 라이선스 승인을 할 수 없다.

## 이미지별 권리 증거와 관리자 승인

`review_image_use`는 현재 OAuth 세션의 실제 관리자 권한을 확인한다. 호출자가
보낸 관리자 플래그는 받지 않는다. 승인은 계정·Wiki·후보 ID·제품 ID·출처·원본 URL·
SHA256에 묶인다. 일반 사용자의 소유 선언은 승인 근거를 대신하지 않는다.
`image_authority_events`와 `image_rights_documents`는 추가만 허용하며 SQL 트리거가
수정·삭제를 막는다. 권리 조건 또는 원본이 바뀌거나 허가가 만료·철회되면 업로드를
다시 보류한다. 재시도는 승인을 새로 만들지 않는다.

서면 허가는 별도로 접근을 통제하는 문서 저장소의 `document_id`를 참조한다.
비공개 이메일 원문은 MCP에 제출하지 않는다. 관리자가 원문을 확인한 뒤 권리자·
허가 주체·날짜·대상 SHA256·SFFWiki 이용 목적·재배포/수정 범위·표시 조건·
만료일/철회 조건을 구조화해 기록한다. 원문 저장소의 접근 제어는 운영 관리자가
제공해야 한다. API 감사 결과에는 비공개 문서 참조나 원문을 반환하지 않는다.

Commons는 [imageinfo API](https://www.mediawiki.org/wiki/API:Imageinfo)의 원본 URL,
SHA1, 저작자, 개별 라이선스, 표시 조건, 소스 및 검토 상태를 우선 사용한다.
외부 소스의 검토 미완료·삭제·원본 변경은 보류한다. CC BY/SA와 CC0는 구분하며
NC/ND는 자동 승인하지 않는다. 기존 이미지별 HTML 메타데이터 검사는 API 형식을
읽을 수 없을 때만 호환 경로로 사용한다. 운영 Wiki 업로드는 별도 실행 승인이 필요하다.

## 작업 상태·시도 이력·재시도

탐색 진행은 기존 `not_started/partial/complete`를 유지한다. `processing_status`는
파일·모델·권리·관리자 승인·업로드·반영 상태에서 별도로 계산한다. partial인 구형 행의
`search_not_performed`는 현재 실패로 표시하지 않으며 원래 값은 `last_failure_reason`과
원본 DB에 보존한다. 실행 전 실패 사유도 immutable 이벤트에 남긴다.

수집 실행은 계정·Wiki 작업별 300초 lease와 토큰 해시로 중복을 막는다. 만료된 실행은
`interrupted`로 보존하고 이전 토큰의 쓰기를 차단한다. `image_job_runs`에는 실행 횟수·
시작/완료 시각·실패 코드·요청 수·처리 시간을 남긴다. 승인 기록은 변경하지 않는다.
`PHOTO_ACQUIRE_MAX_REQUESTS=40`, `PHOTO_ACQUIRE_TIMEOUT_SEC=60`,
`PHOTO_MAX_ATTEMPTS=5`, `PHOTO_MAX_RETRY_SEC=86400`으로 예산과 재시도를 제한한다.
개별 HTTP 요청은 기존 타임아웃을 유지하므로 실행 시간은 진행 중 요청 하나만큼 더 걸릴 수 있다.

일시 네트워크 장애는 지수 백오프를 적용한다. 404/잘못된 파일은 대체 후보, 모델 불일치는
정확한 모델 재탐색, 권리는 새 근거를 기다린다. 업로드 결과가 불명확하면 기존 manifest
`--resume` 복구 경로를 사용하고 새 파일 업로드를 반복하지 않는다.

구형 후보는 아래 명령으로 먼저 Dry Run한다. `--apply`는 기존 DB의 SQLite backup과
integrity_check가 성공해야 실행한다. 같은 백업 파일은 덮어쓰지 않는다. 미연결 후보를
임의 귀속하거나 권리를 올리지 않으며 재실행 결과가 같도록 기존 연결 로직을 재사용한다.

```sh
python -m app.cli.image_candidates_migrate --owner ACCOUNT --account-id ACCOUNT_ID --wiki-id WIKI_ID
python -m app.cli.image_candidates_migrate --owner ACCOUNT --account-id ACCOUNT_ID --wiki-id WIKI_ID \
  --apply --backup /secure/backups/images-before-migration.sqlite3
```

## 제조사 Adapter와 운영 조회

공통 추출기가 모든 제조사의 기본 경로다. Cooler Master, SilverStone, FSP,
Seasonic은 공식 호스트와 갤러리 위치를 구분하는 Adapter를 제공한다. 나머지 CORSAIR,
LIAN LI, EVGA, Thermaltake, Phanteks, NZXT, ASRock, Antec은 공통 추출기를 사용한다.
Adapter는 후보의 검토 순서만 바꾸며 제품 일치나 이용 권리를 승인하지 않는다.
공개 HTML·JSON-LD를 사용하고 브라우저를 자동 실행하지 않는다. 동적 페이지 전용
브라우저 수집은 아직 제공하지 않으며 별도 예산·권한을 갖는 후속 구현이 필요하다.

MCP `list_image_jobs`, `get_image_job`, `image_pipeline_metrics`, `retry_image_job`을
사용할 수 있다. 목록의 필터는 제조사·제품명·처리 상태·품질·모델·권리·마지막 실패·
검증 시각·재시도 가능 여부다. 재시도 도구는 기한이 지난 일시 장애 수집만 실행하며
Wiki 업로드를 하지 않는다. 문서 반영이나 업로드 복구에는 기존 manifest 경로를 쓴다.

로컬 운영자는 아래 읽기 전용 CLI로 동일한 계정·Wiki 범위를 명시한다.

```sh
python -m app.cli.image_jobs list --owner ACCOUNT --account-id ACCOUNT_ID --wiki-id WIKI_ID --limit 20 --offset 0
python -m app.cli.image_jobs metrics --owner ACCOUNT --account-id ACCOUNT_ID --wiki-id WIKI_ID
python -m app.cli.image_jobs detail --owner ACCOUNT --account-id ACCOUNT_ID --wiki-id WIKI_ID --job-id IMAGE_JOB_ID
```

탐색·유효 파일·모델·권리·업로드·반영은 각각 분모와 분자를 반환한다. 제조사별 실패,
중복 SHA256, 재시도와 기록된 실행 시간·수집 요청 수도 제공한다. 기존 실행의 API 수와
MediaWiki 내부 호출 수는 수집 계측에 포함되지 않으며 추정하지 않는다. 실행 기록이
없으면 평균을 null로 반환한다. 상세 조회에도 비공개 권리 문서 ID나 원문은 반환하지 않는다.

## 업로드 의도와 E2E 복구 보완

직접 후보 업로드는 `image_upload_receipts`에 계정·Wiki·후보·SHA256·문서별 의도를
먼저 커밋한다. 같은 실행의 동시 요청을 막고, 응답이 유실되면 해시 검색과 설명 복구를
먼저 수행한다. 기존 파일을 확정하지 못하면 `upload_outcome_unknown`으로 보류하며
업로드를 반복하지 않는다. 파일 설명·해상도 확인에 더해 실제 Wiki 파일의 SHA256도
후보 바이트와 비교한다. 대화형 acquire 경로 역시 upload_intent를 먼저 저장한다.

백필 manifest와 대화형 업로드의 복구에도 현재 관리자 승인·권리 조건·원본 해시를
확인한다. 문서에 반영하기 직전 승인을 다시 확인한다. 서로 다른 제품에 동일 SHA256이
발견되면 새 후보는 공통 사진 검토로 보류한다. 기존 승인 이력은 수정하지 않는다.
같은 등록을 반복하면 동일 범위·해시·권리 근거의 후보 ID를 재사용한다. 라이선스 조건이
바뀌면 이전 승인을 재사용할 수 없다. 404 URL은 `PHOTO_NOT_FOUND_RECHECK_SEC=86400`
동안 같은 작업에서 재다운로드하지 않는다.

자동 백필은 비어 있는 사진 필드만 바꾼다. 기존 필드에 파일명이 있으면 실제 파일이
없어도 유지한다. 깨진 참조 교체는 자동 백필에서 분리해 관리자가 검토한다. 충돌 뒤
다른 사용자가 먼저 채운 사진도 그대로 둔다. 실제 파일·렌더링·저장 결과 확인 뒤
현재 계정·Wiki·문서 작업에 완료 리비전과 immutable 이벤트를 기록한다.

`test_image_upload_e2e.py`는 외부 HTTP·MediaWiki 경계만 Mock하고, 후보 등록·실제
디코딩·제품 매칭·라이선스 판정·MCP 관리자 승인·업로드 의도·파일 설명·SHA256·
인포박스 변경·완료 기록을 연결해 검사한다. 다운로드 중단, 원본/위키 해시 변경,
응답 유실, 중복 실행, 설명 실패, 문서 저장 실패, 충돌과 기존 사진 보존을 포함한다.
이는 운영 Wiki 업로드 증거가 아니다.

## 사용 직전 재검증과 상태 확정

관리자 승인이나 서면 허가는 제품 일치를 대신하지 않는다. `validate_use()`는 업로드,
업로드 복구, 파일 설명 복구, 인포박스 반영 직전에 서버의 작업 identity로 최신 출처를
다시 읽고, 후보의 정확한 이미지 URL에 연결된 근거만 판정한다. 결과는 후보의
`product_recheck_json`에 남긴다. 판정이 같으면 다시 기록하지 않는다.

| 최신 판정 | 오류 코드 | 처리 |
|---|---|---|
| `rejected` | `model_mismatch` | 쓰기 차단 |
| `needs_review` | `product_match_unverified` | 쓰기 차단, 이미지가 출처에서 사라진 경우 포함 |
| 출처 일시 장애 | `product_recheck_unavailable` | 쓰기 차단, 모델 불일치로 확정하지 않고 복구 정보 유지 |

- 재사용 허가는 대상 이미지의 범위에서만 인정한다. 다른 이미지가 함께 있는 블록은
  이웃 카드로 보고 멈춘다. 예외는 `figure`의 `figcaption`이 "All photos"처럼 전체
  범위를 명시한 경우뿐이다.
- 캡션에 다른 모델·공통 시리즈·여러 출력·여러 세대가 있으면 `needs_review`다.
  설치 사진처럼 다른 부품이 함께 표시된 사진도 여기에 해당한다.
- 파일 해시와 파일 설명은 따로 확인한다. 설명이 없으면 현재 승인 아래에서 기존 설명 뒤에
  기록을 추가한다. 같은 SHA256의 기록에 다른 권리 정보가 있으면 자동으로 고치지 않고
  `provenance_review_required`로 보류한다. `확인일`은 비교하지 않는다.
- 탐색 후보와 진행 상태는 같은 짧은 트랜잭션으로 커밋한다. 네트워크 호출 중에는 SQLite
  쓰기 잠금을 잡지 않는다. 중단되면 해당 단계는 `partial`이고, 조회 기록의
  `finished=false`와 `validated_count`가 실제 처리 범위를 나타낸다.
- 업로드 receipt와 후보 상태는 같은 트랜잭션에서 receipt 토큰과 유효한 lease를 조건으로
  확정한다. 소유권을 잃은 요청은 `image_upload_lease_lost`로 끝나고 아무것도 기록하지 않는다.

이 절은 로컬 테스트와 Mock MediaWiki로 검증했다. 운영 Wiki와 운영 DB에는 적용하지 않았다.

## 작업 식별과 재처리

이미지 작업은 계정·위키·소유자·대상 문서로 구분합니다. 같은 `product_id`라도 문서가 다르면 합치지 않습니다. V1·V2 사진이 섞이고 진행 중인 준비 기록이 끊기기 때문입니다.

`prepare_document`는 새 제목에 제조사와 모델이 있으면 기존 제품 문서를 먼저 찾습니다. 다른 제목으로 이미 있거나 후보가 여럿이면 `prepared=false`, `error_code=existing_page_title_differs`를 돌려주고 이미지 작업을 만들지 않습니다. 조회가 실패하거나 불완전하면 `warnings`에 `duplicate_check_incomplete`를 남기고 진행합니다.

기존의 버려진 제목 기준 작업은 `python -m app.cli.image_job_repair`로 확인합니다. 기본은 미리보기입니다. `--apply`는 `merged_into`만 설정하고 삭제하지 않습니다. 양쪽 모두 후보가 있으면 보류합니다.

`search.pending_stages`는 끝나지 않은 단계를, `search.stage_failures`는 단계별 실패 URL과 사유를 보여 줍니다. 일시적 실패(`source_unavailable`, 429, 5xx)와 예산 초과(`budget_limited`)는 미완료이고, 404·410은 확정된 결과로 봅니다. `retry_image_job`은 기록된 URL을 다시 시도합니다. 같은 URL을 다시 받으면 파일 변경을 확인하기 위해 재검사합니다.

`pending`은 처리 worker의 대기 상태가 아닙니다. 작업은 모델의 도구 호출이나 운영자 CLI로만 진행됩니다.

`get_image_job`의 `assessment`는 파일 존재, 모델 일치, 품질, 라이선스, 업로드 허가, 저작자 표시를 나눠 보여 줍니다. 한 항목의 통과가 다른 항목을 보장하지 않습니다.
