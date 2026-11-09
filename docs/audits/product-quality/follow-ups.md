# 후속 작업 — 실행·운영 변경 승인 아님

| 대상 | 상태 | 다음 확인 / 현재 근거 |
|---|---|---|
| FormD T1 V2.1, `case:formd:t1-v2-1` | ORPHAN_RECORD_REVIEW_REQUIRED | Wiki149 삭제/log519. [이전 읽기 전용 관찰](../infobox-backfill/remediation/post-deletion-evidence-2026-11-09.json)에서 Record/이력 존재. 이번 단계는 운영 DB에 접근하지 않았으며 삭제·재게시·관계 변경을 승인하지 않음. 별도 보존/표시 정책 검토. 제품312개에는 미포함 |
| NVIDIA RTX PRO 5000 Blackwell 48GB, page136/rev832 | RECORD_SAVE_REVIEW_REQUIRED | Wiki 구조 유효성과 별도 Record 저장을 구분. embedded/known/Canonical 연결 미확인. 현재 운영 존재/lookup도 이번에 미확인. Web에서 정확한 모델·48GB 범위와 Issue #58 출처/편집 결정 이력을 읽고, Record가 필요한지는 별도 결정 |
| 기존 Canonical7건/alias9개 | APPLIED_HISTORICAL_EVIDENCE_ONLY | PR #53 완료 결과와 계획은 일치. 재이전·신규 ID 발급 없음. 현재 운영 title/ID lookup 재확인은 별도 범위. 옛 ambiguous 표식을 현재 장애로 다시 만들지 않음 |
| Intel Core i5-12400F | HISTORICAL_DRIFT_EXPLAINED_IMAGE_ONLY | 영수증386과 Wiki snapshot393을 보존. 후속 조회가 필요해도 영수증 revision 덮어쓰기 금지 |
| embedded-only6개 | LEDGER_LINK_NOT_VERIFIED | CORSAIR SF750/SF850/SF1000 ATX3.1, Noctua NH-L9i-17xx, Thermalright AXP90-X36/AXP90-X47 FULL. 기존 ID를 그대로 유지하고 별도 원장 연결은 확인 전 미검증 |
| 전체 제품312개 | CHAT_WEB_REVIEW_PENDING | 실제 품질 검증0개. 배치9개에서 사양 정확성·출처 locator/claim/SKU 범위·revision·호환 조건·본문 일치·이미지 모델/권리/품질 검토 |
| 테스트16개와 삭제10개 | EXCLUDED_FROM_PRODUCT_AUDIT | 기존 감사·삭제 증거는 유지. 테스트 유지 정책과 삭제 이력은 별도이며 재생성/Backfill 금지 |

완료된 이전/게시/삭제 이력을 현재 실행 완료로 재계산하지 않는다. 위 상태는 운영 변경 명령이 아니며, 이 파일을 읽었다는 이유로 Write/Deploy/Restore 권한이 생기지 않는다. 실제 새 문제가 확인되면 page ID/revision과 근거·질문을 결과에 남기고 사용자 범위를 확인한다.
