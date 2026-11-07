# PR #50 — 운영 SQLite 사본 7건 최종 검증 (2026-11-07)

후속 운영 적용 완료: [2026-11-07 운영 결과](production-migration-2026-11-07.md). 아래는 해당 검증/편집 결정 시점의 기록이며, 운영 DB 적용 여부는 후속 보고서를 기준으로 한다. 공개 Wiki 편집·게시는 수행하지 않았다.

검증 코드: `4d603603fd1d490ac1203d3c5348965f339c700b`. 최초 확인한 GitHub HEAD는 `04257091dc596315880473e6d684e16d3667cb1c`였다. 작업 브랜치는 `feat/canonical-product-id-alias-migration`, PR 대상은 `docs/infobox-remediation-2026-11`이다.

판정: 운영 데이터 사본 검증 PASS. 운영 적용은 BLOCKED(별도 승인 및 전체 DB 쓰기 중단 필요). 운영 DB 교체·서버 배포·Wiki 게시·PR 병합은 NOT EXECUTED.

이전 [사전 점검](backup-copy-preflight-2026-11-07.md)의 운영 SQLite 미접근/사본 미실행 상태는 이 보고서로 갱신한다. 이전 시점의 감사 기록은 보존한다. 공개용 수치와 검증 범위는 [검증 결과 JSON](backup-copy-validation-2026-11-07.json)에 있다. 최신 PR HEAD와 CI의 최종 판정은 [PR #50](https://github.com/rokpolar/wiki-ai-extension/pull/50)의 최종 검증 댓글과 Checks를 기준으로 한다.

## A. 코드와 테스트

| 검사 | 결과 | 근거 |
|---|---|---|
| 기존 백엔드 전체 테스트 | PASS | 변경 전 1540 passed, 1 skipped |
| 수정 후 백엔드 전체 테스트 | PASS | 1559 passed, 1 skipped, 51.98초 |
| 마이그레이션 회귀 테스트 | PASS | 43 passed (기존 24개에서 19개 증가) |
| Ruff lint/format, Product projection 검사 | PASS | 전부 통과 |
| 최초 HEAD의 GitHub CI | FAIL | run 42357368978, backend의 Ruff 형식 검사 실패. 다른 5개 job은 성공 |
| 최초 CI 실패 수정 | PASS | 테스트 파일 형식 수정. 검사나 승인 조건을 완화하지 않음 |
| 수정 코드 `4d60360`의 GitHub CI | PASS | [run 42364162860](https://github.com/rokpolar/wiki-ai-extension/actions/runs/42364162860), 6개 job 전부 성공. 이후 문서 커밋의 최종 HEAD CI는 PR 최종 댓글에서 확인 |
| PDF 선택 의존성 테스트 1건 | NOT EXECUTED | 로컬 `reportlab`/`pdfplumber` 미설치에 따른 기존 `importorskip`; 마이그레이션 테스트는 생략 없음 |

수정 사항:

1. 실제 ASUS 저장 Record의 `memory_slots={value: 2, source_ids: [s1]}`에는 단위가 없었다. 정규화가 `unit=슬롯`을 추가하면서 실제 사본 이전이 `unreviewed_fact_change`로 중단됐다. 동일한 수량·공식 출처와 단위 추가를 후보의 명시적 검토 근거로 기록했다. 해당 승인 근거를 제거하면 여전히 실패한다.
2. 양쪽 게시 원장(`document_publications`, `publications`/`publication_products`)에서 더 최신 revision/게시 이력, 다른 계정·위키·제목, 제3 ID를 차단한다.
3. Product 링크가 없는 같은 제목의 활성 Draft도 차단한다. 같은 Wiki 제목의 다른 계정 미완료 제출, 제품 쓰기 잠금, 만료됐지만 결과가 확정되지 않은 제품 제출도 차단한다.
4. 재실행 시 별칭 집합과 제목, 마이그레이션 메타데이터, 원본/신규 Record 스냅샷을 재검사한다. 별칭 누락이나 이력 변조를 성공으로 처리하지 않는다.
5. SQLite Backup API를 64페이지씩 실행하고 BUSY/LOCKED에서 중단하며 10초 제한을 적용한다. 실제 연결을 닫고, 실패 시 신규 출력의 WAL/SHM/journal/초기화 잠금 파일까지 정리한다. 기존 출력 보조 파일은 덮어쓰지 않는다.
6. NVIDIA의 기존 이미지 작업은 과거 게시 ID에 묶여 Canonical ID 조회를 거부했다. owner/account/wiki 검사는 유지하면서 별칭으로 비교하고, 작업과 신규 후보의 기존 ID 결합을 유지한다. Work 큐의 ID 비교/저장 진행도 별칭을 해석하며 중복 작업은 검토 오류로 차단한다. 기존 완료 기록은 재작성하지 않는다.

## B. 실제 운영 데이터 사본

- SSH로 실제 운영 DB 접근 PASS. 원본은 호스트 `/var/lib/docker/volumes/wiki_ai_extension_plugin_data/_data/plugin.sqlite3`, 컨테이너 내부 `/data/plugin/plugin.sqlite3`이다.
- owner는 `Sffwikibot`. 7건 원본 Record와 게시 영수증에서 account_id/wiki_id의 유일한 동일 범위를 확인했다. 전체 계정 식별자는 비공개 검증 로그에만 보관한다.
- 원본 크기 15,556,608 bytes, journal mode `wal`, 당시 WAL 0 bytes, SHM 32,768 bytes. 원본에서 checkpoint, schema 초기화, journal 변경, 쓰기 SQL을 실행하지 않았다.
- 서버의 SQLite Backup API로 접근 권한 0700인 임시 디렉터리에 일관된 사본을 만들었다. 원본 연결은 `mode=ro`/`query_only=ON`, 64페이지 단위, BUSY/LOCKED 즉시 중단 및 5초 제한. 생성·무결성 검사·원본 해시 재확인까지 0.122초였다.
- 백업 전후 원본 DB와 WAL의 SHA-256이 같았다. 검증 후에도 원본 DB SHA-256은 같고 WAL은 0 bytes였다. SHM은 잠금 메타데이터이므로 데이터 불변성 해시 비교 대상에서 제외했다.
- 백업 사본을 로컬의 별도 0700 임시 디렉터리로 전송하고 SHA-256을 대조했다. DB 파일은 0600이며 Git 작업 디렉터리 밖에 있다. 인증정보나 DB 파일을 GitHub에 올리지 않았다.
- 마이그레이션 CLI는 운영 파일 대신 이 고정된 원본 사본을 `--source`로 사용했다. 출력은 기존에 없는 다른 파일이며 `--queue-indices 140 175 245 246 257 261 269`를 명시했다.
- 사본 조회 과정의 `PLUGIN_DB_PATH`는 출력 사본만 가리켰다. 외부 HTTP를 차단한 격리 환경에서 제목·ID·게시 이력·이미지 작업을 조회했다.

| Queue | 제품 / Canonical Product ID | revision | 결과 | SKU / 구성 |
|---|---|---:|---|---:|
| 140 | ASUS Z890-I / `motherboard:asus:rogstrixz890igamingwifi` | 594 | PASS | 0 / 0 |
| 175 | Fractal Terra / `case:fractaldesign:terra` | 817 | PASS | 3 / 5 |
| 245 | LIAN LI A3-mATX / `case:lianli:a3matx` | 812 | PASS | 2 / 3 |
| 246 | LIAN LI A4-H2O / `case:lianli:a4h2o` | 814 | PASS | 6 / 2 |
| 257 | MSI MPG B850I / `motherboard:msi:mpgb850iedgetiwifi` | 595 | PASS | 0 / 0 |
| 261 | NVIDIA RTX A4000 / `gpu:nvidia:rtxa4000` | 821 | PASS | 0 / 0 |
| 269 | Phanteks T30-120 / `fan:phanteks:t30120` | 816 | PASS | 2 / 3 |

구성/SKU 수는 승인 후보의 개수이며 새로 하드웨어 revision을 추정한 것이 아니다. Terra의 전체 Spine 근거와 별칭 검토 메타데이터도 기존 후보 문서에 유지한다.

| 데이터 검사 | 원본 사본 → 이전 사본 | 결과 |
|---|---|---|
| Product Record | 29 → 36, 신규 7건 | PASS |
| 기존 Record 행 | 기존 29개 전체 그대로, 대상 Legacy 7개 원문 동일 | PASS |
| 마이그레이션 원장 | 테이블 없음 → 7건 | PASS |
| Product ID 별칭 | 테이블 없음 → 9건 | PASS |
| Record history | 40 → 47, 기존 40개 그대로, Canonical 7개 추가 | PASS |
| 기존 게시 영수증 | 437 → 437, ID/revision/전체 행 동일 | PASS |
| 비대상 테이블 | 52개 전체 행 동일 (이미지·작업·완료 이력 포함) | PASS |
| 제목 / Legacy ID / Canonical ID 조회 | 제목 7개, 별도 Legacy ID 9개 모두 Canonical 한 개로 해석 | PASS |
| 기존 이미지 작업 조회 | 해당 작업이 있는 5개 제품 전부 Canonical ID로 접근. 원본 ID와 작업 ID 보존 | PASS |
| 실제 대상의 큐/완료/Draft 링크 | 각각 0건. 큐별칭/중복 차단은 별도 fixture로 검증 | PASS |
| 사본 재실행 | `already=true` 7건, 모든 테이블 행 동일, 추가 생성 0 | PASS |
| SQLite `integrity_check` | `ok` | PASS |
| 원본 사본 | 파일 SHA-256 동일 | PASS |

대상에 연결된 이미지 후보 3개도 보존됐다. 사실 보존 검사는 실제 원본 Record와 검토된 Wiki 투영 양쪽을 기준으로 SKU 세부값, 구성 조건/수치, revisions, aliases, sources와 applies_to, 미정규 사실을 검사했다.

NVIDIA Canonical Record는 `board_power=160 W`이고, 선택 필드의 source ID는 공식 products/workstations PDF를 가리킨다. Legacy Record와 `product_identity_migrations.original_record_json`은 `140 W` 그대로다. 공식 140W 자료, 140W/160W 차이 메모, 과거 Wiki 관리 메모와 검토 근거를 보존했다. 제조사 자료 차이가 해결됐다는 뜻은 아니다.

검증 전후 운영의 7개 Record 해시, 최신 게시 영수증, 공개 Wiki revision을 다시 조회해 모두 동일함을 확인했다. 활성 Draft/미확정 게시/대상 이미지 잠금은 0이다. 운영 DB에는 별칭을 넣지 않았으므로 운영 제목 조회의 `ambiguous`는 정상적으로 남는다.

## C. 운영 안정성과 롤백

| 검사 | 결과 | 결론 |
|---|---|---|
| 사본 실패 시 원본 보존 | PASS | 실제 첫 실패 후 원본 불변, 수정 후 성공. fixture에서 연결 닫힘·출력 보조 파일 정리 검증 |
| WAL과 동시 쓰기 | PASS | WAL의 커밋된 값만 복사하고 미커밋 쓰기를 제외하는 fixture 통과. rollback journal의 배타 잠금과 제한 시간 초과는 중단 |
| 데이터 손실 검사 | PASS | 실제 사본에서 기존 행 삭제/변경 0, 전체 원본 스냅샷 보존 |
| 구 코드 + 새 DB의 기능 호환성 | FAIL | 배포 코드 `5cc00b384bc7`의 조회 파일 해시 확인 후 격리 실행. SQLite 오류는 없지만 7개 제목 모두 `ambiguous` |
| 오프라인 복구 리허설 | PASS | 고정 원본 사본에서 복구용 DB 재생성, 구 코드로 조회. 원본 54개 테이블 전체 행과 무결성 동일 |
| 운영 연결 종료·DB 교체·서비스 복구 | NOT EXECUTED | 승인 범위 밖. 실제 프로세스 중단/재시작 리허설은 하지 않음 |
| 무중단 파일 교체 | BLOCKED | 기존 SQLite 연결과 WAL/SHM이 남아 있는 상태에서 경로만 바꾸면 안 됨 |

동일 볼륨을 공유하는 컨테이너는 `ai_extension_plugin`, `ai_extension_api`, `ai_extension_source_worker`다. 새 코드와 새 DB는 같은 유지보수 시간에 적용해야 한다. 운영 적용 시 이 세 프로세스와 추가 DB 사용자를 확인하고 모든 쓰기를 중단해야 한다. 오늘 만든 사본은 검증 산출물이며, 이후 발생한 운영 쓰기를 담는 배포용 사본이 아니다.

복구 절차와 사후 검사는 [Runbook의 운영 교체·롤백 절차](canonical-migration-runbook.md#운영-교체와-롤백--별도-승인-후-실행)에 있다. 쓰기를 다시 연 뒤에는 오래된 백업을 그대로 덮어쓰면 신규 데이터가 사라진다. 이 경우 자동 복구를 중단하고 새 사건 사본을 보존한 뒤 추가 쓰기를 대조해야 한다.

## D. 최종 적용 조건

- PR 병합 판단: 로컬 코드/실제 사본 검증 PASS. 이 문서를 포함한 최종 PR HEAD의 모든 GitHub Actions 성공을 확인한 뒤 판단한다. 결과는 PR 최종 검증 댓글에 기록한다. 자동 병합은 하지 않는다.
- 운영 배포: BLOCKED. 운영자의 별도 승인과 짧은 유지보수 시간이 필요하다. 배포 직전에 모든 DB 쓰기를 중단하고 새 원본 사본을 생성해 동일한 7건 검사와 최신 Wiki revision 검사를 다시 해야 한다.
- 운영 DB 교체, 서버 배포/재시작, 공개 Wiki 편집/게시, 이미지 업로드, PR 병합: NOT EXECUTED.
- PostgreSQL 전환과 원본 게시/제품 이력 삭제: 이번 범위에 포함하지 않으며 수행하지 않았다.
