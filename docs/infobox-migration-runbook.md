# Infobox 형식 마이그레이션

이 도구는 문서를 수정하지 않는다. 기본 동작은 Dry Run이다.

## Dry Run

페이지 JSON을 표준 입력으로 준다. 각 항목은 `title`, `revision_id`, `wikitext`를 가진다.

```sh
cd backend
python -m app.cli.infobox_format pages.json
```

결과는 필드마다 다음 중 하나다.

- `already_standard`: 이미 표준 표시
- `format_only`: 의미는 같고 띄어쓰기·단위 표기만 바뀜
- `unresolved`: 자동으로 읽지 못함. 원문을 유지한다
- `preserved_reference`: 각주나 파일 링크가 있어 그대로 둠
- `composite_or_identity`: 한 칸에 여러 구조화 필드가 있어 자동 치환하지 않음

`writes`는 항상 `none`이다. `--apply`는 운영 위키에 쓰지 않고 중단된다.

## 검토

- `format_only`의 before/after가 같은 수치·단위·조건인지 확인한다.
- `unresolved`는 사람이 조건을 나눈 뒤에만 다시 돌린다.
- 본문, 사진 파일명, 각주, 분류, SKU JSON은 자동 치환 대상이 아니다.
- 정규화 JSON의 `display_hash`는 표시값이 바뀐 문서에서만 다시 만들어야 한다.

## 승인 후 적용

`migration_plan()`은 저장해 둔 revision과 현재 revision이 같을 때만 `ready`로 표시한다. 다르면 `revision_conflict`이며 수정 초안을 만들지 않는다.

`apply_approved()`는 승인된 제목만 쓰고, 쓰는 순간 revision이 바뀌어 있으면 중단한다. 형식만 바뀐 칸을 반영한 뒤 같은 문서를 다시 계획하면 `no_format_change`가 되어 두 번째 수정은 만들지 않는다.

명령행의 `--apply`는 운영 위키에 로그인하지 않는다. 실제 저장은 승인된 제목, 현재 revision, 기존 게시 경로의 writer를 `apply_approved()`에 넘길 때 이루어진다.

한 번에 적용할 문서 수를 정하고, 실패하면 그 revision 이후를 중단한다. 이미 쓴 표준 표시는 다시 실행해도 `already_standard`라 추가 revision을 만들지 않는다.

## 검색과 필터

기존 `정규화 사양` v1과 `display_hash`는 유지한다. Laptop, MiniPC, Monitor, TabletPC는 스키마와 편집 양식에만 추가하고 Cargo `SFFProductIndex`에는 호환성 검토 전에 넣지 않는다.

기존 부품 템플릿의 Cargo 연결과 `#default_form`은 그대로다.
