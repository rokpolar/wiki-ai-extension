# NVIDIA RTX A4000 — 160 W 편집 기준 확정 및 공식 자료 차이 이력

후속 운영 적용 완료: [2026-11-07 운영 결과](production-migration-2026-11-07.md). 아래는 해당 검증/편집 결정 시점의 기록이며, 운영 DB 적용 여부는 후속 보고서를 기준으로 한다. 공개 Wiki 편집·게시는 수행하지 않았다.

- 확인·편집 결정일: 2026-11-07
- 적용 대상: queue 261, 위키 문서 `NVIDIA RTX A4000 D6 16GB` (재검사 당시 revision 821).
- Canonical Product ID: `gpu:nvidia:rtxa4000`
- 현재 편집 기준: **`board_power = 160 W`**
- 승인 범위: **격리된 SQLite 백업 복사본 마이그레이션에 한정 (`approved` / `backup_copy_only`)**
- 운영 DB 변경·게시·위키 자동 수정: 승인하지 않음.

## 공식 데이터 원문

| 출처 | Total Board Power | 링크 |
|---|---:|---|
| NVIDIA 공식 제품 페이지 | 140 W | https://www.nvidia.com/en-us/products/workstations/rtx-a4000/ |
| NVIDIA 공식 gtcs21 PDF (©2022 MAY22) | 140 W | https://www.nvidia.com/content/dam/en-zz/Solutions/gtcs21/rtx-a4000/nvidia-rtx-a4000-datasheet.pdf |
| NVIDIA 공식 products/workstations PDF (©2022 MAY22) | **160 W** | https://www.nvidia.com/content/dam/en-zz/Solutions/products/workstations/nvidia-rtx-a4000-datasheet.pdf |

기존 검토에서 두 PDF의 첫 페이지를 화면 대조하여 차이를 확인했다. 두 공식 PDF가 서로 다른 수치를 제공한다는 사실은 **변경되지 않았다**. 정확한 하드웨어 revision/정오표 원인은 입증되지 않았으며, 160 W 선택을 *NVIDIA가 140 W를 철회했다는 근거*로 취급하지 않는다.

## 결정과 변경 전·후

1. 2026-11-07 최초 감사에서 140 W/160 W 간 공식 출처 충돌을 발견하여 board_power를 제외하고 `blocked_official_source_conflict`로 보류했다.
2. 같은 날 사용자가 **SFFWiki 기준값을 160 W로 확정**하도록 명시적으로 지시했다. 이는 출처 간 불일치가 해결됐다는 주장과 구분되는 편집 결정이다.
3. 새 병합 후보의 `merged_record.fields.board_power`에 `160 W`를 넣고, 정규 모델 `RTX A4000`에 적용되는 NVIDIA 공식 products/workstations PDF source ID를 연결했다. 기존 live Wiki도 160 W이므로 위키 편집은 불필요하다.
4. 140 W 공식 자료 및 기존 저장 Record의 140 W를 삭제하거나 160 W로 덮어쓰지 않는다. Canonical Record의 `sources`에 양쪽 공식 URL을 유지하고, `unmapped_facts.board_power_official_document_discrepancy`에 경쟁 수치와 편집 결정을 적는다. 검토 후보의 `source_conflict_review`에는 양쪽 원문 값을 유지한다.
5. 원본 Legacy Record의 원문 `record_json`은 실제 사본 마이그레이션 시 `product_identity_migrations.original_record_json`으로 보관한다. 게시 영수증은 수정하지 않는다.
6. `approved_field_overrides.board_power`에 140 W → 160 W 병합 사유와 근거를 남긴다. 마이그레이터의 사실 보존 검사 및 정규화 검증은 그대로 유지한다.

## 스키마 표현 방식

현재 `normalize_record`는 `severity=optional`인 `source_conflicts`의 대상 필드를 인포박스 확정값에서 제거한다. 따라서 **160 W를 실제 확정 필드로 사용하려면** 해당 충돌을 활성 `source_conflicts` 필드에 동시에 두면 안 된다.

이에 따라 신규 Canonical Record에는 `source_conflicts=[]`를 사용하되, 공식 자료 간 차이를 기록/출처/원본 스냅샷에 **역사적 근거로 보존**한다. 이는 제조사 자료 간 불일치를 숨기거나 삭제하라는 의미가 아니다.

## 남은 단계

후속 [실제 사본 검증](backup-copy-validation-2026-11-07.md)에서 아래의 조회/사본 검사 단계를 완료했다. Canonical 160W, Legacy 및 원본 스냅샷 140W, 양쪽 공식 출처와 과거 메모를 확인했다. 운영 적용과 Wiki 게시는 실행하지 않았다.

- 최신 Wiki revision, legacy Record hash, 게시 receipt, owner/account/wiki 범위를 서버에서 재확인한다.
- queue 261을 포함한 **7건 전체**의 SQLite 백업 사본 이전을 검증한다.
- 사본에서 canonical `board_power=160 W`, 원본 저장 Record `140 W`, 양쪽 출처, 7건 계보와 게시 영수증 보존을 확인한다.
- 위키 수정·운영 배포·원본 DB 교체 및 PR 병합은 별도 승인 전 수행하지 않는다.

이 문서는 140 W와 160 W의 **출처 충돌 발견 이력**을 보존하면서 SFFWiki의 **160 W 편집 기준 선택**을 기록한다.
