# B001 제품 품질 조사 — 1차 Wiki 감사 및 공식 자료 표본 대조

- 조사일: 2026-11-09 KST (공식 자료 조회 및 SFFWiki API 읽기)
- 대상: `docs/audits/product-quality/batches/B001.md` — 35개, page_id 기준
- 작업 범위: **읽기 전용** Wiki 자동 감사 35건 + 우선 검토 5건의 Wiki 본문과 제조사 공식 자료 대조
- 원본 자동 감사: [B001-wiki-audit-2026-11-09.json](B001-wiki-audit-2026-11-09.json) (SFFWiki `audit_wiki_pages` run `audit-20261109T053042Z-abbc307a`)
- GitHub 원본 체크포인트: `5d62c0f050958536b975032e1f17bea979ed418a91905ae0ec71ba5b5672525b`
- **실제 5개 품질 검사 통합 완료: 0건**. 자동 감사와 표본 공식 사실 대조를 `COMPLETED`로 바꾸지 않음.
- Wiki/Record/DB/이미지/별칭/게시 영수증 쓰기: 0건.

## 자동 감사 범위와 확인 사항

정확히 35개 제품 `page_id/title/revision`이 기존 GitHub B001 큐와 일치했다. Wiki `audit_wiki_pages`는 전부 `structure.ok`이지만 전체 35개에 하나 이상 개선 후보를 보고했다.

| 자동 검사 항목 | 결과 / 후보 수 |
|---|---:|
| 전체 스캔 | 35 |
| 인포박스 구조 검증 | 35/35 통과 |
| 자동 감사 `issues` 상태 | 35 |
| 자동 감사 medium 경고 | 41개 finding, 32개 페이지 |
| 권장 필드 비어 있음 | 68 |
| 인포박스 비표준 값 경고 | 34 |
| 출처 locator 구체성 부족 | 26 |
| 본문 각주 누락 경고 | 21 |
| 대표사진 없음 | 18 |
| 대표사진 권리 근거 불충분 | 14 |
| projection identity 문자열 불일치 경고 | 5 |
| 출처 URL 개별 유효성 검사 | **35개 모두 `not_checked`** |

**해석:** 자동 감사는 후보 탐지다. 누락된 선택 사양이 곧 오류는 아니고, 사진 라이선스 정보 미기록은 권리 침해 확정이 아니다. 제목에 옵션·폼팩터·별칭이 들어간 경우 `PROJECTION_IDENTITY_MISMATCH`는 실제 모델 불일치가 아닐 수 있다. 업체별 기술 사양/권리/출처의 전수 검증이라고 주장하지 않는다.

## 공식 제조사 자료와 직접 대조한 5개

### 1. G.Skill Z5i Mini-ITX — page_id 108, rev828

- 실제 Wiki와 제조사 [Z5i Specification](https://www.gskill.com/specification/365/368/1624267006/Z5i-Mini-ITX-Case-Specification)을 비교했다.
- 공식 모델 `Z5i`, 부품 번호 `GC-MKGW1-Z5I`; Mini-ITX/SFX, GPU 330 mm (3.5인치 HDD 장착 시 230 mm), CPU 쿨러 70 mm, 후면 라디에이터 240/280 mm가 Wiki의 조건부 표기와 일치.
- 제조사 치수는 L×W×H 307.5×190×417.5 mm. Wiki의 W×D×H 190×307.5×417.5 mm와 축을 대조하면 일치.
- 본문 `템pered glass` 등 한·영 혼합 오타는 실제 확인됨. 사진 `스크린샷_2026-07-02_오후_11.04.11.png`의 재사용 허가 근거는 미확인.
- 제목 `Z5i Mini-ITX` vs 모델 `Z5i`는 폼팩터 설명과 공식 제품명 차이로, 자동 감사의 모델 불일치 경고를 **제품 혼동 확정으로 취급하지 않는다**.
- 결론: 위에 열거한 핵심 사양은 제조사 페이지와 일치. 본문 표현 및 이미지 권리 후속 검토. 5-check 전체 완료 아님.

### 2. Fractal Terra — page_id 110, rev817

- 공식 [Graphite](https://www.fractal-design.com/products/cases/terra-series/terra/terra-graphite/), [Silver](https://www.fractal-design.com/products/cases/terra-series/terra/terra-silver/), [Jade](https://www.fractal-design.com/products/cases/terra-series/terra/terra-jade/) 제조사 사양을 확인.
- 공식 색상·SKU: Graphite `FD-C-TER1N-01`, Silver `FD-C-TER1N-02`, Jade `FD-C-TER1N-03`.
- Wiki 본문 **색상 옵션 표에는 세 SKU 모두 있음**. 하지만 infobox 정규화 projection의 `skus=[]`: 구조화 SKU 누락을 확인. 본문 미기록이라고 보고하지 말 것.
- [Fractal CPU/GPU 지원표](https://support.fractal-design.com/support/solutions/articles/4000194849-terra-cpu-cooler-gpu-support)와 대조: GPU 길이 기본 최대 322 mm(120 mm 라디에이터 사용 시 200 mm), spine 1–7 CPU 쿨러 77→48 mm 및 GPU 두께의 조건별 범위가 Wiki 본문/구성 데이터에 반영돼 있다.
- `Fractal Terra` 제목과 정규화 모델 `Fractal Design Terra`의 불일치는 제조사명 생략에 따른 표시 차이일 수 있다. 이미지 `스크린샷_2026-07-02_오후_11.04.56.png` 권리 근거 미확인.
- 결론: 실체를 확인한 후속 항목 **`STRUCTURED_SKU_BACKFILL_CANDIDATE`**. 사용자가 결정한 동일 모델 색상 통합 정책에 맞게 보존하되, 실제 Wiki/Record 쓰기는 별도 승인 후 실시.

### 3. SSUPD MESHROOM D — page_id 147, rev815

- 제조사 [Meshroom D 공식 제품 사양](https://ssupd.co/products/cases-meshroom-d), [Variant A/B 전원 스위치 안내](https://support.ssupd.co/en/support/solutions/articles/151000216777-meshroom-s-d-cases-upgraded-power-switch-module-compatibility-guide)와 비교.
- 실제 판매/제조사 명칭은 Variant A(전원 버튼 후면, USB-C 10 Gbps), Variant B(전원 버튼 전면, USB-C 20 Gbps).
- 공식 외부 치수 D×W×H: Variant A 363×167×254 mm, Variant B 363×167×259 mm, 받침대 제외 363×167×247 mm. Wiki 인포박스 167×363×247 mm(W×D×H)는 **받침대 제외 값**으로 해석되며 치수 칸에는 제외 조건이 명확하지 않다. Wiki 부피 14.96 L는 이미 받침대 제외 표기.
- Wiki 본문에서 전원 버튼 위치와 규격 변경은 언급하지만, 정규화 `revisions=[]`. 변형별 전면 I/O·외부 높이의 차이를 정규화 조건으로 기록하지 못한다.
- GPU 구성 325 mm, CPU 쿨러 142/138 mm 조건은 확인한 제조사 사양과 부합.
- 결론: **`VARIANT_SCOPE_STRUCTURING_REQUIRED`**. A/B가 별도 Wiki 문서인지 한 문서 내 revision/SKU인지 정책 판단 후 처리한다. 변경/분할/게시 금지; 사진 누락 후속.

### 4. NVIDIA RTX PRO 5000 Blackwell 48GB — page_id 136, rev832

- Wiki와 NVIDIA 공식 [2026년 7월 데이터시트, 3쪽 사양표](https://www.nvidia.com/content/dam/en-zz/Solutions/products/workstations/professional-desktop-gpus/rtx-pro-5000-blackwell/workstation-datasheet-blackwell-rtx-pro-5000-5488550-nvidia.pdf), [한국 공식 제품 페이지](https://www.nvidia.com/ko-kr/products/workstations/professional-desktop-gpus/rtx-pro-5000/)를 대조.
- 48GB ECC GDDR7, CUDA 14,080, 버스 384-bit, 메모리 대역폭 1,344 GB/s, PCIe 5.0×16, 보드 전력 300 W, DP2.1b 4개, 듀얼 슬롯. Wiki rev832의 해당 값들과 일치. 공식 자료는 48GB/72GB 열을 구분한다.
- `model=RTX PRO 5000 Blackwell, variant=48GB`와 제목에 48GB가 포함된 것은 **variant 표현 차이**이며 모델 잘못 지정이 확정된 것이 아님.
- Wiki는 별도 Product Record/ID 연결 여부를 아직 확인하지 못했다. `RECORD_SAVE_REVIEW_REQUIRED`를 유지한다. 이미지 `Screenshot_2026-08-05_at_19-13-58_thumb-pro5000-1.png_PNG_이미지_498x435_픽셀_.png`의 권리 근거 미확인.
- 결론: 대조한 핵심 사양은 공식 제조사 사양과 일치. 출처 locator, ID/Record, 이미지 권리는 별도 조사.

### 5. NVIDIA RTX A4000 D6 16GB — page_id 64, rev821

- 제조사 [공식 제품 페이지](https://www.nvidia.com/en-us/products/workstations/rtx-a4000/)는 최대 소비전력 **140 W**, 별도 [NVIDIA 2022년 데이터시트](https://www.nvidia.com/content/dam/en-zz/Solutions/products/workstations/nvidia-rtx-a4000-datasheet.pdf)는 **160 W**라고 명시. 두 공식 자료가 다르다.
- Wiki는 160 W. 과거 Canonical ID 운영 적용 기록에 사용자가 **160 W를 편집값으로 선택**하고, 140 W 공식 자료와 기존 Record를 원본 이력으로 유지한 결정이 이미 기록되어 있음. 이번 결과가 이를 재승인·정정하거나 마이그레이션 재실행하는 것은 아님.
- 16GB GDDR6 ECC, 256-bit, CUDA 6,144, PCIe 4.0 x16, 단일 슬롯 주요 사양은 양쪽 자료와 일치.
- 공식 제품명은 `NVIDIA RTX A4000`. Wiki의 `D6 16GB`는 유통 표현/과거 제목 구분 대상으로 남는다. 이미지 누락.
- 결론: **`HISTORICAL_OFFICIAL_SOURCE_CONFLICT_PRESERVED`**, 잘못된 값으로 단정하지 않음. 대표 이미지/명칭 후속.

## 감사 상태와 다음 실행 범위

- 검증 자료는 **Wiki 전체35개 자동 감사**와 **제조사 부분 대조5개**다. 그 외 30개는 아직 제조사 사실 대조를 하지 않았다.
- 5개도 identity/facts/sources/SKU/images 전체 증거가 완성되지 않아 `COMPLETED` 처리하지 않는다.
- 실제 운영 저장 파일 `progress.json` / `quality-audit-queue.json` / `events/`는 **이 보고서 단계에서 변경하지 않음**. `verified_products=0`, `next_resume_batch=B001`인 상태를 유지.
- 후속: B001 남은 30개 제조사 공식 자료 검증, 35개 출처(locator/실제 의미)/이미지 권리, 실제 최신 Wiki 페이지 재조회 `latest_wiki_read`, 제품별 `result.schema.json` 결과로 구분. 미완료는 보류 처리, 검증되지 않은 제품을 임의 완료하지 않는다.
- 결과를 이벤트 큐에 반영할 때는 해당 Web 조회를 기록하고 Codex `product_quality_audit.py import-results`로 검증·재생해 GitHub에 커밋한다. 자동 감사 JSON을 Web 검증 결과로 가장하지 않는다.

## 재개 가이드

1. GitHub Issue [#62](https://github.com/rokpolar/wiki-ai-extension/issues/62), 이 보고서, 원본 자동 감사 JSON, 최신 `progress.json`을 읽는다.
2. 현재 Wiki page ID/title/revision을 다시 읽고 이 보고서의 5개 부분 대조를 시점 한정 근거로 사용한다.
3. 미조사 제품 공식 근거와 버전·SKU를 대조하고 결과별 실제 source locator와 조건을 남긴다.
4. Wiki/Record/이미지 게시·수정은 해당 사용자의 별도 명시적 지시 전까지 하지 않는다.
