# 이미지 파이프라인 개발·검증 보고서 — 2026-11-03

기존 `fix/image-extraction-and-validation` 작업 트리를 찾아 중단된 추출기·디코더를
통합하고 그 브랜치에서 개발을 재개했다. 임시 v2 변경은 별도 패치로 보존했으며
원래 checkout은 clean main으로 복원했다. 기존 다른 작업 트리와 브랜치는 유지했다.

## 개발 결과와 PR 의존 관계

| 단계 | 브랜치 | PR | 범위 |
|---|---|---|---|
| A | `fix/image-extraction-and-validation` | [#30](https://github.com/rokpolar/wiki-ai-extension/pull/30) | 다중 후보·실제 디코딩·품질·32개 결함 Fixture |
| B | `fix/image-product-matching` | [#31](https://github.com/rokpolar/wiki-ai-extension/pull/31) | SKU·출력·세대·Revision·공통 사진·검토 순위·AI 확장점 |
| C | `feat/image-rights-evidence` | [#32](https://github.com/rokpolar/wiki-ai-extension/pull/32) | Commons API·서면 증거·관리자 승인·취소 이력 |
| D | `refactor/image-backfill-state-machine` | [#33](https://github.com/rokpolar/wiki-ai-extension/pull/33) | 상태·lease·중단 이력·백오프·마이그레이션 Dry Run/백업 |
| E | `feat/image-source-adapters` | [#34](https://github.com/rokpolar/wiki-ai-extension/pull/34) | 제조사 Adapter·MCP/CLI 관리·계정별 지표 |
| F | `test/image-upload-e2e` | [#35](https://github.com/rokpolar/wiki-ai-extension/pull/35) | Mock E2E·응답 유실/설명 실패 복구·Wiki SHA·빈 필드 보존 |

A는 main을 대상으로 하며 B→C→D→E→F 순서로 앞선 브랜치를 대상으로 한다.
자동 병합과 운영 배포는 하지 않았다. F에는 E2E에서 발견한 업로드 복구·승인 재확인·
원본 조건 변경·후보 재등록 결함의 수정도 포함한다.

기존 일반 첨부 API와 MCP 입력/annotation 계약은 유지했다. 대표 사진 품질 결과는
`file_validation`으로 추가했다. 일반 사용자 소유 선언만으로 승인하던 경로와 NC/ND
자동 승인은 차단했다. 실제 외부 후보 업로드는 현재 관리자 승인·모델·권리·바이트
검사가 모두 필요하다. 계정 미연결 후보는 업로드 대상으로 자동 귀속하지 않는다.

주요 구현 파일은 `backend/app/plugin/photo_extract.py`, `image_sources.py`,
`image_evaluation.py`, `image_authority.py`, `commons_metadata.py`,
`image_job_runtime.py`, `image_management.py`, `image_management_tools.py`,
`image_upload_receipts.py`, 기존 `photo_acquisition.py`, `images.py`,
`document_tools.py`, `store.py` 및 `backend/app/content/image_check.py`다.
DB 초기화는 `backend/app/storage/pipeline.py`, 설정은 `backend/app/core/config.py`,
운영 명령은 `backend/app/cli/image_jobs.py`, `image_candidates_migrate.py`에 있다.
전체 변경 파일은 각 PR의 Files changed에서 독립적으로 확인할 수 있다.

## 로컬 및 CI 검증

- 기준 main: `1121 passed, 1 skipped`.
- PR F 제출 시점: `1277 passed, 1 skipped` (기준 대비 156개 추가).
- 재검토 수정 후: `1371 passed, 1 skipped`. 아래 "재검토 수정"을 참고한다.
- 두 실행의 skip은 선택적 PDF 테스트의 `reportlab` 미설치다. 이미지 경로의 skip이 아니다.
- Ruff check, format check, 제품 projection 계약 및 `git diff --check`를 실행했다.
- A~E GitHub Actions 6개 작업 전체 통과를 확인했다. F는 제출 후 Checks로 확인한다.
- 변경 전 바이트 재현: 1×1 GIF와 82×22 GIF가 `validated`, Lazy Loading URL은 빈 값이었다.
- 32개 제품 Fixture는 픽셀 9·상태 아이콘 5·404 9·빈 URL 4·다른 모델 5로 구성했다.
  재배포한 제조사 사진 없이 합성 HTML·디코딩 가능한 파일·Mock HTTP로 검사한다.
- Mock E2E는 실제 등록/디코딩/모델/라이선스/관리자 승인/의도 저장/업로드/설명/
  해시/인포박스/완료 기록을 연결한다. 운영 업로드 성공을 뜻하지 않는다.

## 재검토 수정

PR 제출 뒤 리뷰와 재검토에서 찾은 결함을 PR F 브랜치에서 수정했다.

- 업로드 복구: 원격 쓰기가 없다고 확인되면 다시 업로드하고, 중복 요청은 상태를 바꾸지 않는다.
  일시적 다운로드 실패는 복구 정보를 유지하고, MediaWiki 예외에서도 lease를 해제한다.
- 작업 상태: 재시도 일정과 후보별 실패 판단을 고치고, 다운로드 중 SQLite 쓰기 잠금을 풀었다.
  후보와 탐색 진행은 같은 트랜잭션으로 저장한다.
- 권리: 허가는 대상 이미지 범위에서만 인정한다. 서면 허가의 취소·만료는 조회와 지표에 반영한다.
- 제품: 사용 직전 서버 identity로 최신 출처를 다시 판정하고, 여러 모델 사진은 보류한다.
- 파일 설명: 해시와 분리해 확인하고, 다른 권리 기록은 자동으로 고치지 않고 보류한다.
- receipt와 후보 상태는 같은 트랜잭션에서 소유 토큰과 유효 lease를 조건으로 확정한다.

추가 스키마: `image_candidates.product_recheck_json`. 위 결과는 로컬 테스트와 Mock MediaWiki
검증이다. 실제 Wiki 쓰기는 수행하지 않았고, 규칙 기반 다중 모델 판별의 운영 보류율은 미측정이다.

## 실제 데이터 조회

연결 계정 `Sffwikibot`의 `get_connected_profile`, `get_profile`,
`get_photo_backfill(include_image_jobs=true, limit=100)`을 읽기 전용으로 호출했다.
운영 build는 아직 `75fbf3e` / `0.14.0`이다. 새 코드는 배포하지 않았다.

| 검증 항목 | 개선 전 요청 기준 | 개발 후 운영 조회 |
|---|---:|---:|
| 전체 SFX 작업 | 72 | 72 |
| 잘못된 후보 | 32 | 과거 문제 URL 32개 유지; 현재 바이트 미검증 |
| 유효한 이미지 후보 | 미검증 | 미검증 |
| 제품 일치 검증 완료 | 미검증 | 0 |
| 라이선스 승인 완료 | 0 | 0 |
| 업로드 성공 | 0 | 0 |
| 인포박스 반영 성공 | 0 | 0 |

전체 조회 85개는 이미지 작업 72개와 CPU 백필 13개다. SFX 72개가 partial이고,
67개에 구형 `search_not_performed`가 남아 있다. 후보 URL이 있는 작업은 68개지만
유효 파일·정확한 제품·권리 승인과 같은 의미가 아니다. Fixture의 제품/저장 URL 32개가
현재 API에 모두 남아 있는 것을 확인했다. HTTP 404와 실제 파일 크기를 운영 URL에서
이번에 다시 검증한 것은 아니다. 약 46개 구형 후보의 원본 DB 전체는 별도 재조회하지 않았다.

새 로컬 코드가 결함을 차단하는 결과와 운영 데이터가 개선된 결과를 혼합하지 않는다.
운영 조회·파일 다운로드를 테스트 통과 근거로 사용하지 않았다.

## 배포·백업·롤백

운영 적용은 이 보고서에서 실행하지 않았다. 적용 담당자는 다음 순서를 따른다.

1. 이미지 쓰기와 수집 작업을 중지하고 실행 중 lease·manifest를 보존한다.
2. 기존 환경의 `PLUGIN_DB_PATH`를 확인한다. compose 기본은 `/data/plugin/plugin.sqlite3`다.
   SQLite backup API로 DB를 관리자 전용 디렉터리에 복사한다. WAL 파일을 무시한 단순
   DB 파일 복사는 사용하지 않는다. 백업 파일은 0600이며 integrity_check를 확인한다.
3. 백업 사본에 새 릴리스를 적용해 추가형 마이그레이션과 아래 오프라인 테스트를 실행한다.
4. 실제 계정·Wiki 식별과 새 MCP 도구를 확인하고 읽기 전용 목록/상세/지표부터 점검한다.
5. 구형 후보는 Dry Run 결과를 검토한 뒤 별도 승인된 운영 절차에서만 apply한다.
6. 이미지별 권리 근거와 관리자 승인 및 실제 실행 승인을 모두 확보한 뒤 한 건으로 시작한다.

추가 스키마는 `image_candidates.file_validation_json`, `image_candidates.product_recheck_json`, `image_rights_documents`,
`image_authority_events`, `image_job_runs`, `image_upload_receipts`다. 기존 후보·백필·
승인 이력은 삭제하지 않는다. 구형 미연결 후보를 현재 계정/Wiki에 임의 연결하지 않는다.

```sh
cd backend
ruff check .
ruff format --check .
pytest -q
python -m app.cli.image_jobs list --owner ACCOUNT --account-id ACCOUNT_ID --wiki-id WIKI_ID
python -m app.cli.image_jobs metrics --owner ACCOUNT --account-id ACCOUNT_ID --wiki-id WIKI_ID
python -m app.cli.image_candidates_migrate --owner ACCOUNT --account-id ACCOUNT_ID --wiki-id WIKI_ID
# 아래 apply는 별도 운영 승인 뒤에만 실행한다.
python -m app.cli.image_candidates_migrate --owner ACCOUNT --account-id ACCOUNT_ID --wiki-id WIKI_ID \
  --apply --backup /secure/backups/images-before-migration.sqlite3
```

실패하면 이미지 쓰기를 중지한 상태에서 이전 릴리스로 돌아간다. 새 DB 컬럼·증거·
승인/취소·업로드 의도는 삭제하지 않는다. DB 복원은 장애 복구가 필요한 때에만 별도
검토하며, 외부 Wiki에 이미 쓰인 파일/리비전과 receipt를 먼저 대조한다. 복원한 옛 DB로
불명확한 업로드를 자동 재실행하지 않는다. 원본 행과 immutable 이력은 복구할 수 있다.

## 남은 운영 검증과 제한

- 72개 제품의 새로운 이미지·재사용 허가를 확보하거나 운영 큐를 갱신하지 않았다.
- 모델/SKU·세대·색상·공통 사진의 근거가 부족한 후보는 보류한다.
- 관리자 전용 원문 저장소와 document_id의 접근 제어는 운영자가 제공해야 한다.
- 모든 실제 API 호출을 포함하는 평균은 미검증이다. 현재 계측은 수집 경로 요청/시간이며
  과거 실행과 MediaWiki 내부 호출 수를 추정하지 않는다.
- 동적 페이지용 브라우저 수집과 Vision/LLM 실행은 도입하지 않았다. 공통 추출기와
  규칙 기반 검사를 기본으로 하며 모델은 교체 가능한 보조 증거 인터페이스만 제공한다.
- 운영 배포, 실제 마이그레이션, 파일 업로드, Wiki 편집, 실제 쓰기 장애 복구는 미수행이다.
- 현재 외부 이미지 서버의 응답/라이선스 조건을 전수 재검증하지 않았다.
