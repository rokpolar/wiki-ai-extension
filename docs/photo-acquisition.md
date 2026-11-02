# 대표 이미지 확보와 백필

서버 버전 `0.14.0`, 편집 정책 `2026-11-01.1`, Web 문서 계약 `2026-11-01.1`.

## 원인

Web 게시는 문서를 저장한 뒤 사진 보완 목록을 남기지 않았다. 탐색을 어디까지 실행했는지도 기록되지 않았고, 제품명이나 공식 페이지라는 이유만으로 이미지를 고를 수 있었다. 업로드 결과와 인포박스 반영이 분리되어 있어, 응답이 사라진 뒤 같은 파일을 다시 올리거나 사진 수정이 본문 전체를 바꿀 수 있었다.

## 기록

이미지 처리 이벤트는 `image_events`에 바꾸지 않고 추가한다. `photo_backfill`은 연구 결과의 현재 목록이고, `image_jobs`는 계정·Wiki·대상 문서별 현재 작업이다. 계정이나 대상 문서를 확정할 수 없는 기존 행은 `photo_identity_review`에 보존하고 원본 행은 지우지 않는다.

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
검증할 수 없는 사진은 보존하고, 최신 파일이 실제로 없다고 확인된 경우에만 교체한다.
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
2. 백업 사본에서 서버를 한 번 기동하거나 마이그레이션을 열어 `image_events`, `image_jobs`, `photo_identity_review`가 생기고 기존 `photo_backfill` 행이 유지되는지 확인한다.
3. 계정·Wiki·대상 문서를 확정할 수 없는 행은 `photo_identity_review`에 남는지 확인한다.
4. 서버 버전 `0.14.0`, 편집 정책 `2026-11-01.1`, Web 계약 `2026-11-01.1`과 도구 계약 hash를 확인한다.
5. 연결된 계정의 실제 편집·업로드 권한을 확인한 뒤에만 `--apply`를 실행한다.
