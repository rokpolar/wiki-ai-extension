# B001 — 제조사 주장·SKU·하드웨어 버전 정밀 검토 (2026-11-09)

## 범위와 검증 수준

- 대상: B001 35개 중 구조적 누락·버전 혼동 위험이 높은 **9개 문서 / 20개 구체 주장**. 각 문서는 SFFWiki `get_wiki_page` 최신 조회에서 기존 `page_id`와 `revision`이 일치함을 재확인했다.
- 검증 내용: 제조사 공식 제품 HTML·기술표·공식 지원 게시글을 SFFWiki 본문/정규화 `identity`·`skus`·`revisions`와 비교. A4-H2O 과거 모델 증거는 공식 유통사와 제품명이 명시된 전문 리테일러를 구분해서 사용.
- 구조화 원본: [B001-claim-level-source-review-2026-11-09.json](B001-claim-level-source-review-2026-11-09.json).
- 핵심 한계: 이 결과는 **선택된 20개 주장에 대한 검증**이며 9개 제품의 full 5-check 품질 완료가 아니다. Wiki 수정 0, Record/운영 DB 쓰기 0, 이미지 업로드 0, GitHub `progress.json`/이벤트 변경 0.

## 확인된 주장과 처리 우선순위

| 대상 (page_id, rev) | 직접 확인한 Wiki vs 제조사 근거 | 결과·후속 |
|---|---|---|
| Fractal Terra (110, 817) | Wiki 본문 색상 표에 Graphite `FD-C-TER1N-01`, Silver `FD-C-TER1N-02`, Jade `FD-C-TER1N-03`; 각각 [공식 Graphite](https://www.fractal-design.com/products/cases/terra-series/terra/terra-graphite/), [Silver](https://www.fractal-design.com/products/cases/terra-series/terra/terra-silver/), [Jade](https://www.fractal-design.com/products/cases/terra-series/terra/terra-jade/)와 일치. 그러나 projection `skus=[]`. | **구조화 누락 확정**, 동일 Terra 모델 색상 SKU 표 후보. 본문 SKU를 중복 삽입하지 말 것. |
| LIAN LI A3-mATX (106, 812) | [공식 제품표](https://lian-li.com/product/a3-matx/)에는 일반형 BLACK/WHITE, Wood BLACK/WHITE, Glass BLACK/WHITE 모델 번호 6개. Wood/Glass는 소재·구성품이 일반형과 다름. Wiki는 모든 에디션을 언급하지만 `skus=[]`, 공통 infobox `재질=강철`, 특징의 단일 `Black (Wood Edition)`. | **제품 범위 정책 판단 필요**. 단순 색상 SKU와 패널·브래킷 부속이 다른 에디션을 구별. 자동 병합/문서 분할 금지. |
| LIAN LI A4-H2O (150, 814) | 현재 [LIAN LI 공식표](https://lian-li.com/product/a4h2o/)는 X5 BLACK/A5 SILVER에 PCIe 5.0 라이저; [공식 유통사 2026-04-24 제품 소개](https://aiuto-jp.co.jp/products/product_6057.php)도 별도 PCIe 5.0 판으로 설명. 구형 [X4 블랙 판매 기록](https://www.scan.co.uk/products/lian-li-a4-h2o-x4-black-mini-itx-small-form-factor-chassis-mesh-panelling-usb30-usb31-type-c-pcie-40)은 PCIe 4.0 라이저를 명시. Wiki 본문은 차이를 경고하지만 `skus=[]`, `revisions=[]`. | **실제 하드웨어 버전 차이**. 사용자의 hardware revision 별도 문서 정책 검토. 구형 X4와 신형 X5의 GPU 라이저를 한 제품의 공통 사양으로 만들지 말 것. |
| CORSAIR SF750 ATX 3.1 (141, 809) | [공식 SF750 기술표](https://www.corsair.com/us/en/p/psu/cp-9020284-na/sf-series-sf750-fully-modular-80-plus-platinum-sfx-power-supply-cp-9020284-na): SKU `CP-9020284-NA`, RPS0205, **Weight 2kg**. Wiki 본문 SKU는 맞고 projection `skus=[]`, `model_number=null`; 본문은 제조사 무게 **2.15kg**. | **구조화 SKU 누락 + 무게 출처 충돌**. 2.15 kg 수치가 순중량·유통/포장 중량인지 증거 부족. 자동 2kg 교체 금지. |
| CORSAIR SF850 ATX 3.1 (143, 807) | [공식 SF850 기술표](https://www.corsair.com/us/en/p/psu/cp-9020256-na/sf-series-sf850-fully-modular-80-plus-platinum-sfx-power-supply-cp-9020256-na): SKU `CP-9020256-NA`, RPS0175, **Weight 2kg**. Wiki `model_number`은 SKU가 있으나 `skus=[]`; 본문 무게 **2.30kg**. 외부 리테일러에도 2.30kg 표기가 존재하여 수치 정의를 먼저 구분해야 함. | **구조화 SKU 누락 + 무게 출처 충돌**. 출처별 `unit_weight` vs `package_weight` 정의 확인 후 처리. |
| CORSAIR SF1000 ATX 3.1 (142, 810) | [공식 SF1000 기술표](https://www.corsair.com/us/en/p/psu/cp-9020257-na/sf-series-sf1000-fully-modular-80-plus-platinum-sfx-power-supply-cp-9020257-na): SKU `CP-9020257-NA`, 본문/공식 모두 무게 2kg. `skus=[]`. | **SKU 구조화 누락**, 무게는 대조 범위에서 일치. |
| Phanteks T30-120 (153, 816) | [공식 Phanteks 제품표](https://phanteks.com/product/t30-120/): 단품 `PH-F120T30_BG`, 3팩 `PH-F120T30_BG_3P`, UPC 각각 886523001829/001836; Wiki 정규화 `skus=[]`. 팬 3모드 및 100.9 CFM 수치는 대조 범위에서 일치. | **패키지 SKU 누락 확정**, 동일 팬 설계의 판매 팩 수 차이. |
| SSUPD Meshroom D (147, 815) | [공식 제품 사양](https://ssupd.co/products/cases-meshroom-d)과 [2025-07-10 지원 문서](https://support.ssupd.co/en/support/solutions/articles/151000216777-meshroom-s-d-cases-upgraded-power-switch-module-compatibility-guide): Variant A 후면 전원·USB-C 10Gbps·USB-A 2개, B 전면 전원·USB-C 20Gbps·USB-A 1개. 다리 포함 높이 A254/B259mm, 제외 공통 247mm. Wiki `사이즈=167×363×247mm`는 제외 조건이 infobox에 없음, `revisions=[]`. | **하드웨어 revision 및 조건부 치수 누락**. A/B의 USB 및 I/O 구성과 외부 높이 분리 필요; 받아쓰기 오류로 247mm를 틀렸다고 보지 말 것. |
| SSUPD Meshlicious (159, 813) | [제조사 상세표](https://ssupd.co/products/cases-meshlicious) 부피 14.75L/다리 제외 14.63L. 마케팅 요약에는 14.67L. Wiki는 14.63L(받침대 제외)로 정확. | **오류 아님**. 서로 다른 기준의 마케팅 수치와 상세 사양 혼합 금지. 라이저·패널 SKU는 후속. |

## 출처 locator 개선

- 많은 projection `sources[].locator`가 `본문 근거`라는 일반 표현에 머무름. 본문의 링크가 존재한다는 사실은 개별 필드가 그 URL에서 검증됐음을 보장하지 않는다.
- 해당 값에 따라 `SKU Table > MODEL NO.`, `Tech Specs > Weight`, `Specifications > Front interface / Case dimensions`, `General > Model No.`처럼 구체적으로 필드-출처 위치를 기록해야 한다.
- 이번 JSON은 현재 검증 가능한 `source_url`·locator와 실제 문서 revision을 분리해서 보존한다. 전체 source link PASS를 부여하지 않는다.

## 이미지 권리 심화 조사

- 전 단계 SFFWiki 파일 조회: B001 중 사진 없음18, 파일 존재17. 존재 파일 중 설명 증거 `insufficient` 14/`documented` 3, 모든 파일 `upload_permission=not_determined`.
- Phanteks T30-120 Wiki 본문에 기재된 [TK Lab 테스트 O076](https://cooling.tklab.club/tests/O076)을 읽었고 **원문 Installation photos에서 Media ID M319, CC BY 4.0, Credit TK Lab**이라고 명시된 것을 확인했다.
- 다만 현재 SFFWiki 이미지 `15984b5c-5391-4ebc-ac05-7bd5e9c8457d 73c174f61f17.webp`가 그 *정확한 M319 원본/허용된 변형*과 일치하는지 파일 수준 대응 근거는 아직 확보하지 못했다. 따라서 `RIGHTS_REUSE_NOT_VERIFIED`를 유지한다. 라이선스 조건은 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)에 따르며 원본 크레딧과 수정 여부 표시가 필요하다.

## 편집·저장 권한 경계 및 재개

- **이 시점에서 문서 생성·분할·게시·Record 저장·이미지 업로드를 하지 않음.** 최초 B001 조사 큐/진행률도 자동 갱신하지 않음.
- 우선순위: (1) A4-H2O 및 Meshroom D 하드웨어 revision 문서 정책 적용 범위 확정, (2) A3-mATX 에디션 문서 구조, (3) CORSAIR 중량 단위/정의 확인, (4) 스펙 확인된 색상·패키지 SKU 구조화, (5) 35개 출처/이미지 권리 나머지 확인.
- 편집 계획의 검토가 끝나고 정식 제품 결과 `result.schema.json` 근거가 채워지면 그때만 Codex CLI로 이벤트 검증·리플레이·GitHub `progress.json` 갱신을 고려한다. `COMPLETED=0/312`, `B001=READY`를 유지.

## 이어서 작업할 때의 파일

- [이번 주장별 구조화 원본](B001-claim-level-source-review-2026-11-09.json)
- [기존 B001 범위 요약](B001-coverage-summary-2026-11-09.md)
- [35개 자동 감사](B001-wiki-audit-2026-11-09.json)
- [이미지 권리 근거 1](B001-image-check-1.json) / [2](B001-image-check-2.json)
