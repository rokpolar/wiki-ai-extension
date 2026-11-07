# Canonical Product ID 운영 적용 결과 — 2026-11-07

판정: PASS. 별도 운영 승인에 따라 main 통합, 운영 코드 배포, SQLite 교체 및 세 서비스 재시작을 완료했다. 공개 Wiki 편집·게시와 이미지 업로드는 0건이다.

- PR #50 → remediation 병합: `ba137126a9698c8286fb9f38f63a29e05ae8d8b9`.
- PR #53 → main 병합 및 실제 배포: `f2ffdde9d1bd7d54168411fafbeb90735f137a30`.
- 운영 버전: `0.18.0`. API와 MCP의 readiness 모두 배포 커밋과 일치.
- 최종 확인: 2026-11-07 22:13:50 KST. 실제 수치: [운영 결과 JSON](production-migration-2026-11-07.json).
- 코드/사본 검증: 전체 백엔드 1559 passed, 1 skipped(선택 PDF 의존성), 마이그레이션 회귀 43 passed.
- 배포 코드 [main CI 42371965414](https://github.com/rokpolar/wiki-ai-extension/actions/runs/42371965414): 6개 job 모두 성공.

## 실제 실행과 보존

임시 Nginx 유지보수 응답은 AI 앱의 15개 프록시 경로에만 적용했다. 설정을 별도 복사본에서 문법 검사하고 Compose dry-run을 통과한 뒤, 실제 503 응답이 안정적으로 확인될 때까지 기다렸다. Wiki API 읽기는 유지했다.

동일 SQLite 볼륨을 사용하는 `ai_extension_api`, `ai_extension_plugin`, `ai_extension_source_worker`를 중단하고 장치·inode 기준으로 DB 연결이 없음을 확인했다. 그 시점의 SQLite Backup API 사본을 새로 생성했다. 이전 검증 사본을 운영에 설치하지 않았다.

새 원본 사본에서 7건을 단일 트랜잭션으로 이전했다. 모든 기존 행과 새 Record/별칭/이력, SKU·구성·출처·scope·NVIDIA 근거를 검증한 뒤 WAL에 의존하지 않는 설치 이미지를 만들고 56개 테이블 전체 행이 동일함을 확인했다. 존재하던 main/WAL/SHM 파일은 비공개 복구 세트로 보존하고, 기존 보조 파일을 새 main에 붙이지 않았다. 새 코드와 DB가 준비된 상태에서 서비스를 재개했다. 현재 journal mode는 `wal`이다.

| 검사 | 결과 | 관측값 |
|---|---|---|
| Product Record | PASS | 29 → 36, Canonical 7건 추가. 기존 29개 행 보존 |
| Record history | PASS | 40 → 47, 기존 40개 보존 |
| Product ID 별칭 | PASS | 0 → 9 (증가량 +9) |
| 마이그레이션 원장 | PASS | 0 → 7, 원본 Record JSON 스냅샷 포함 |
| 기존 게시 영수증 | PASS | 437 → 437, 원본 ID/revision/행 보존 |
| 비대상 테이블 | PASS | 설치 시 52개 테이블의 모든 행 동일 |
| 기존 이미지 작업 | PASS | 5건 Canonical ID 조회, 기존 작업/제품 ID 보존 |
| SQLite 무결성 | PASS | `integrity_check=ok`, foreign key 오류 없음 |
| API/MCP | PASS | 두 readiness 모두 ready, `0.18.0 / f2ffdde9…` |
| source worker | PASS | pong 응답, `sources` 큐 구독 확인 |
| 임시 프록시 설정 | PASS | 변경한 3개 파일 모두 원래 SHA-256과 동일 |
| 공개 경로 | PASS | AI readiness/OAuth discovery/Wiki API 200, 인증 없는 MCP 401 |

## 제품별 운영 조회

실행 중인 MCP 컨테이너의 실제 코드와 운영 DB로 제목 및 모든 Legacy/Canonical ID를 조회했다. 7개 모두 Canonical ID 하나로 해결되며 `ambiguous`가 아니다.

| Queue | Canonical Product ID | Wiki revision | 결과 |
|---|---|---:|---|
| 140 | `motherboard:asus:rogstrixz890igamingwifi` | 594 | PASS |
| 175 | `case:fractaldesign:terra` | 817 | PASS |
| 245 | `case:lianli:a3matx` | 812 | PASS |
| 246 | `case:lianli:a4h2o` | 814 | PASS |
| 257 | `motherboard:msi:mpgb850iedgetiwifi` | 595 | PASS |
| 261 | `gpu:nvidia:rtxa4000` | 821 | PASS |
| 269 | `fan:phanteks:t30120` | 816 | PASS |

새 Canonical Record를 게시한 것은 아니므로 조회 state는 7건 모두 `record_saved`다. 기존 Wiki와 게시 영수증을 새로 게시했다고 보고하지 않는다. 전환 전후 공개 Wiki revision은 위 표와 같았다.

NVIDIA Canonical Record와 실제 정규화 결과는 `board_power=160 W`다. 기존 Legacy Record와 원본 스냅샷의 `140 W`, 공식 products/workstations PDF의 160W 근거, 공식 제품 페이지/gtcs21 PDF의 140W 근거, 자료 차이 메모와 과거 Wiki 관리 메모를 보존했다. 제조사 자료 차이가 해결됐다는 뜻은 아니다.

## 초기 오류와 복구 기록

1. 첫 유지보수 시도는 Nginx 재로드 반영 전 503 확인이 실패해 중단됐다. DB 교체·서비스 중단 전에 프록시 설정을 원복했고, 재로드 후 실제 응답의 수렴을 기다리도록 조정했다.
2. 다음 시도는 사본 이전 후 검증 컨테이너의 Python 모듈 경로 오류로 중단됐다. 운영 DB를 교체하지 않고 기존 서비스를 복구했다. `PYTHONPATH`를 명시한 뒤 보관 사본의 모든 검사와 설치 이미지 생성을 먼저 통과시켰다.
3. 최종 실행에서 DB와 코드 적용 및 운영 데이터 검증은 통과했다. source worker 기동 직후 첫 ping은 무응답이었으나 ready 이후 재검사에서 pong과 sources 큐 구독을 확인했다. 공개 요청을 재개한 이후였으므로 새 DB를 유지했고 이전 백업으로 덮어쓰지 않았다.

이전 실패 결과와 worker 초기 검사 결과는 별도 파일로 보존했다. 성공 조건이나 copy-only 승인 검사를 완화하지 않았다. 최종 결과 파일은 후속 서비스 검증을 포함한 PASS다.

## 복구 자료와 후속 운영

- 원본 DB 경로: `/var/lib/docker/volumes/wiki_ai_extension_plugin_data/_data/plugin.sqlite3`.
- 실제 복구 세트: `/var/backups/sffwiki/canonical-product-id/20261107-f2ffdde9d1bd-final-1794056550`.
- 이 디렉터리(0700)에 frozen 원본 사본, 기존 물리 DB 세트, 설치/검증 결과 및 초기 오류 기록을 보존했다. Backup API 사본과 검증 보고서는 0600이며 기존 물리 DB 세트는 원래 파일 속성을 보존한다. 기존 release `wiki_ai_extension_release_3cb572fc5e2c`도 유지한다.
- 계정 범위는 실제 owner/account/wiki와 공개 Wiki 사용자 ID를 대조했다. 전체 계정 식별자, 환경 파일, 인증정보, DB 파일 및 원본 데이터 전체는 GitHub에 올리지 않았다.
- 서비스는 이미 재개됐다. 향후 장애 시 새 쓰기를 먼저 보존·대조해야 하며, 이 백업으로 즉시 덮어쓰면 안 된다. [운영 교체/롤백 Runbook](canonical-migration-runbook.md#운영-교체와-롤백--별도-승인-후-실행)을 따른다.
- Wiki 편집·게시, 이미지 업로드, PostgreSQL 전환 및 기존 게시/제품 이력 삭제: NOT EXECUTED.

이 보고서 이후 문서 전용 커밋은 운영 코드 배포 SHA를 바꾸지 않는다. 실제 실행 중인 코드 SHA는 위의 `f2ffdde9…`다.
