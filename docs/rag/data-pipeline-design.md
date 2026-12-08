# 공개 문서 수집·색인 설계안

## 확인된 사실

공개 API에서 1,238개 판본의 원문을 고정해 읽을 수 있었다. 제품 1,216개 중 기존 판독기가 내장 Product ID를 반환한 문서는 9개였다. SQLite 조사 데이터의 `snapshot_id`는 소유자의 제출 내용을 식별하며 공개 페이지 버전과 별도로 관리된다. 따라서 원문과 제품 실체, 조사 기록에 각각 식별자가 필요하다. [측정 방법](data-analysis.md) · [연구 데이터셋](../../backend/app/dataset/dataset.py) · [위키 조회](../../backend/app/integrations/mediawiki/revisions.py)

## 가정

최초 프로토타입은 공개 제품 문서로 범위를 한정한다. 후보 일반 문서와 제외 사유는 목록에 남긴다. 최신성 목표가 정해질 때까지 수동 스냅샷을 사용한다. 아래 키·포맷은 제안이며 기존 서비스의 DB 스키마와 독립적이다.

## 권고

### 프로토타입의 데이터 흐름

1. **대상 열거.** 운영자가 제공하는 읽기 전용 덤프가 있으면 그 시점·범위를 기록한다. 현재 확인된 대안은 익명 `action=query`의 ns=0 페이지 목록이다. `allpages` continuation과 마지막 revision을 수집하고 `(wiki_id, pageid)`로 중복 제거한다. 템플릿 사용 목록은 제품 분류의 대조군으로 쓴다. 제품 제목 전용 MCP의 후보·한도는 전수 추출에 맞지 않는다. [카탈로그](../../backend/app/products/catalog.py) · [인벤토리](../../backend/app/cli/infobox_inventory.py)
2. **원본 동결.** 열거한 revision ID를 작은 배치로 읽고 `pageid/revid/parentid/timestamp/contentmodel`, 그때의 제목·canonical URL, main slot의 원문과 SHA-256을 저장한다. 요청한 ID와 응답을 일대일 대사한다. 읽기 실패·누락·숨김을 분리하고 미완료 목록은 재시도한다. UTF-8 원문은 공백이나 개행도 정규화하기 전에 해시한다. [판본 API](https://www.mediawiki.org/wiki/API:Revisions)
3. **대상 분류.** `is_review_title`, namespace, `public_product_document`, 최상위 제품 틀을 적용한다. JSON status와 표시값이 충돌하거나 여러 제품 틀이 모호하면 `needs_review`로 남긴다. 슬래시가 있는 정상 모델을 일괄 제외하지 않는다. 별칭·redirect와 청크 본문을 분리한다. [제목 규칙](../../backend/app/core/titles.py) · [공개 정책](../../shared/product_policy.py) · [분류](../../backend/app/audit/checks.py)
4. **구조와 본문 분리.** `wiki_record.read`의 `projection_valid`, `projection_reconciled`, `unresolved_fields`, 변경된 표시 칸을 저장한다. 유효한 JSON은 사양 행으로 보존한다. 수동 편집·구형 페이지에서는 독자가 보는 칸과 안전하게 판독한 값만 채택한다. 원문과 불일치한 값을 수치 필터에 넣지 않는다. 본문은 절·문단을 기준으로 나누고 헤더 경로, 동일 헤더의 순번, 원문상의 문자 구간과 해시를 보관한다. JSON 텍스트 전체를 본문에 또 넣지 않는다. [판독기](../../backend/app/products/wiki_record.py) · [절 범위](../../backend/app/wikitext/patches.py)
5. **사양 정규화.** 각 값에 원표기, 타입, 단위, 축 이름, 한정 조건, 출처 ID를 붙인다. 공통/하드웨어 revision/구성/SKU 계층을 유지한다. 같은 scope 안의 사실로만 복합 조건을 평가한다. 용량 배열을 가능한 모든 조합으로 전개하지 않는다. 가격은 통화·성격·지역·기준일을 유지한다. MHz↔MT/s, 슬롯↔mm 같은 추정 변환은 수치 칸을 비운다. `unknown`, `not_applicable`, 충돌과 해석 실패는 서로 다른 상태로 남긴다. [공유 계약](../product-projection.md) · [DRAM](../ram-family-specs.md) · [적용성](../../backend/app/products/applicability.py)
6. **스냅샷 검수·색인.** 작은 로컬 파일 세트(raw·정규화 JSONL·manifest)와 재생성할 수 있는 파생 인덱스로 시작한다. 정렬·직렬화·해시 규칙, 코퍼스/파서/스키마 버전, git SHA, 필터, tokenizer revision, 제외·실패 수를 manifest에 기록한다. 인터넷을 끈 상태에서 같은 raw를 두 번 처리해 결과 키·해시가 같은지 확인한다. 평가기는 manifest ID를 선택한다.

### 레코드 계약 제안

| 대상 | 키 및 최소 메타데이터 | 사용 예 |
|---|---|---|
| 페이지·판본 | `doc_id=(wiki_id,pageid)`, `doc_version=(doc_id,revid)`, title_at_read, namespace, canonical_url, oldid_url, revision_timestamp, raw_hash, visibility | 이름 변경 후 같은 문서 찾기, 평가 당시 판본 열기 |
| 제품 연결 | doc_id, category, template, manufacturer_raw, model, model_number, aliases, nullable product_id와 그 출처 | 확정된 Product ID가 없는 제품도 보관. 같은 제목의 재생성은 새 page ID로 취급 |
| 근거 단위 | doc_version, kind(절/사양), field_path 또는 section_path, 반복 순번, span/infobox·인자명, raw_value, evidence_hash | 같은 이름의 절이나 여러 revision별 ‘높이’를 구별. scope 내 locator를 재판독해 인용 검증 |
| 사양 행 | scope 식별자와 부모(scope가 common/config/SKU/hardware revision 중 무엇인지), typed_value, named_axes, unit, condition, source_ids, fact_state, verification | 한 구성에서 GPU 길이와 쿨러 높이를 동시에 검사 |
| 관계·출처 | 출발 페이지·판본, edge_type(링크/분류/틀/출처/후기), 목적지 page ID 또는 당시 제목·URL, 출처 locator·적용 모델·확인 수준 | 외부 링크와 내부 제품 연결을 분리. 원문에서 확인 가능한 근거만 인용 |
| 파생 인덱스 | corpus_manifest_hash, parser_version, chunk_policy, lexical 설정 또는 embedding model revision·차원·정규화·거리 | 같은 자료에서 검색 방식만 교체. 긴 절을 나누면 하위 구간에 새 청크 ID 부여 |

`chunk_id`는 doc_version·근거 종류·locator·변환 버전·내용 해시를 결정적으로 직렬화해 만든다. 같은 값 재처리는 멱등이어야 한다. `dataset_version`은 정렬된 원본 manifest와 선정 정책의 해시로, 파생 인덱스는 별도 빌드 ID로 구분한다. URL이 바뀌어도 doc_id는 유지한다. 과거 답변에는 oldid 링크와 당시 근거 위치를 함께 제공한다.

### 갱신·삭제·운영 부하

| 사건 | 초기 프로토타입 | 운영 후보와 검증 조건 |
|---|---|---|
| 편집·신규 | 저빈도 메타데이터 목록을 대조해 변경된 판본만 읽는다. 새 버전을 준비한 뒤 문서 단위로 기존 청크·사양을 전부 교체한다. | recentchanges의 기간·continuation·rcid를 저장하고 겹치는 구간을 재소비한다. 지연·중복·역순 이벤트는 현재 공개 revision 재확인과 멱등 키로 처리한다. |
| 이동·리디렉션 | 같은 page ID면 제목·별칭·canonical URL 갱신. 새 ID로 같은 제목이 생기면 다른 문서로 취급한다. | 이동 로그·색인 역참조로 제목 캐시와 관련 링크를 갱신한다. 반환 문서의 최신 URL과 과거 인용을 각각 검사한다. |
| 삭제·비공개화 | 완전한 목록 대조 후 개별 확인 또는 명시적 로그로 tombstone을 만든다. 부분 응답은 삭제 근거에서 제외한다. 가시성 확인에 실패한 문서는 제공 보류 상태로 둔다. | 검색·벡터·응답 캐시·근거 뷰에서 함께 제거한다. 삭제 후 복구는 현재 공개 상태 확인 뒤 재수집한다. 보관된 원본/Golden의 접근 제한·삭제 정책도 적용한다. |
| 배치 실패·중단 | 마지막 성공 스냅샷과 실패 내역을 유지한다. 불완전 배치를 새 기준선으로 승격시키지 않는다. | 새 세대를 옆에 구축해 수량·해시·근거 무결성을 검증한 후 포인터를 교체한다. checkpoint는 반영 완료 후 전진한다. 롤백 시에도 삭제 차단 목록은 적용한다. |
| 의존 변화 | 스키마·틀·파서 버전이 바뀌면 영향 부품군만 로컬 raw에서 다시 처리한다. | 틀 transclusion·분류·리디렉션 의존 관계를 추적한다. 템플릿 편집으로 표시가 달라져도 제품 자체 revid가 그대로일 수 있다. 렌더 HTML을 쓰면 렌더 시점과 틀 버전도 관리한다. |

API는 작은 순차 배치, `maxlag`, 오류별 지수 backoff, 요청 수·응답 바이트·재시도 상한을 사용한다. 이벤트 보관 기간을 넘긴 중단은 전체 **메타데이터** 대사로 복구한다. 질의마다 운영 DB를 조회하거나 모든 본문·외부 출처를 다시 읽을 필요는 없다. [배치 조회 구현](../../backend/app/integrations/mediawiki/pages.py) · [변경 이벤트 API](https://www.mediawiki.org/wiki/API:RecentChanges)

## 미결 질문

공개 corpus 복제·보관 기간, 숨김·삭제 전파 기한, 덤프 제공 가능 여부, 고정 wiki_id의 운영 소유자를 정해야 한다. 추후 비공개 조사를 사용하려면 계정별 자료 범위·내보내기 권한·공개 근거와의 대조 정책이 필요하다.

## 알려진 한계

메타데이터 대사 기반 관리형 갱신과 롤백의 시험 결과는 [색인 운영 기록](index-lifecycle/results.md)에 있다. [recentchanges 증분 갱신](recent-changes/results.md)은 전체 대사와 함께 선택적으로 실행할 수 있다. 공개 원문은 고정할 수 있지만 외부 제조사 링크의 내용과 MediaWiki의 과거 렌더 결과는 독립적으로 변한다. 원본 접근 제한과 실험 재현이 충돌하면 해당 판본의 가시성 정책을 우선하고 재현 불가 사유를 남긴다.
