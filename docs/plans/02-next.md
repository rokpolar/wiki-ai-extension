# 2. 다음에 진행할 내용

> 최종 정리: 2026-12-18  
> 현재 상태에서 바로 착수할 구체적 실행 항목만 관리합니다. 완료된 항목은 [01-done.md](01-done.md)로 옮깁니다.

---

## 1. 운영 마무리 · 배포 브랜치 정리
- [ ] **`feat/v2-wiki-plugin` 원격 푸시, 운영 반영 및 `main` PR 병합**
  - Build Studio 전체 아키텍처·OOP 리팩토링, OpenAPI 계약 검증, 법적 고지 모달 및 `gpt-6.2-sol` 교차 리뷰 수정 사항까지 `feat/v2-wiki-plugin` 로컬에 커밋 완료 — `git push origin feat/v2-wiki-plugin` 후 `main` PR 생성
  - 운영 서버에서 Build Studio(`npm ci && npm run build` 후 `studio_api` / `studio_renderer` 재빌드 교체) 및 `wiki-ai-extension` 메인 서비스(`ai_extension_api` / `ai_extension_plugin`, 최신 편집 정책 `2026-12-17.1`) 배포 및 필요 시 기존 로컬 SQLite 드래프트/RAG 스냅샷 정리
- [ ] **ChatGPT 웹 플러그인 UI 메타데이터 새로고침 및 대화 1회 확인**
  - 서버 `ai_extension_plugin`의 최신 13개 MCP 도구(`generate_3d_model`, `register_3d_model`) 노출 및 `studio_renderer` + `gltfpack` + R2 라이브 E2E 검증은 완료됨
  - ChatGPT 웹 설정 화면에서 커넥터/플러그인 메타데이터 새로고침 버튼 클릭 후 실제 채팅에서 1회 호출 확인

## 2. 지속적 에셋 확충 · 실측 보정 (운영 중 반복)
- [ ] **신규 케이스·부품 실물 GLB 확충 ("위키 등록 → 필터 반영 → 3D 승격" 루프)**
  - 신규 모델 추가 시 `node scripts/ops/normalize-datum.mjs --audit` 통과 → `node scripts/ops/render-previews.mjs` 프리뷰 생성 → `node scripts/ops/sync-models.mjs --execute --release v13`(순차 버전)으로 배포
  - 위키 DB 시트형 표준 문서 동시 등록 후 `filter-extension` 캐시 갱신
- [ ] **NCASE M2 브래킷 실물 치수 보정 (실측 데이터 확보 시)**
  - 현재 공식 스펙 기반 독립 SFX/ATX 브래킷 및 다단 레일 소켓 반영 완료; 실물 캘리퍼스 실측 확보 시 `scripts/builders/build-m2-round.mjs` 미세 치수 갱신
- [ ] **사용자 커스텀 배경(방·책상) 위 케이스 배치 기능 검토** ([03-ideas.md](03-ideas.md) 참고)
- [ ] **Build Studio GPU 가속 지원 강화 (클라이언트 · 오프라인 렌더러)**
  - 클라이언트: Three.js `WebGPURenderer` 전환/병행 검토 및 WebGL2 하드웨어 GPU 가속 경로(실시간 RT 프리뷰·고품질 섀도우/강화유리 투과) 최적화
  - 오프라인 렌더러(`studio_renderer`): 현재 CPU Cycles(`render_model.py`, `render_glb_preview.py`) 기반에서 GPU 호스트 환경 지원 시 CUDA/OptiX/HIP/Metal 디바이스 자동 감지 및 Docker GPU 패스스루 옵션 추가

## 3. 법적 고지 · 권리자 대응 창구 정비
> 면책·비공식 고지 및 권리자 수정/삭제 요청 모달 UI(`LegalNoticeModal.tsx`)는 구현 완료 → [01-done.md](01-done.md)
- [ ] **실제 운영 문의 이메일/창구 주소 최종 확인**
  - 현재 코드 값 `LEGAL_CONTACT_EMAIL = 'contact@sffwiki.org'`의 실제 수신 가능 여부 확인 및 권리자 요청 대응 절차 정리
