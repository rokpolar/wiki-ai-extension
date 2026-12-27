# 2. 다음에 진행할 내용

> 최종 정리: 2026-12-27  
> 현재 상태에서 바로 착수할 구체적 실행 항목과 실행 확정 설계를 관리합니다. 완료된 항목은 [01-done.md](01-done.md)로 옮기고, 중기·아이디어 단계는 [03-ideas.md](03-ideas.md)에만 작성합니다.
>
> *(참고: Build Studio 실물감 업그레이드 전 항목 — 기본 조립 보장·AIO 호스 방향 통일·투톤 도색·Phase 1A/1B/1C·Phase 2A/2B/2C — 및 브라우저 검증기 `excludeFromBodyBounds` 패리티·403 핫링크 대응·EK CR240 회귀 검증·Cycles GPU 자동 감지는 로컬 구현·독립 교차 검증·통합 테스트 5,145건 통과가 완료되어 [01-done.md](01-done.md)로 이동했습니다.)*

---

## 1. 운영 배포 · 라이브 반영 확인 (로컬 구현 완료 항목)
- [ ] **Git 원격 푸시 및 운영 서버 배포 (`ai_extension_plugin` + `build-studio`)**
  - 로컬 `main`에 통합 완료된 변경사항(`8764218` + 계획 문서 갱신)을 원격 푸시 후 운영 루트 API·MCP 플러그인·Build Studio 프론트/백엔드 배포.
- [ ] **MCP 클라이언트 메타데이터 새로고침 및 17개 도구 대화 1회 호출 확인**
  - 배포 후 `find_page_images`/`fetch_source_url` 등 갱신된 도구 설명을 포함한 17개 MCP 도구를 클라이언트에서 새로고침 및 라이브 1회 검증.
- [ ] **오프라인 `studio_renderer` 재빌드 및 GPU 호스트 실측 검증 (GPU 서버 도입 시)**
  - `cycles_device.py` 반영을 위해 `studio_renderer` 이미지 재빌드.
  - NVIDIA GPU 호스트 적용 시 `prototypes/build-studio/deploy/Dockerfile.renderer.gpu` + `docker-compose.gpu.yml`로 실제 GPU 빌드·컨테이너 기동 및 최초 셰이더 컴파일 워밍업 렌더 1회 검증.
- [ ] **법적 고지 모달(`LegalNoticeModal.tsx`) 운영 권리자 문의 창구 최종 확인**

---

## 2. 지속적 에셋 확충 · 클라이언트 차세대 렌더링
- [ ] **신규 케이스·부품 실물 GLB 확충 ("위키 등록 → 필터 반영 → 3D 승격" 루프)**
  - 신규 모델 추가 시 `node scripts/ops/normalize-datum.mjs --audit` → `render-previews.mjs` → `sync-models.mjs --execute` 순차 배포, 위키 DB 시트형 표준 문서 동시 등록 및 `filter-extension` 캐시 갱신.
  - *(참고: 일부 대형 타워 케이스 `Meshify 2`/`North XL`/`Define 7`의 PSU 슈라우드 모델에 실제 케이블 통과 컷아웃을 보강하면 `powerCables`가 ATX/GPU 배선을 추가 렌더링할 수 있음.)*
- [ ] **Build Studio 클라이언트 `WebGPURenderer` 전환/병행 검토**
  - 현재 WebGL2 하드웨어 가속 및 `EffectComposer`(GTAO + HDR Bloom + 로터 전용 렌더 패스) 최적화 완료 기준선 위에서 Three.js `WebGPURenderer` 성숙도 및 전환/병행 타당성 중기 검토.
