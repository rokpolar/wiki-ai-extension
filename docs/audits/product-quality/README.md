# SFFWiki 구조·제품명 점검

2026-11-13 사용자 결정으로 종전 제품 품질 전수감사를 구조·제품명 점검으로 바꿨다. 사양·출처·이미지 검사와 full 5-check 완료 조건은 폐기한다. 제품 위키의 공동 편집과 구조화 데이터 검색/RAG 사용을 우선한다.

- 현재 계획: [현재 남은 작업 계획](../../sffwiki-week-plan-2026-11-13.md). 마감 2026-11-15(일) 23:59 KST.
- 현재 정책: [audit-policy.md](audit-policy.md).
- 현재 진행률: [structural-review-progress.json](structural-review-progress.json). 312/312 구조·제품명 점검 완료, 남은 0개.
- B001 근거: [구조 감사](reviews/B001-live-wiki-audit-2026-11-12.json), [제품명 별칭 설명](reviews/B001-identity-warning-followup-2026-11-13.json). 기존 근거를 재사용했으며 새 실시간 읽기를 뜻하지 않는다.

## 실행

배치의 page_id 목록으로 제품을 한 번 읽고 구조 파싱·스키마·제품명 동일성만 확인한다. 기존 alias/variant와 브랜드 약칭은 허용한다. 문서별 사양 조사, 출처 접속, 이미지 조회, SKU 전수조사를 시작하지 않는다. 여러 검사를 함께 반환하는 도구에서는 structure/identity 결과만 사용하고 링크·이미지 후속 검사를 호출하지 않는다. 선택 실행이 없으면 기존 원문 파싱과 이름 대조만 사용한다.

revision은 조회 때 기록한다. 구조·제품명·ID 변경이 확인되거나 실제 편집 직전 충돌 확인이 필요한 때만 재조회한다. 일반 revision 증가로 배치 전체를 되돌리지 않는다.

진행률 한 파일과 실제 결함 목록만 갱신한다. 한 행의 애매함 때문에 다음 제품/배치를 멈추지 않는다. B001은 기존 근거, B002–B009는 수집 원문 점검으로 종료했다. 제품별 결과는 [structure-name-results.jsonl](structure-name-results.jsonl)에 있다. 이 결과는 수집 당시 revision 기준이며 새 실시간 조회가 아니다. 전체 일정과 코드 결함·읽기 경로 확인은 위 주간 계획을 따른다.

## 기존 자료 보존

`inventory.json`, `quality-audit-queue.json`, `progress.json`, `events/`, `result.schema.json`, `audit-config.json`은 종전 5-check 감사 이력이다. 해시·이벤트·기존 결과를 변경하지 않는다. `progress.json`의 full 5-check 완료 0/312를 현재 구조·제품명 진행률로 사용하지 않는다. 해당 스키마/CLI의 다섯 VERIFIED 요구를 맞추려고 제외한 검사를 실행하거나 거짓으로 VERIFIED를 넣지 않는다. `validate`는 보존 이력의 정합성을 확인하는 용도로만 쓴다.

기존 보고서와 초기 batch 표는 당시 사실 기록이며 현행 작업 지시가 아니다. 이전 README는 Git 이력에서 확인할 수 있다. Product ID·Canonical·게시 영수증 및 초기 스냅샷을 보존한다. Wiki/Record/운영 DB/이미지 변경·자동 병합 권한은 이 계획에서 추가하지 않는다.

점검은 완료됐고 #62·#66은 종료했다. [PR #85](https://github.com/rokpolar/wiki-ai-extension/pull/85)는 병합·배포됐다. 실제 잔여 작업은 [Issue #23](https://github.com/rokpolar/wiki-ai-extension/issues/23)에서 관리한다.
