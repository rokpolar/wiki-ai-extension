# SFFWiki 제품 품질 전수조사 — Phase 2

목적: ChatGPT Web이 제품별 식별·사양·출처·SKU·이미지 품질을 30–40개씩 조사하고 GitHub에 상태와 결과를 보존할 수 있는 기반을 만든다. 현재 단계는 `AUDIT_PREPARATION + GITHUB_ONLY`다. 실제 품질 검증 완료는 **0/312**이며 인포박스 투영 유효성과 별도다.

현재 체크포인트: 저장소 근거를 기반으로 312개 제품의 [정적 인벤토리](inventory.json)와 [Product ID 보고서](identity-integrity-report.md)를 생성했다. 큐·배치·결과 스키마·체크포인트 CLI와 검증은 다음 구현 단계에서 추가한다. 준비 단계 완료로 보고하지 않는다.

근거: [PR #53](https://github.com/rokpolar/wiki-ai-extension/pull/53) Canonical7건 운영 이전, [PR #57](https://github.com/rokpolar/wiki-ai-extension/pull/57) 게시3건, [PR #61](https://github.com/rokpolar/wiki-ai-extension/pull/61) 삭제 후 대조. [Issue #58](https://github.com/rokpolar/wiki-ai-extension/issues/58)는 NVIDIA 과거 이동/출처 검토, [Issue #60](https://github.com/rokpolar/wiki-ai-extension/issues/60)은 삭제10개 완료 기록, [Issue #62](https://github.com/rokpolar/wiki-ai-extension/issues/62)는 이번 작업의 진행 허브다. 과거7개 이전은 재실행하지 않는다.

이 단계에서는 Wiki/DB/Record/Draft/이미지/영수증/alias를 변경하지 않고, 제조사 사실을 확정하거나 ID를 생성하지 않는다. 배포·재시작·main 직접 커밋·자동 병합도 수행하지 않는다. 모든 준비 자료와 체크포인트는 작업 브랜치의 커밋으로 인계한다.
