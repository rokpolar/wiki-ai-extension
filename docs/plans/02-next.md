# 2. 다음에 진행할 내용

> 최종 정리: 2026-12-16  
> 현재 상태에서 바로 착수할 구체적 실행 항목만 관리합니다. 완료된 항목은 [01-done.md](01-done.md)로 옮깁니다.

---

## 1. 운영 최종 수동 확인 (사용자 웹 콘솔 작업)
- [ ] **ChatGPT 웹 플러그인 UI 메타데이터 새로고침 및 대화 1회 확인**
  - 서버 `ai_extension_plugin`의 최신 13개 MCP 도구(`generate_3d_model`, `register_3d_model`) 노출 및 `studio_renderer` + `gltfpack` + R2 라이브 E2E 검증은 완료됨
  - ChatGPT 웹 설정 화면에서 커넥터/플러그인 메타데이터 새로고침 버튼 클릭 후 실제 채팅에서 1회 호출 확인

## 2. SFFWiki 공개 전환 · 클린 리셋 (상세: [../sffwiki-public-launch-plan.md](../sffwiki-public-launch-plan.md) · 매핑표: [../sffwiki-core-30-mapping.md](../sffwiki-core-30-mapping.md))
> **1~4단계(정책·인벤토리 스크립트·백엔드/프론트엔드 리팩터링·격리 리허설)는 로컬 구현·검증 완료([01-done.md](01-done.md)).** 아래는 운영 서버 배포 및 실제 컷오버 단계입니다.
- [ ] **사전 결정 1건: `EDITORIAL_POLICY_VERSION` 승격 여부 확인** (`backend/app/core/versions.py`, 현재 `2026-12-11.1`)
- [ ] **운영 서버 사전 조사 실행**: 운영 환경에서 `python scripts/audit_launch_inventory.py --mediawiki-api https://sffwiki.org/api.php` 및 운영 Studio DB/Redis·`submissions/`·R2·`plugin_data` 실측 리포트 확보
- [ ] **5단계: 운영 쓰기 중지 · 통합 백업 · 복원 리허설 · 최종 승인**
  - 편집·이동·MCP 게시·이미지 큐·제출 승인 중지 후 동일 시점 백업(MediaWiki XML+DB+`images/`+대문·틀, `plugin_data` SQLite, Studio DB/Redis+`submissions/`+R2 목록/프리뷰) 및 복원 확인
- [ ] **6단계: 승인된 NS 0 문서 정리 · 신규 30문서 게시 · 참조 재매핑**
  - `dry_run` 및 `page_id`/`revision_id` 검증 후 승인 문서만 삭제(불확정 시 중단), 고아 리다이렉트 정리, 신규 30문서 게시, 커뮤니티 제출물·SQLite 재매핑
- [ ] **7단계: MediaWiki → Filter → Studio → 검색·RAG 순차 갱신 및 라이브 검증**
  - 최신 Build Studio / `wiki-ai-extension` 운영 배포 후 `filter:v4` 리프레시(7개 그룹별 응답/사양 검증), Studio 전 인스턴스 캐시 초기화 및 시드-위키 수치 대조, `products/search.py` 메모리 캐시 초기화 및 운영 RAG 재색인
- [ ] **8단계: 대문 개편(`rokpolar/sffwiki`) · 공개 전 E2E 스모크 검증**
  - 대문 3축 허브 개편, 대문 ↔ Studio(멀티 케이스 비교 포함) ↔ 위키 3D 턴테이블 ↔ 필터 딥링크(`?wikis=`), 기존 빌드(`?build=`) 복원, 실제 GLB/프리뷰 32/32 접근 및 깨진 링크·더미 부품 0건 확인

## 3. 지속적 에셋 확충 · 실측 보정 (선택 · 운영 중 반복)
- [ ] **추가 신규 케이스·부품 실물 GLB 확충**
  - 신규 모델 추가 시 `scripts/normalize-datum.mjs --audit` 통과 → `node scripts/render-previews.mjs` 프리뷰 생성 → `node scripts/sync-models.mjs --execute --release v7`(순차 버전)으로 배포
- [ ] **NCASE M2 브래킷 실물 치수 보정 (실측 데이터 확보 시)**
  - 현재 공식 스펙 기반 독립 SFX/ATX 브래킷 및 다단 레일 소켓 반영 완료; 실물 캘리퍼스 실측 확보 시 `scripts/build-m2-round.mjs` 미세 치수 갱신
- [ ] **브라우저 실화면 시각 점검 (선택)**
  - `releases/v6` 기준 LP-P8 강화유리 반사 톤·4종 케이스 AIO/공랭 조합·접이식 사이드바 동작을 실제 브라우저에서 1회 최종 확인
