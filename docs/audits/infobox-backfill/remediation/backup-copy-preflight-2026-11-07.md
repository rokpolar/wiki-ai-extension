# Canonical Product ID — 운영 DB 사본 이전 사전 점검 (2026-11-07)

후속 운영 적용 완료: [2026-11-07 운영 결과](production-migration-2026-11-07.md). 아래는 해당 검증/편집 결정 시점의 기록이며, 운영 DB 적용 여부는 후속 보고서를 기준으로 한다. 공개 Wiki 편집·게시는 수행하지 않았다.

후속 검증 완료: [운영 데이터 사본 7건 최종 보고서](backup-copy-validation-2026-11-07.md). 실제 SQLite 사본에서 신규 Record 7건/마이그레이션 원장 7건/별칭 9건 증가, 영수증 437건과 비대상 52개 테이블 보존을 확인했다. 아래의 DB 미접근·사본 미실행 표기는 초기 점검 시점의 이력이며, 운영 원본 교체·배포·Wiki 수정은 후속 작업에서도 실행하지 않았다.

실행 범위: GitHub PR #50 현재 코드 읽기, SFFWiki 연결 `Sffwikibot`의 읽기 전용 API 재검사. 운영 SQLite 직접 접근/복사/교체는 수행하지 않음.

## 검증 결과

| Queue | 제품 | 계획 Wiki revision | 현재 revision | 저장 Record 해시 | 현재 제목 상태 | 복사본 이전 승인 |
|---|---|---:|---:|---|---|---|
| 140 | ASUS ROG STRIX Z890-I GAMING WIFI | 594 | 594 | 일치 | ambiguous | 승인 |
| 175 | Fractal Terra | 817 | 817 | 일치 | ambiguous | 승인 |
| 245 | LIAN LI A3-mATX | 812 | 812 | 일치 | ambiguous | 승인 |
| 246 | LIAN LI A4-H2O | 814 | 814 | 일치 | ambiguous | 승인 |
| 257 | MSI MPG B850I EDGE TI WIFI | 595 | 595 | 일치 | ambiguous | 승인 |
| 261 | NVIDIA RTX A4000 | 821 | 821 | 일치 | ambiguous | 승인: 160 W 편집 기준, 사본 전용 |
| 269 | Phanteks T30-120 | 816 | 816 | 일치 | ambiguous | 승인 |

- 위키 revision: **7/7 일치**. `get_wiki_page` 각 1회.
- 저장 Record hash: **7/7 일치**. `check_product_record` 각 1회.
- 제목별 `get_product_draft_status`: **7/7 ambiguous** (마이그레이션 미적용 확인). `ambiguous`는 활성 Draft 수 자체를 뜻하지 않는다.
- SFFWiki API는 원본 SQLite, 백업 파일 경로, 서비스 중지 여부, 복사본 파일에 대한 직접 접근을 제공하지 않는다.
- GitHub PR #50: **open, ready for review, not merged**; 조회 시 head `0645c4dcbaa9339a868b454725f1a2ab60854deb`. 당시 CI run `42351318464` 6개 job 모두 success. 이 문서 커밋 이후 head/CI는 다시 확인해야 한다.
- 작업 중 runbook을 수정하여 복사본 단독 검증과 운영 배포 후 플러그인 조회를 명확히 분리했다.

## 코드 경로 확인

- `identity_migration.migrate_backup_copy`는 원본 SQLite를 읽기 모드로 열고 `sqlite3.Connection.backup`으로 출력 경로에 새 사본을 생성한다. 입력 원본 대신 생성한 사본에 별칭과 신규 Record를 기록하도록 설계했다.
- 사용자 160 W 편집 결정 이후 7개 큐 `140 175 245 246 257 261 269` 모두 `review_status=approved`, `approval_scope=backup_copy_only` 검사를 통과할 수 있다. 실제 운영 SQLite 사본 실행 성공은 아직 확인되지 않았다.
- 코드가 검증하는 항목: 원본 Record hash, 현재 계획 revision과 검토 자료 revision의 일치, 기존 게시 receipt의 `owner/account_id/wiki_id/submission_id/revision_id`, 예상 밖 제3 ID, 활성 Draft 및 미완료 게시 시도, 구성/출처 범위의 사실 보존.
- 단, 실제 운영 Wiki revision의 실시간 재조회는 Python 마이그레이터 내부에서 수행하지 않는다. 이 문서의 API 읽기는 실행 전 시점 검사이며, 서버에서 복사할 때 재확인해야 한다.

## 복사본 실행 전 차단 조건

1. 운영자의 실제 `owner`, `account_id`, `wiki_id`, SQLite 원본 경로를 확인한다. 이번 연결에서 확인한 소유자 표시명은 `Sffwikibot`이나 DB 값은 운영자가 검증한다.
2. 백업 경로와 출력 경로, 서비스 쓰기 중단 또는 일관된 스냅샷 확보 방법을 확인한다. 원본 전체·WAL 상태를 포함하여 복구 가능성이 입증된 백업을 만든다.
3. 위키 7개 revision과 Record hash 7개 및 미완료 제출/활성 Draft를 새로 재검사한다.
4. 승인된 7개 `140 175 245 246 257 261 269`를 명시 선택한다. NVIDIA는 편집 기준 160W를 채택하되, 공식 140W 자료와 과거 저장 Record 값은 보존한다.
5. 복사본 생성 후 **원본 Record/영수증/비대상 테이블 내용이 변하지 않았는지**, 원본 대비 신규 canonical Record 7건·마이그레이션 이력 7건·별칭 **9건 증가**(7개 기존 Record ID 및 MSI/NVIDIA 과거 게시 ID 각 1개)했는지 확인한다. 전체 별칭 수가 7이라는 가정은 하지 않는다.
6. `PRAGMA integrity_check`, 7개 기존 Wiki revision/Record provenance, 7개 제품 SKU와 구성 및 source scope, 복사본에서 옛 ID와 제목으로 조회 시 canonical ID가 유일한지 확인한다.
7. 사용 중인 이미지/작업 큐/완료 기록의 별칭 처리 경로는 운영 배포 전 별도 검증한다. 해당 경로의 전체 alias-aware 조회 검증은 현재 runbook에도 미완료로 기록되어 있다.

## 2026-11-07 편집 결정 이후 추가 사항

- 이전 사전 점검은 6건 승인/RTX A4000 보류 기준으로 수행되었다. 이후 사용자가 NVIDIA RTX A4000의 `board_power` 표기값을 160 W로 명시 결정했다.
- 병합 후보와 정규 ID 계획에 7건 `approved` / `backup_copy_only`로 반영했다. 새 Canonical Record는 160 W지만, 기존 Record 140 W와 NVIDIA 공식 140 W 문서는 출처 이력에 보존한다.
- 현재 `get_product_draft_status`의 `ambiguous` 결과는 운영 DB가 아직 변경되지 않았기 때문이다. 최신 GitHub 커밋의 CI와 사본 이전은 Codex에서 재검증해야 한다.

## 결과 및 허용 범위

- **PASS:** 현재 시점 Wiki revision 7/7; 저장 Record hash 7/7; PR #50의 해당 head 기준 CI 6/6.
- **NOT EXECUTED:** 실제 SQLite 복사본 이전, 복사본 정합성/롤백 검사, 서버 배포, 운영 DB 교체.
- **DOCUMENTED SOURCE DISCREPANCY:** NVIDIA RTX A4000 공식 자료 140W/160W 차이는 남지만, 사용자가 160W 편집 기준을 선택해 복사본 이전에는 포함한다. 실제 Wiki 편집은 미승인이다.
- **운영 DB 변경 0건 / 위키 변경 0건**. GitHub 문서 변경만 수행.
- 복사본 생성 성공 또는 녹색 CI는 운영 이전 승인이 아니다. 운영 적용은 별도 승인과 검증 필요.

참고: [canonical-migration-runbook.md](canonical-migration-runbook.md), [canonical-merged-record-candidates.json](canonical-merged-record-candidates.json), [NVIDIA conflict](nvidia-rtx-a4000-official-power-conflict.md).
