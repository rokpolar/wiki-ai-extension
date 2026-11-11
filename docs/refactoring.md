# MCP 중심 리팩토링

기준 커밋은 `5c79b4c`, 작업 브랜치는 `refactor/mcp-project-cleanup`이다. 서버 배포·위키 게시·운영 데이터 변경은 범위 밖이다.

## 유지 / 보관

MCP 전체 도구, 웹 초안 관리·로그인·가입 자동 승인 로그, 디시 읽기·후보 수집·Work 큐, 가입 승인 worker·Beat, Mac Excel 실행기·검토 GUI를 유지한다.

웹 OpenRouter 경로와 갤러리 자동 실행은 `archive/`로 보관했다. 공용 인증·위키·이미지·파서·요청 제한은 활성부에 남는다. 기존 작성 API는 제거했으며 웹 기본 화면은 초안 관리다. 이전 작성 화면은 종료 안내를 제공한다.

## 내부 경계

- MCP 저장 어댑터 → 공용 Record/Draft 저장 서비스. 공개 이름·입력·파일 메타데이터·annotations는 별도 기준 스냅샷으로 확인한다. 동작을 정정한 도구 6개의 설명은 검토한 새 스냅샷으로 관리한다.
- 계정 정체와 제품 이름·별칭 비교를 공통화한다. 쓰기 직전 권한·해시·revision·승인 재검증을 제거하지 않는다.
- SQLite 최초 초기화와 연결·목록 저장소를 분리한다. DB 파일·프로세스별 초기화와 파일 잠금을 사용하며, 목록은 관련 Record·완료·승인을 배치 조회한다.
- 프런트엔드 초안 상태는 별도 모듈로 이동한다. 요청 순서·계정 전환·unmount 후 늦은 응답을 차단하며, 승인과 게시·재시도는 분리한다.
- 실행기는 장부·통신·프롬프트·CLI로 나누고, seed 필수와 결과 프로토콜 공통 fixture를 적용한다.
- 빈 다나와 결과는 invalid_content로 실패한다. 상품명이나 확인된 표가 있는 일부 결과는 보존한다.

## 데이터와 복원

기존 테이블·ID·원문·해시·버전 관계·승인·게시 이력·Redis 기록·파일·볼륨은 보존한다. 보관은 런타임 제외이며 삭제·자동 변환이 아니다.

백업은 plugin_data·approval_data와 존재하는 기존 draft_data를 포함한다. SQLite backup API와 무결성 검사로 일관된 사본을 만든다. DB/WAL·사용자 파일 보존과 분리 경로 복원을 임시 데이터로 검사한다. 운영 Docker 볼륨 백업 실행·실제 복원은 수행하지 않는다.

## 검증 기록 해석

기준 테스트는 backend 533개, frontend 28개였다. 기존 backend 중 114개와 frontend 중 21개는 보관 기능 검사로 분리했다. 활성 계약·동시성·백업·UI 상태 테스트는 별도로 추가한다. 테스트 수 감소를 회귀 누락으로 숨기지 않는다.

필수 검사는 backend pytest·Ruff, frontend Vitest·ESLint 검사·빌드(2026-11-07 React 전환 전에는 Svelte 검사), 실행기 Python·JS 검사, Compose 설정·shell 문법 검사, git diff --check다. 실제 ChatGPT/Firefox 연결·운영 게시 검증과 mock/로컬 회귀 성공은 구분한다.

현재 MCP의 문서 승인·실제 revision 확정·응답 유실 복구는 다시 설계하지 않는다. ORM·범용 파이프라인·신규 LLM 호출·모델 변경은 추가하지 않는다.

최종 반복 검사에서 승인 조회와 대체 승인 요청 사이에 다른 요청이 게시를 선점하는 경쟁 조건을 재현했다. 승인 요청 생성·상태 변경의 같은 SQLite 트랜잭션에서 진행/완료 여부를 확인하고, 선점된 호출은 원장의 실제 revision 또는 진행 상태로 응답하도록 보완했다. 원문만 보고 성공으로 판단하거나 승인·해시 검사를 건너뛰지 않는다. 강제 순서 테스트와 기존 동시 게시 반복 검사로 확인한다.

후속 검증에서 발견한 백업 동기화 권한, 목록의 항목별 DB 재조회, 안내 메시지 CSS 클래스 오류를 수정했다. 백업은 완료 후 지정 그룹에만 읽기를 허용하고 권한 설정 실패 시 latest 링크를 유지한다. 목록은 소유자가 일치하는 JOIN 결과를 재사용하며, 실제 SQLite 연결을 계측해 1·20·100개 모두 1회임을 검사한다. 승인·게시에서는 기존처럼 최신 연결 정보를 다시 읽는다. 목록과 개별 승인 조회의 결합 정보 일치, 백업의 그룹 미설정·권한 실패·원본 .env 보존, 안내 클래스도 회귀 검사한다.

### 실행 결과

도구 경계 후속 수정에서는 Work 연결의 소유자·제품·내용 hash·실제 revision을 검증한다. 제목·제품 ID·게시 당시 SKU만 확정 근거로 사용하고 모호한 별칭은 자동 확정하지 않는다. `create_upload_preapproval`은 기록을 생성하지 않는 명시적 종료 응답으로 바꾸고 기존 승인 행·게시 사전 승인·취소 기능은 유지한다. 미사용 `photo_flow.ask_publish_approval`/`PublishConsent`와 `drafts.check_publishable`을 제거하고 게시 사전 승인 회귀를 실제 `publish_wiki_draft` 호출로 교체했다. 입력 검사는 공통 함수를 직접 재사용하며, 추출 제안과 Record 렌더링은 `products/infobox.py`의 매핑을 공유한다. 출처 추출만으로 검증된 Record를 만들지 않는다.

직접 작성과 Draft 게시의 안내를 단일화했다. 일반 문서 작업은 Draft가 기본이고 직접 작성은 명시적 호환·이미지 전용 작업이다. 정상적으로 역할이 다른 상세/Diff, 검증/저장 도구는 유지한다. 도구 수는 42개로 유지하며 입력·annotations·파일 메타데이터는 변경하지 않았다. 설명 변경은 `create_wiki_page`, `update_wiki_page`, `extract_product_for_template`, `create_upload_preapproval`, `revoke_upload_preapproval`, `work_update_item` 6개다. 배포 시 ChatGPT metadata Refresh와 새 대화에서 정정된 설명·종료 응답을 확인해야 하며, 이번 작업에서는 실제 호스트를 갱신하지 않았다.

| 검사 | 결과 |
|---|---|
| 활성 backend pytest | 496 passed; upstream AnyIO deprecation 경고 1건 |
| frontend Vitest / Svelte 검사 / 빌드 | 18 passed / 오류·경고 0 / 성공 |
| Mac 실행기·검토 GUI Python / 확장 기능 JS | 37 passed / 36 passed |
| 동시 게시 기존 회귀 반복 | 10회 연속 통과 |
| 원본 보관 manifest | 84개 소스의 기준 내용·현재 checksum 확인 |
| Ruff·format / shell 문법 / git diff --check | 통과 |
| Compose 정적 설정 | .env.example 및 --no-env-resolution으로 통과; 실제 .env는 검사하지 않음 |

기존 backend 419개를 유지하고 77개를 추가해 496개다. 기존 사전 승인 단위 테스트 1개는 실제 MCP 게시 경로의 4개 조건으로 교체했다. frontend는 기존 7개와 신규 11개다. 운영 서버·실제 ChatGPT 연결·Firefox 실제 모델 실행·Docker 볼륨 백업/복원은 수행하지 않았다. 변경 사항은 작업 브랜치의 미커밋 상태이며 main·GitHub·운영 배포는 변경하지 않았다.
