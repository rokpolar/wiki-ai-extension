# SFFWiki 현재 남은 작업 — 2026-11-13 정리

기존 주간 계획의 312개 점검·#66 수정·배포는 완료했다. 진행 허브는 [Issue #23](https://github.com/rokpolar/wiki-ai-extension/issues/23) 한 곳만 사용한다. 사양·출처·이미지 검사는 작업과 완료 조건에서 제외하며, 과거 5-check 이력을 재개하지 않는다.

SFFWiki의 목적은 사용자가 직접 고치는 위키와 구조화 데이터 검색/RAG다. 아래 세 항목만 실제 잔여 작업이다. 별도 사양 인증·전수 재감사·새 RAG 시스템 구축을 추가하지 않는다. 기존 이번 주 마감은 2026-11-15(일) 23:59 KST다.

## 남은 작업

| 순서 | 작업 | 현재 근거와 종료 조건 |
|---|---|---|
| 1 | 본문 지시문을 문체 경고와 분리해 오류로 처리 | `backend/app/policy/validate.py`에서 injected_instruction이 일반 warnings 경로로 들어간다. 새로 삽입한 해당 지시문이 errors로 반환되고 게시가 차단되는 회귀를 추가한다. 제품 문서 전수조사는 하지 않는다 |
| 2 | 불필요한 문체 경고를 검증 응답에서 제거 | author_note, short_section, structure, infobox_long_value, revision_sections_missing, unsupported_related가 현재 코드/테스트에 남아 있다. 해당 문체 경고는 반환하지 않도록 수정한다. JSON 파싱·타입·제품 오연결·데이터 소실 오류는 유지한다 |
| 3 | 별도 필터·비교 화면의 최신 Wiki 반영 확인 | #85는 현재 Wiki 검색·구조화 조회를 확인했지만 별도 `wiki-filter-extension`의 실제 화면까지 확인한 근거는 아니다. 기존에 수정된 대표 문서 한 개로 읽기 경로/갱신 주기/화면 반영을 확인하고, 지연·오류가 재현될 때만 해당 저장소에서 수정한다. 현재 결함으로 확정하지 않는다 |

1–2는 11월 13–14일 코드와 관련 회귀로 처리한다. 3은 11월 15일까지 대표 사례 한 개를 확인한다. 코드 변경에만 관련 검사와 필요한 배포를 수행한다. 전체 312개 재조사나 클라이언트별 중복 실행은 하지 않는다. 이 계획 정리는 구현·배포·실제 Wiki 편집을 완료했다는 뜻이 아니다.

## 이미 완료한 작업

- 제품 구조·제품명 312/312: [현재 진행률](audits/product-quality/structural-review-progress.json). [#62](https://github.com/rokpolar/wiki-ai-extension/issues/62) 종료.
- #66 구조 데이터 소실 수정, 관련 회귀 326 passed, 테스트 공용 helper 정리 후 문서 테스트 135 passed.
- [PR #85](https://github.com/rokpolar/wiki-ai-extension/pull/85) 병합 및 commit `17356bc04c51cdbc8b0d036cf405ab51a3f6b448` 운영 배포. PR/병합 CI 각 4/4 SUCCESS.
- 격리 실제 Wiki에서 validate→submit→read 데이터 보존과 수동 수정 후 조회/검색 확인. 운영에서는 기존 문서 3개를 읽기 전용으로 확인하고 원문/revision·DB 6개 테이블 보존 및 API/MCP readiness 확인. [배포 근거](https://github.com/rokpolar/wiki-ai-extension/pull/85#issuecomment-6840646153). #66 종료.
- NVIDIA page136의 이동·편집 이력·리다이렉트는 #58 댓글과 저장소의 삭제 후 대조 보고서에 완료 근거가 있다. B001 제품명/variant 경고도 별칭 설명으로 종료했다. 사양 재조사를 재개하지 않는다.
- 문서 재개 시 mode/account 바인딩과 중복 게시 보호는 현재 문서 회귀에 있다. 클라이언트 3종을 반복 실행하는 과거 계획은 폐기했다. 필터 화면 확인만 위 3번에 남긴다.

## 폐기하거나 활성 범위에서 뺀 작업

- #10 Work 시드 자동화: 해당 코드·도구·runner가 현재 main에서 제거됐다. 기능 복원이나 옛 결함 수정을 재개하지 않는다. 종료 사유는 기능 폐기이며 11개 결함을 개별 수정했다는 뜻이 아니다.
- #23의 옛 #16 출처 검증 확대와 #58 제조사 정오표/메모리 버스 재조사: 현재 범위에서 폐기.
- #23의 옛 #18 처리 개수/동시 작업자 계약: 제거된 Work/수집 흐름의 계약으로 현재 작업 아님.
- 이미지 삭제·마이그레이션·권리/사진 점검, SKU 전수조사, 고아 Record 정리: 활성 작업에서 제외. 이력·데이터만 보존.
- 저장소 공개 전환·Git 이력 재작성은 현재 제품 완료 조건이 아니다. 저장소는 현재 PRIVATE이며, 소유자가 별도로 요청할 때만 범위를 정한다. 그 준비 절차를 현재 개발/배포 차단 조건으로 쓰지 않는다.

## 이력 보존

기존 inventory, 5-check queue/progress, events, 원본 수집 자료와 보고서는 변경하지 않는다. 기존 상태의 미검증 표시는 현재 잔여 작업이 아니다. 미추적 개인 계획 파일 `refactor-plan.md`는 수정하지 않는다.
