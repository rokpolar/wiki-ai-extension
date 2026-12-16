# 2. 다음에 진행할 내용

> 최종 정리: 2026-12-16  
> 현재 상태에서 바로 착수할 구체적 실행 항목만 관리합니다. 완료된 항목은 [01-done.md](01-done.md)로 옮깁니다.

---

## 1. 운영 최종 수동 확인 (사용자 웹 콘솔 작업)
- [ ] **ChatGPT 웹 플러그인 UI 메타데이터 새로고침 및 대화 1회 확인**
  - 서버 `ai_extension_plugin`의 최신 13개 MCP 도구(`generate_3d_model`, `register_3d_model`) 노출 및 `studio_renderer` + `gltfpack` + R2 라이브 E2E 검증은 완료됨
  - ChatGPT 웹 설정 화면에서 커넥터/플러그인 메타데이터 새로고침 버튼 클릭 후 실제 채팅에서 1회 호출 확인

## 2. 지속적 에셋 확충 · 실측 보정 (선택 · 운영 중 반복)
- [ ] **추가 신규 케이스·부품 실물 GLB 확충**
  - 신규 모델 추가 시 `scripts/normalize-datum.mjs --audit` 통과 → `node scripts/render-previews.mjs` 프리뷰 생성 → `node scripts/sync-models.mjs --execute --release v7`(순차 버전)으로 배포
- [ ] **NCASE M2 브래킷 실물 치수 보정 (실측 데이터 확보 시)**
  - 현재 공식 스펙 기반 독립 SFX/ATX 브래킷 및 다단 레일 소켓 반영 완료; 실물 캘리퍼스 실측 확보 시 `scripts/build-m2-round.mjs` 미세 치수 갱신
- [ ] **브라우저 실화면 시각 점검 (선택)**
  - `releases/v6` 기준 LP-P8 강화유리 반사 톤·4종 케이스 AIO/공랭 조합·접이식 사이드바 동작을 실제 브라우저에서 1회 최종 확인
