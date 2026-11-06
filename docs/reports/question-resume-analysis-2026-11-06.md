# 사용자 질문 누락과 제품 식별 충돌 분석 (2026-11-06)

기준 커밋 `4af2270`의 코드와 공개 문서 `Fractal Terra`(revision 291)로 확인했다.

## 재현

`document_candidates.validate`에 현재 문서 본문을 그대로 넣고 제품을 `category=case`, `manufacturer=Fractal Design`, `model=Terra`로 지정한다.

```text
outcome=needs_user_input
questions=[target_identity_conflict: narrow_scope, change_target]
product_id=case:fractaldesign:terra
```

문서의 인포박스는 `이름=Fractal Design Terra`, `제조사=Fractal Design`이다. 같은 제품임을 보여 주는 근거가 문서에 있는데도 충돌이 난다. 내부 제품 ID의 실제 형식은 `case:fractaldesign:terra`이며 하이픈이 없다.

## 원인

1. **제품 식별:** `validate`는 제목의 `identity_key`를 모델명, 또는 제조사·모델·버전 전체와만 비교한다. `Fractal Terra`는 둘 다 아니다. 기존 인포박스, 정규화 사양, Product Record는 보지 않는다.
2. **답변 경로 없음:** `target_identity_conflict`의 선택지는 `narrow_scope`, `change_target`이다. 제품은 preparation에 고정되고 제목도 바꿀 수 없어서, 사용자가 답해도 같은 입력으로는 질문이 사라지지 않는다.
3. **질문 상태 없음:** `validate`는 저장을 하지 않는다. 질문은 응답에만 있고, 모델이 다음 문서로 넘어가면 서버에 남는 기록이 없다. `submit_document`를 호출했을 때만 `needs_user_input`이 제출 기록에 남는다.
4. **실행 단위 조회 없음:** `get_document_submission`은 제출 하나만 읽는다. 한 `run_key`의 문서별 상태를 볼 도구가 없다.
5. **오류 가림:** 질문이 있으면 `outcome`이 `needs_user_input`이다. Fractal Terra는 표기 오류(`unparsed_infobox_value` 등)도 함께 있었으나 질문에 가려졌다.

## 이미 있는 보호

- 게시 차단: `submit`이 다시 검증하므로 질문이 남으면 게시하지 않는다.
- 소유 확인: `ledger.preparation`이 계정과 위키로 조회를 제한한다.
- 대상 고정: `preparation_target_conflict`, `preparation_product_conflict`.
- revision: `wiki_revision_conflict`로 기준 revision이 바뀌면 멈춘다.
- 후보 고정: `candidate_changed_since_validation`, `idempotency_conflict`.
- 판단과 근거 분리: `user_decision` 출처는 사양 근거가 아니다(`decision_is_not_fact_evidence`).
- elicitation: 폼과 backchannel을 모두 지원할 때만 쓰고, 미지원·시간 초과는 대화 질문으로 돌아간다. 거절과 취소는 게시로 이어지지 않는다.
- 잠금: 질문 대기 중에는 `publication_targets`를 잡지 않는다.

## 서버와 클라이언트의 경계

서버는 ChatGPT가 질문을 실제로 출력하게 강제할 수 없다. 서버가 보장할 수 있는 것은 게시 차단, 질문 상태 보존, 이후 응답에서의 재노출, 실행 상태 조회다. 질문 표시는 도구 설명과 서버 지시문으로 요구한다.

## 수정 방향

- 기존 문서의 식별 근거가 후보 제품과 일치하고 제목이 그 제품의 약칭으로 설명될 때만 충돌을 없앤다. 문자열 유사도는 쓰지 않는다.
- 다른 제조사, 모델 번호, 하드웨어 버전, 변형이 보이면 충돌을 유지한다.
- 질문 상태는 새 테이블 없이 preparation payload에 둔다.
- `validate_document`에 `answers`를 추가하고, `get_document_run`으로 문서별 상태를 조회한다.
