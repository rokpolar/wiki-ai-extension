# Phase 2 기반 구축 검증

2026-11-09 PR #63 검토 후 보완: COMPLETED의 구조화된 최신 Wiki 조회 증거와 초기/Web 관찰 identity 분리를 추가했다. 실제 이벤트/결과가 없는 준비 상태임을 확인하고 schema/config와 파생 queue/progress를 갱신했다. 기존 inventory와 Phase 1 자료는 수정하지 않았다. 이 변경은 기존 결과 이력의 schema migration이 아니며, 결과가 있는 감사 디렉터리는 재초기화하거나 config/schema 해시를 바꿔 재사용할 수 없다. 최초 준비 head `b860b2c73f0981da3ebb59375a66dfa59487c0b048e59d7f56f22351b4b6e1b7`과 파일은 이전 Git commit `70f291b`에 보존된다.

실행 범위는 로컬 저장소와 네트워크가 차단된 pytest fixture다. 실제 Wiki/MCP/운영 DB/제조사 자료 검증을 수행하지 않았다. [기계 판독 기록](validation.json)은 검사한 코드 파일의 SHA-256과 실제 실행 결과를 보존한다. 제출 commit의 CI는 PR checks를 기준으로 한다.

- 신규 정적 ID·배치·체크포인트·결과 계약 검사71 passed.
- 전체 백엔드1,743 passed / 1 skipped. skip은 기존 선택적 PDF 의존성 검사이며 성공으로 세지 않았다.
- Ruff check/format, Product projection 계약 검사 PASS.
- result JSON Schema 자체의 meta-schema 검사 PASS.
- 소스 해시와 파라미터를 동일하게 주면 준비 inventory를 재생성하여 같은 객체를 얻는다.
- 312개/중복0, 테스트16개·삭제10개 제외. 모든 제품이 한 번씩9개 초기 배치에 포함되며 각 배치는35/34개다.
- 기존 ID만 사용하며305개 과거 게시 연결·6개 embedded-only·1개 미확인,7개 기록된 Canonical/alias9개를 구분한다. 마이그레이션 PASS를 현재 운영 조회 PASS로 바꾸지 않았다.
- 새 결과 ID 중복/충돌, 오래된 checkpoint·title·revision, 다른 session, 미검증 완료, 잘못된 근거/권리/사용자 답, 재입력 및 배치 부분 실패를 검사했다.
- PR 검토 보완 회귀18개를 추가했다. 완료 시 최신 조회 누락/대상 불일치/과거 조회 선언/없는 페이지/잘못된 근거 종류·참조/시각 불일치·역전·형식 오류를 배치 전체 쓰기 전에 거부한다. 초기/Web identity 분리, 현재 revision에 맞춘 관찰 무효화, 같은 revision의 identity 변경 재검증, 관찰 입력 오류와 과거 결과 보존도 검사했다. 미완료 결과는 최신 조회 증거가 없어도 보류 상태로 기록할 수 있다.
- revision 변경은 완료율을 낮추고 재검증을 요구하며, 이전 결과/ID/원장을 유지한다. 보류 후 열린 질문/finding을 누락해 완료할 수 없다.
- 두 프로세스가 같은 head에 쓰면 한 개만 기록된다. event 이후 파생 파일 저장 장애는 rebuild로 복구한다. 이미 확인된 마지막 event가 사라진 경우는 조용히 되감지 않고 오류로 중단한다.
- 현재 제품 큐에는 실제 결과 이벤트0개, 준비9개 READY, 실제 품질 검증0/312다. 완료/실패/보류 fixture는 tmp_path에만 저장했다.

재실행:

```sh
cd backend
.venv/bin/pytest -q tests/test_quality_identity.py tests/test_quality_workflow.py
.venv/bin/pytest -q
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/python ../scripts/check-product-projection.py
.venv/bin/python -m app.cli.product_quality_audit validate
```

관찰/근거의 내용이 실제로 참인지, 현재 서비스가 같은 상태인지, Web 담당자가 URL을 실제로 읽었는지는 이 오프라인 검증기가 입증하지 못한다. 실제 조사·근거 리뷰와 GitHub 기록이 필요하다. 로컬 flock은 서로 다른 Git checkout을 잠그지 않으므로 단일 기록 담당자와 pull/CAS/리뷰 규칙을 사용한다. schema/inventory를 바꾸는 새 감사 범위나 완료된 같은 revision의 재검토는 별도 이력을 보존하는 명시적 검토가 필요하다.
