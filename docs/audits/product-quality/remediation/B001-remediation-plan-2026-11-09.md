# B001 수정 후보 확정 및 안전한 적용 설계 — 2026-11-09

> 2026-11-13: 이 문서는 과거 수정 후보 기록이다. 아래의 사양·출처·이미지 조사, 문서 분할, 5-check 게이트 및 재개 지시는 폐기했다. 현행 [주간 계획](../../../sffwiki-week-plan-2026-11-13.md)과 [정책 v2](../audit-policy.md)를 따른다. 이미 수행된 편집/관찰 이력만 보존하며 B001은 새 범위에서 종료했다.

## 1. 상태, 권한, 기준

- 출발점: [PR #64](https://github.com/rokpolar/wiki-ai-extension/pull/64) 병합 (`a59fe16ef6a4715358e42bbfdb7d72ca9eb370c6`), [Issue #62](https://github.com/rokpolar/wiki-ai-extension/issues/62), 기존 [B001 조사 자료](../reviews/B001-claim-triage-2026-11-09.md).
- 대상: B001 **9개 문서**, 정확한 모델/SKU/버전 범위 또는 출처 정의가 남은 후속 조치 후보.
- 결과 데이터: [B001-remediation-candidates-2026-11-09.json](B001-remediation-candidates-2026-11-09.json). 전체 35개 배치의 품질 검증 완료 또는 실제 수정 내역이 아님.
- SFFWiki 최신 read-only 조회 후 확인된 `page_id/revision`: A4-H2O 150/814, Meshroom D 147/815, A3-mATX 106/812, SF750 ATX3.1 141/809, SF850 ATX3.1 143/807, SF1000 ATX3.1 142/810, Terra 110/817, T30-120 153/816, Meshlicious 159/813.
- **Wiki/Record/DB/이미지에 대한 쓰기 0.** 큐 및 `progress.json`도 갱신하지 않았다. `COMPLETED=0/312`, B001 READY. 새 Product ID 생성, ID 마이그레이션 재실행, 페이지 삭제·이동·게시 없음.

## 2. 수정 후보별 정책 결정과 증거

### A. 하드웨어가 달라 별도 문서를 검토해야 하는 제품

**LIAN LI A4-H2O (page_id 150, rev814) — HIGH, 버전/이력 보류**

- [LIAN LI 현행 제조사 사양표](https://lian-li.com/product/a4h2o/)는 검정 **A4 H2OX5**, 은색 **A4 H2OA5**의 라이저를 **PCIe 5.0**으로 명시한다. [일본 공식 유통사](https://aiuto-jp.co.jp/products/product_6057.php)는 두 모델의 2026-04-24 출시 사실도 명시한다.
- [구형 A4H2OX4 전문 리테일러 기록](https://www.scan.co.uk/products/lian-li-a4-h2o-x4-black-mini-itx-small-form-factor-chassis-mesh-panelling-usb30-usb31-type-c-pcie-40)은 **PCIe 4.0 라이저**가 포함된 검정 제품임을 입증한다. 구형 은색 A4/X3/A3 등의 전체 목록을 아직 검증하지 않았으므로 SKU로 자동 추가하지 않는다.
- 현재 Wiki는 두 라이저 세대 차이를 본문에서만 설명하며 `skus=[]`, `revisions=[]`, 기존 제품 키 `case:lianli:a4h2o` 이력 존재.
- 기존 규칙에 따라 실제 라이저 하드웨어가 다른 세대는 별도 문서 범위로 설계하는 것이 적절하다. 제안 제목 후보: `LIAN LI A4-H2O (PCIe 4.0)` / `LIAN LI A4-H2O (PCIe 5.0)`. **이 제목은 아직 생성되거나 확정되지 않았다.**
- 변경 전: 기존 150번 문서가 어떤 버전의 기본 이력을 소유할지, 제목 이동/상위 안내문서/리디렉션/백링크/Canonical Product ID·alias/게시 영수증을 어떻게 유지할지 결정해야 한다. 한 제품의 이전 ID를 두 새 문서에 동시에 할당하지 않는다.

**SSUPD Meshroom D (page_id 147, rev815) — HIGH, 버전/정의 보류**

- [SSUPD 제조사 사양](https://ssupd.co/products/cases-meshroom-d)의 Variant A는 **후면 전원 버튼**, 전면 **USB-A 2개**, 받침대 포함 높이 **254mm**; Variant B는 **전면 전원 버튼**, 전면 **USB-A 1개**, 포함 높이 **259mm**다. 다리 제외 두 버전의 높이 **247mm**, 부피 **14.96L**는 동일하다.
- [제조사 교체형 I/O 지원 안내](https://support.ssupd.co/en/support/solutions/articles/151000216777-meshroom-s-d-cases-upgraded-power-switch-module-compatibility-guide)는 A/B 전원 버튼 모듈과 상호 교체 가능성도 명시한다. **모듈 호환**이 두 생산 버전의 원래 사양이 같다는 뜻은 아니다.
- 현 Wiki `167 × 363 × 247mm`는 **받침대 제외** 값이지만, 인포박스에는 그 조건이 빠져 있다. Wiki `revisions=[]`; 본문은 I/O 차이를 개괄적으로만 설명한다.
- 중요 출처 충돌: 제조사 사양은 **USB 3.2 Gen1 = 10Gbps** 및 **Gen2 = 20Gbps**라고 함께 표기한다. 그러나 [USB-IF 공식 표기 안내](https://www.usb.org/sites/default/files/usb_3_2_language_product_and_packaging_guidelines_final.pdf) 1쪽은 **Gen1=5Gbps, Gen2=10Gbps, Gen2x2=20Gbps**라고 정의한다. 따라서 출처의 Gen 이름과 표기 속도가 내부적으로 불일치한다. 포트 속도 10/20Gbps를 제3자 확인 없이 정확한 Gen 이름으로 바꿔 게시하지 않는다. **제조사 문의/최신 사용자 매뉴얼 확인 필요**.
- 제안 제목 후보: `SSUPD Meshroom D (Variant A)` / `SSUPD Meshroom D (Variant B)`. **제안일 뿐이다.** 기존 문서(147), 기록된 `case:ssupd:meshroomd`와 제목/링크/리디렉션/ID 배분은 별도 검토.

### B. SKU/옵션 구조화 — 문서 분할 없이 진행 가능한 후보

| 제품 | 현재 증거 | 안전한 적용 계획 |
|---|---|---|
| [Fractal Terra](https://www.fractal-design.com/products/cases/terra-series/terra/terra-graphite/) (110) | Graphite `FD-C-TER1N-01`, [Silver](https://www.fractal-design.com/products/cases/terra-series/terra/terra-silver/) `FD-C-TER1N-02`, [Jade](https://www.fractal-design.com/products/cases/terra-series/terra/terra-jade/) `FD-C-TER1N-03`. 이미 본문에 세 SKU 표시, 정규화 `skus=[]`. | 단일 공식 Terra 모델 아래 색상별 SKU 3개를 정규화; 기존 본문 중복 생성 금지 |
| [LIAN LI A3-mATX](https://lian-li.com/product/a3-matx/) (106) | Standard/Wood/Glass × BLACK/WHITE 6개 공식 모델 번호. Glass에는 측면 팬 브래킷이 미포함, 소재가 에디션별 다름. | 일단 한 모델군 문서에서 SKU6개·에디션별 패널 소재/부속 조건을 분리하는 설계를 우선 검토. 공식 에디션을 동일 하드웨어로 가정하지 않고 문서 분할 필요성은 품질 정책과 대조 후 승인 |
| [CORSAIR SF750 ATX3.1](https://www.corsair.com/us/en/p/psu/cp-9020284-na/sf-series-sf750-fully-modular-80-plus-platinum-sfx-power-supply-cp-9020284-na) (141) | 현행 북미 SKU `CP-9020284-NA`, 구형 SF750 ATX2.4는 **별도 Wiki page_id 442**로 존재. | 2024 ATX3.1 제품 SKU만 구조화; Type 4/Type 5 세대를 혼동하지 않음 |
| [CORSAIR SF850](https://www.corsair.com/us/en/p/psu/cp-9020256-na/sf-series-sf850-fully-modular-80-plus-platinum-sfx-power-supply-cp-9020256-na) (143) | `CP-9020256-NA`, 기존 `identity.model_number`에 존재하나 `skus=[]`. | 기존 identity와 신규 정규화 SKU의 역할 구분 유지 |
| [CORSAIR SF1000](https://www.corsair.com/us/en/p/psu/cp-9020257-na/sf-series-sf1000-fully-modular-80-plus-platinum-sfx-power-supply-cp-9020257-na) (142) | `CP-9020257-NA`, `skus=[]`. | 기존 Product ID 변경 없이 SKU 구조화 |
| [Phanteks T30-120](https://phanteks.com/product/t30-120/) (153) | 단품 `PH-F120T30_BG` / 3팩 `PH-F120T30_BG_3P`, UPC 886523001829/001836 | 팬 설계는 동일하므로 포장 수량별 SKU2개를 하나의 문서에 구조화 |

`model_number`, `SKU`, `Product ID`, `hardware_revision`은 서로 다른 식별자다. 신규 문서/ID 발급을 묵시적으로 실행하지 않는다.

### C. CORSAIR 무게 충돌 — 잘못된 출처 귀속 정정 후보

| Wiki | 실제 제조사 근거 | 별도 유통사 근거 | 결론 |
|---|---|---|---|
| SF750 ATX3.1 본문: **제조사가 표시한 제품 무게 2.15kg** | [CORSAIR Tech Specs](https://www.corsair.com/us/en/p/psu/cp-9020284-na/sf-series-sf750-fully-modular-80-plus-platinum-sfx-power-supply-cp-9020284-na) `Weight=2kg` | [CNL Selectronics](https://cnlselectronics.co.uk/pc-parts/power-supplies/corsair-750w-sf-series-sf750-sfx-psu-fully-modular-80-platinum-fluid-dynamic-fan-atx-3-1-pcie-5-1-sfx-to-atx-bracket/) `Package Weight 2.1500kg`, `Weight/Dimensions 0.95kg` | **2.15kg의 '제조사 제품 무게' 표기는 근거가 부정확.** 포장 중량과 본체 무게를 구별 |
| SF850 ATX3.1 본문: **제조사 기술 사양에 표시된 무게 2.30kg** | [CORSAIR Tech Specs](https://www.corsair.com/us/en/p/psu/cp-9020256-na/sf-series-sf850-fully-modular-80-plus-platinum-sfx-power-supply-cp-9020256-na) `Weight=2kg` | [1fotrade](https://www.1fotrade.com/p205066-alimentation-sfx-corsair-sf-850w-noir/) `Emballage 2,30kg` (포장) | **2.30kg의 '제조사 제품 무게' 표기는 근거가 부정확.** 숫자 삭제보다 출처·측정 기준 구분 우선 |

추가 주의: CORSAIR 공식 `Tech Specs > Weight 2kg` 항목은 **본체만의 순중량인지 구성품/패키지 포함인지 명시하지 않는다**. 따라서 이를 물리적인 PSU 단독 중량 2kg으로 단정하면 안 된다.

권장 후보 문장(검토용, **게시 안 함**):
- SF750: `CORSAIR 공식 제품 페이지는 'Weight'를 2 kg으로 표기한다. 별도 유통사는 포장 중량을 2.15 kg으로 안내한다. 서로 다른 중량 기준을 동일한 값으로 비교하지 않는다.`
- SF850: `CORSAIR 공식 제품 페이지는 'Weight'를 2 kg으로 표기한다. 별도 유통사는 포장 중량을 2.30 kg으로 안내한다. 본체 단독 무게는 별도 확인이 필요하다.`

인포박스에 공식 제품 무게 필드가 없는 현재 상태에서는 **구조화 스키마에 무게를 새로 추가하지 않는다**. 우선 본문 출처 귀속 문제를 수정 후보로 보존한다.

### D. 오류로 취급하지 말아야 할 데이터

- **SSUPD Meshlicious**(159): `14.63L (받침대 제외)`는 [SSUPD 상세 사양](https://ssupd.co/products/cases-meshlicious)과 일치. 같은 페이지 상단의 홍보 문구 `14.67L`만 근거로 숫자를 정정하지 않는다.
- **SSUPD Meshroom D**(147): 공통 `247mm`는 받침대 제외 기준으로 맞음. 잘못된 값으로 치환하지 말고 측정 조건을 명시.
- **SF1000**(142): Wiki 본문 2kg은 공식 Tech Specs와 현재 대조 범위에서 일치.

## 3. 실제 수정 전 필수 게이트

1. **사용자 범위 결정**: 별도 Wiki 문서로 나눌 하드웨어 revision, 원본 page_id(150/147)의 보존/이동/안내문서 용도, 명시적 새 문서·수정·이동 승인.
2. **운영 identity/이력 읽기 전용 확인**: 기존 Canonical `case:lianli:a4h2o`, 알려진 Meshroom D `case:ssupd:meshroomd`, Wiki page_id와 Record·alias·게시 영수증이 각각 무엇을 참조하는지. PR #53의 완료된 Canonical ID 마이그레이션 **재실행 금지**.
3. **변경 충돌 차단**: 실제 수정 직전에 `get_wiki_page`로 최신 title/page_id/revision을 다시 읽고 기존 스냅샷과 비교. 변경 시 `STALE`로 처리.
4. **SFFWiki 중앙 schema 검사**: `skus[]`, `revisions[]`, `sources[]`, `identity` 타입 및 어떤 SKU·에디션 조건을 지원하는지 확인. 지원하지 않는 필드는 강제로 기입하지 말고 별도 설계 이슈.
5. **근거/이미지 게이트**: 모든 구조화 값에 제조사 출처 URL·locator·적용 version/SKU를 연결, 기존 이미지의 실제 원본과 권리 승인 별도 확인. 현재 B001 이미지 17개에 대한 upload_permission은 모두 `not_determined`.
6. **Wiki 편집 승인 후**: 별도 문서 초안/변경안 생성 → 검증·미리보기 → 승인된 대상만 publish → 변경된 revision 재감사 및 Product ID 기록 정합성 확인.
7. **GitHub 워크플로 상태**: 원본 [B001 35개 큐](../quality-audit-queue.json)와 [progress](../progress.json)는 수정 전까지 그대로. `COMPLETED`는 5개 독립 검사가 모두 VERIFIED이고 열린 조치가 없는 경우에만. 분리로 새 페이지가 생기면 인벤토리 재생성과 queue population drift를 별도로 처리.

## 4. 작업 소유권과 재개

- **ChatGPT Web**: 제조사 증거 추가 확인, Wiki revision·제품 ID read, 사용자 문서 범위 의사결정, 허용된 Wiki draft/preview/publish와 실제 결과 검증.
- **Codex**: 공식 결정 이후 코드·스키마 개선이 필요할 때, GitHub 인벤토리 및 큐 재계산, `import-results`·이벤트 재생/검증, 테스트와 PR. 이번 문서는 Codex로 실제 Wiki 내용 자동 수정하도록 지시하지 않는다.
- 다음 Web 세션은 이 문서와 JSON, PR #64 보고서 및 최신 Wiki revision을 읽고, **A4-H2O/Meshroom D 원본 페이지 정체성과 제목 처리 결정**에서 이어간다.
- 이번 PR은 기록용이다. 사용자 승인이 필요한 조치를 `approved`로 기록하거나 실제 Wiki를 수정하지 않는다.
