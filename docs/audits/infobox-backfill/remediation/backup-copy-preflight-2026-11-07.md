# Canonical Product ID — 운영 DB 사본 이전 사전 점검 (2026-11-07)

실행 범위: GitHub PR #50 현재 코드 읽기, SFFWiki 연결 `Sffwikibot`의 읽기 전용 API 재검사. 운영 SQLite 직접 접근/복사/교체는 수행하지 않음.

## 검증 결과

| Queue | 제품 | 계획 Wiki revision | 현재 revision | 저장 Record 해시 | 현재 제목 상태 | 복사본 이전 승인 |
|---|---|---:|---:|---|---|---|
| 140 | ASUS ROG STRIX Z890-I GAMING WIFI | 594 | 594 | 일치 | ambiguous | 승인 |
| 175 | Fractal Terra | 817 | 817 | 일치 | ambiguous | 승인 |
| 245 | LIAN LI A3-mATX | 812 | 812 | 일치 | ambiguous | 승인 |
| 246 | LIAN LI A4-H2O | 814 | 814 | 일치 | ambiguous | 승인 |
| 257 | MSI MPG B850I EDGE TI WIFI | 595 | 595 | 일치 | ambiguous | 승인 |
| 261 | NVIDIA RTX A4000 | 821 | 821 | 일치 | ambiguous | 차단: 공식 140W/160W 충돌 |
| 269 | Phanteks T30-120 | 816 | 816 | 일치 | ambiguous | 승인 |

- 위키 revision: **7/7 일치**. `get_wiki_page` 각 1회.
- 저장 Record hash: **7/7 일치**. `check_product_record` 각 1회.
- 제목별 `get_product_draft_status`: **7/7 ambiguous** (마이그레이션 미적용 확인). `ambiguous`는 활성 Draft 수 자체를 뜻하지 않는다.
- SFFWiki API는 원본 SQLite, 백업 파일 경로, 서비스 중지 여부, 복사본 파일에 대한 직접 접근을 제공하지 않는다.
- GitHub PR #50: **open, ready for review, not merged**; 조회 시 head `0645c4dcbaa9339a868b454725f1a2ab60854deb`. 당시 CI run `42351318464` 6개 job 모두 success. 이 문서 커밋 이후 head/CI는 다시 확인해야 한다.
- 작업 중 runbook을 수정하여 복사본 단독 검증과 운영 배포 후 플러그인 조회를 명확히 분리했다.

## 코드 경로 확인

- `identity_migration.migrate_backup_copy`는 원본 SQLite를 읽기 모드로 열고 `sqlite3.Connection.backup`으로 출력 경로에 새 사본을 생성한다. 입력 원본 대신 생성한 사본에 별칭과 신규 Record를 기록하도록 설계했다.
- 선택 큐 `140 175 245 246 257 269`만 `review_status=approved`, `approval_scope=backup_copy_only` 검사를 통과한다. 선택을 생략한 7건 실행은 NVIDIA 후보에서 실패해야 한다.
- 코드가 검증하는 항목: 원본 Record hash, 현재 계획 revision과 검토 자료 revision의 일치, 기존 게시 receipt의 `owner/account_id/wiki_id/submission_id/revision_id`, 예상 밖 제3 ID, 활성 Draft 및 미완료 게시 시도, 구성/출처 범위의 사실 보존.
- 단, 실제 운영 Wiki revision의 실시간 재조회는 Python 마이그레이터 내부에서 수행하지 않는다. 이 문서의 API 읽기는 실행 전 시점 검사이며, 서버에서 복사할 때 재확인해야 한다.

## 복사본 실행 전 차단 조건

1. 운영자의 실제 `owner`, `account_id`, `wiki_id`, SQLite 원본 경로를 확인한다. 이번 연결에서 확인한 소유자 표시명은 `Sffwikibot`이나 DB 값은 운영자가 검증한다.
2. 백업 경로와 출력 경로, 서비스 쓰기 중단 또는 일관된 스냅샷 확보 방법을 확인한다. 원본 전체·WAL 상태를 포함하여 복구 가능성이 입증된 백업을 만든다.
3. 위키 7개 revision과 Record hash 7개 및 미완료 제출/활성 Draft를 새로 재검사한다.
4. 승인 6개만 명시 선택한다. NVIDIA queue 261은 포함하지 않는다.
5. 복사본 생성 후 **원본 Record/영수증/비대상 테이블 내용이 변하지 않았는지**, 원본 대비 신규 canonical Record 6건·마이그레이션 이력 6건·별칭 **7건 증가**(6개 기존 Record ID 및 MSI 과거 게시 ID)했는지 확인한다. 전체 별칭 수가 7이라는 가정은 하지 않는다.
6. `PRAGMA integrity_check`, 7개 기존 Wiki revision/Record provenance, 6개 제품 SKU와 구성 및 source scope, 복사본에서 옛 ID와 제목으로 조회 시 canonical ID가 유일한지 확인한다.
7. 사용 중인 이미지/작업 큐/완료 기록의 별칭 처리 경로는 운영 배포 전 별도 검증한다. 해당 경로의 전체 alias-aware 조회 검증은 현재 runbook에도 미완료로 기록되어 있다.

## 결과 및 허용 범위

- **PASS:** 현재 시점 Wiki revision 7/7; 저장 Record hash 7/7; PR #50의 해당 head 기준 CI 6/6.
- **NOT EXECUTED:** 실제 SQLite 복사본 이전, 복사본 정합성/롤백 검사, 서버 배포, 운영 DB 교체.
- **BLOCKED:** NVIDIA RTX A4000 공식 사양 충돌. 정규 Record 마이그레이션과 위키 전력 자동 수정 금지.
- **운영 DB 변경 0건 / 위키 변경 0건**. GitHub 문서 변경만 수행.
- 복사본 생성 성공 또는 녹색 CI는 운영 이전 승인이 아니다. 운영 적용은 별도 승인과 검증 필요.

참고: [canonical-migration-runbook.md](canonical-migration-runbook.md), [canonical-merged-record-candidates.json](canonical-merged-record-candidates.json), [NVIDIA conflict](nvidia-rtx-a4000-official-power-conflict.md).
