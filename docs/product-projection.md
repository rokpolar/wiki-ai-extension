# 제품 공개 비교 데이터 계약

생성기는 사람이 읽는 기존 인포박스 사양을 보존하고 `정규화 사양`에 nowiki JSON v1을 함께 넣는다. 계약 원본은 `shared/product_projection.json`이며 독립 배포되는 backend와 filter backend에 동일한 복사본을 둔다. `python scripts/check-product-projection.py`는 JSON과 공개 문서 정책 함수의 일치를 검사한다.

JSON은 `category`, `document_status`, `fields`, `configurations`, `display_fields`, `display_hash`를 가진다. dimensions는 축 이름과 단위를, quantity는 값과 단위를, price는 amount/currency/price_kind와 지역·기준일을 보존한다. 조건별 사양은 같은 configuration 안에 둔다. 텍스트의 `<`, `>`, `|`는 JSON escape로 저장하므로 값에 nowiki 종료 문자열이 있어도 틀을 탈출하지 않는다. 표시 필드가 수정되거나 추가되면 해시가 맞지 않는 JSON은 사용하지 않는다.

필터 format_version은 3이고 Redis 캐시 접두사는 `filter:v4`다. 기존 문서에 JSON이 없거나 만료되면 단위가 일치하는 명백한 단일 값과 축 이름이 있는 치수만 파싱한다. `3.7슬롯`, `RTX 4060`, `GPU332/336mm`, 구성별 조건이 섞인 값에서 첫 숫자나 최댓값을 꺼내 길이로 사용하지 않는다. 원문은 카드·검색·비교표에 남긴다. 공통 수치와 조건부 수치를 분리하고, 여러 제약은 같은 configuration/SKU에서 모두 일치해야 한다. 조건부 축은 공통 최대치로 정렬하지 않는다.

가격에는 환산을 적용하지 않는다. 통화와 가격 종류마다 별도 축을 만들며 통화 미상의 금액은 원문과 money 메타데이터만 남기고 수치 축에서 제외한다. 기본 통화는 KRW가 존재하면 KRW, 아니면 빈도가 높은 통화이며 동률은 통화 코드순이다. 메모리 세대와 제조사 태그는 비교용으로 정규화하고 상세 원문을 덮어쓰지 않는다. MHz와 MT/s는 각각 유지한다.

공개 제품은 ns0이며 명시 상태가 없으면 production으로 본다. Record는 `document_status=production|test`를 지원하며 인포박스 `문서 상태`와 JSON에 같은 상태를 싣는다. test/시험/테스트/sandbox 상태, 명시 테스트 마커, 제품이 아닌 namespace는 검색·게시·필터의 공통 정책으로 처리한다. 실제 제품 이름에 Test라는 문자열이 있다는 이유로 제외하지 않는다.

## 운영 전환과 기존 문서 검토

코드 변경은 위키 문서를 자동 수정하지 않는다. 다음 순서로 운영 전환한다.

1. 각 제품 틀의 TemplateData에 `정규화 사양`과 `문서 상태` 문자열 파라미터를 추가한다. `templatedata_proposal(category)`가 변경 제안을 제공한다. JSON은 표시 사양으로 출력할 필요가 없다. 동봉 HDD 틀은 두 인수를 받아들이되 출력하지 않는다.
2. 기존 CPU/GPU/케이스 문서에서 모호한 치수와 테스트 상태를 검토한다. 아래 항목은 검토 보고서의 후보이며 이 변경에서 값을 추정하거나 실제 문서를 이동하지 않았다.
3. 확인된 출처로 Record를 재생성하고 새 인포박스를 미리 검토한다. 변환 불가 값은 원문을 유지한 미확정 사양으로 남긴다. 기존 revision ID·원문·변경 제안을 함께 보관하면 이전 revision으로 복구할 수 있다.
4. backend와 filter를 배포한 뒤 내부 인증 갱신을 호출한다. 새 접두사로 캐시를 만들며 API 오류·중간 배치 실패는 이전 성공 스냅샷을 교체하지 않는다. 갱신 실패 시 24시간 이내 last-good에는 stale 메타데이터를 붙인다.
5. 케이스 구성 조합, GPU 슬롯/두께, USD/KRW, 실제 DDR5 제품, 테스트 문서 제외, 비교표 열 폭과 긴 원문을 확인한다. 실패하면 이전 코드와 보관한 위키 revision으로 복구하고 기존 캐시를 삭제하지 않는다.

| 검토 후보 | 자동 변환하지 않는 이유 | 확인할 자료 |
| --- | --- | --- |
| SSUPD Meshlicious CPU/GPU | 3슬롯/4슬롯 구성 조건이 다름 | 같은 구성의 쿨러 높이·GPU 길이·두께 |
| DAN C4-SFX GPU | 3.7슬롯을 mm로 바꿀 수 없음 | 실제 길이·높이·두께와 슬롯 폭 |
| LAOPENG LP-P6 GPU | 모델명 4060은 길이가 아님 | 제조사 명시 치수와 호환 구성 |
| CPU의 테스트·TestCPU·Testcpu2 후보 | 제목만으로 시험 문서 확정 불가 | 작성 의도·명시 상태·적절한 namespace |

운영 갱신 토큰은 서버와 내부 cron에만 둔다. 비어 있으면 갱신 API를 거부한다. Redis가 없으면 운영 빌드/준비 상태는 실패하며 메모리 대체는 명시 mock 모드에만 허용한다. `/livez`는 생존 상태, `/readyz`와 `/api/health`는 준비 상태다.
