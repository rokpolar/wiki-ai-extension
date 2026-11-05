# 문서 품질 감사 보고서 (2026-11-05)

공개 API를 읽기 전용으로 조회한 결과다. 위키와 DB는 바꾸지 않았다. 재현 명령과 판정 기준은 [문서 품질 감사](../wiki-audit.md)에 있다. 문서별 수정안은 [보완 계획](wiki-remediation-2026-11-05.md)에 있다.

- 실행: `audit-20261105T131316Z-8d2cf817`, 정책 `2026-11-01.1`, 스키마 `2026-10-28.1`
- 대상: 일반 문서 345건. 제품 322, 테스트 16, 일반 7
- 높음이 있는 문서 23건, 중간까지인 문서 297건
- 출처 접속 검사 없이 두 번 실행한 결과의 `findings_hash`가 같았다. 표의 수치는 출처 접속 검사를 포함한 실행 기준이다

## 결론

문서 대부분은 사양은 있지만 근거와 제품별 내용이 약하다. 사실 오류로 바로 확인되는 것은 많지 않다.

1. **구형 인포박스 문서가 가장 약하다.** 우선순위 상위는 Case·GPU 문서다. 정규화 사양이 없고 19건은 출처가 전혀 없다.
2. **대표 이미지가 비어 있다.** 제품 문서 294건에 사진이 없고, PSU는 78건 모두 없다. 이미지 작업 74건은 후보가 있어도 권리 확인이 끝나지 않아 멈춰 있다.
3. **출처 위치가 비어 있다.** 288건이 `본문 근거`만 적고 있고, 75건은 여러 모델이 같은 URL을 쓴다.
4. **치수 축 오류가 PSU 4건에 있다.** 공식 치수 대조 후 고칠 수 있다.
5. **본문이 반복된다.** 109건이 같은 문장 골격을 쓴다. CPU와 PSU에 몰려 있다.

## 문제 코드

| 코드 | 건수 |
|---|---|
| MISSING_RECOMMENDED_SPEC | 346 |
| INFOBOX_VALUE_NONSTANDARD | 325 |
| IMAGE_MISSING | 294 |
| SOURCE_LOCATOR_PLACEHOLDER | 288 |
| INFOBOX_FORMAT_NORMALIZABLE | 236 |
| BODY_REPEATED_SKELETON | 109 |
| BODY_CITATION_MISSING | 87 |
| BODY_THIN | 85 |
| SOURCE_SHARED_ACROSS_MODELS | 75 |
| PROJECTION_MISSING | 34 |
| IMAGE_RIGHTS_EVIDENCE_INSUFFICIENT | 23 |
| SOURCE_MISSING | 19 |
| NAME_MISMATCH | 17 |
| TEST_PAGE | 16 |
| VERSION_SCOPE_UNCLEAR | 11 |
| MISSING_MANUFACTURER | 10 |
| MISSING_CORE_SPEC | 7 |
| UNMARKED_TEST_PAGE | 6 |
| BODY_LANGUAGE_MIX | 6 |
| DIMENSION_AXIS_INVALID | 4 |
| INTERNAL_NOTE_EXPOSED | 2 |
| CATEGORY_ALIAS_DUPLICATE | 1 |
| BODY_EMPTY | 1 |

언어 혼합, 반복 문장, 버전 표현은 사람이 확인해야 하는 신호다. 본문 길이(`BODY_THIN`)는 참고 지표다.

## 검사 범위

| 문서 상태 | 건수 |
|---|---|
| excluded | 16 |
| issues | 328 |
| not_applicable | 1 |

`image_model`은 자동 판정하지 않아 사진이 있는 문서는 모두 미확인으로 남는다. 출처 링크 결과는 아래와 같다.

| 결과 | 문서 |
|---|---|
| not_applicable | 42 |
| not_checked | 152 |
| ok | 151 |

미확인 사유: `source_response_inconclusive` 152건

404·410으로 확정된 링크는 없었다.



## 우선순위 상위 문서

| 문서 | 범주 | 점수 | 높음 | 중간 |
|---|---|---|---|---|
| MSI GeForce RTX5080 16G INSPIRE 3X OC | gpu | 61 | 6 | 2 |
| Colorful RTX5070 mini | gpu | 60 | 6 | 2 |
| G.Skill Z5i Mini-ITX | case | 40 | 3 | 3 |
| Colorful iGame RTX5050 Ultra OC 8GB | gpu | 36 | 2 | 4 |
| LAOPENG LP-P6 | case | 36 | 2 | 4 |
| LIAN LI DAN B4-mATX | case | 36 | 3 | 3 |
| LAOPENG LP-P8 | case | 35 | 2 | 4 |
| DAN C4-SFX | case | 32 | 2 | 3 |
| Fractal Ridge | case | 30 | 2 | 2 |
| LIAN LI A3-mATX | case | 29 | 2 | 2 |
| Fractal North | case | 28 | 2 | 2 |
| NVIDIA RTX PRO 6000 Blackwell Workstation Edition | gpu | 28 | 2 | 2 |
| NVIDIA RTX PRO 5000 48GB Blackwell | gpu | 26 | 1 | 3 |
| NVIDIA RTX A4000 D6 16GB | gpu | 24 | 1 | 3 |
| SilverStone Extreme 850R Platinum | psu | 24 | 0 | 7 |
| SilverStone ST30SF | psu | 24 | 0 | 7 |
| SilverStone ST45SF | psu | 24 | 0 | 7 |
| ARSYLID M24 pro | case | 23 | 1 | 3 |
| LG 울트라기어 39GX950b | monitor | 22 | 1 | 3 |
| NVIDIA RTX PRO 5000 72GB Blackwell | gpu | 22 | 1 | 2 |
| 인텔 코어 Ultra7 270K Plus | cpu | 22 | 1 | 3 |
| ASUS TUF Gaming B850-PLUS WIFI | motherboard | 18 | 1 | 2 |
| CORSAIR SF1000 Platinum ATX 3.1 | psu | 18 | 1 | 2 |
| CORSAIR SF750 Platinum ATX 3.1 | psu | 18 | 1 | 2 |
| CORSAIR SF850 Platinum ATX 3.1 | psu | 18 | 1 | 2 |

## PSU 보완 우선순위

점수는 심각도 합이다. 조사 항목은 문서에 없는 칸과 본문 주제다. 값을 찾지 못하면 비워 둔다.

| 순위 | 문서 | 점수 | 빈 칸 | 본문에 없는 주제 |
|---|---|---|---|---|
| 1 | SilverStone Extreme 850R Platinum | 24 | 크기, 80PLUS, 커넥터, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 출시 시점·출시가, 제품군 버전 차이 |
| 2 | SilverStone ST30SF | 24 | 크기, 커넥터, 냉각팬/베어링, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 출시 시점·출시가 |
| 3 | SilverStone ST45SF | 24 | 크기, 커넥터, 냉각팬/베어링, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가 |
| 4 | CORSAIR SF1000 Platinum ATX 3.1 | 18 | - | 출시 시점·출시가, 제품군 버전 차이 |
| 5 | CORSAIR SF750 Platinum ATX 3.1 | 18 | - | 출시 시점·출시가 |
| 6 | CORSAIR SF850 Platinum ATX 3.1 | 18 | - | 출시 시점·출시가, 제품군 버전 차이 |
| 7 | SilverStone Extreme 500 Bronze | 18 | 크기, 커넥터, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 8 | SilverStone ST45SF-G | 18 | 크기, 커넥터, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 9 | SilverStone SX450-B | 18 | 크기, 커넥터, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 10 | SilverStone SX500-G | 18 | 크기, 커넥터, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 11 | SilverStone SX600-G | 18 | 크기, 커넥터, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 출시 시점·출시가, 제품군 버전 차이 |
| 12 | SilverStone SX650-G | 18 | 크기, 커넥터, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 13 | SilverStone SX700-G | 18 | 크기, 커넥터, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 14 | SilverStone SX700-PT | 18 | 크기, 커넥터, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 15 | SilverStone SX750 Platinum | 18 | 크기, 커넥터, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 출시 시점·출시가, 제품군 버전 차이 |
| 16 | SilverStone SX750-G | 18 | 크기, 커넥터, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 17 | FSP DAGGER PRO ATX 3.0 850W | 17 | 보증기간 | 팬 베어링·동작 방식, 제품 번호·SKU, 출시 시점·출시가, 제품군 버전 차이 |
| 18 | SilverStone Extreme 1000Rz Platinum | 15 | 80PLUS, 보증기간 | ATX 규격, 출시 시점·출시가, 제품군 버전 차이 |
| 19 | CORSAIR SF450 Gold | 14 | 크기, 커넥터, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 20 | CORSAIR SF600 Gold | 14 | 크기, 커넥터, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 21 | FSP DAGGER PRO 550W | 14 | 커넥터, 보증기간 | ATX 규격, PCIe 전원 규격, 제품 번호·SKU, 제품군 버전 차이 |
| 22 | FSP DAGGER PRO 650W | 14 | 커넥터, 보증기간 | ATX 규격, PCIe 전원 규격, 제품 번호·SKU, 제품군 버전 차이 |
| 23 | Phanteks Revolt SFX 650W Gold | 14 | 커넥터, 냉각팬/베어링 | ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 24 | Phanteks Revolt SFX 750W Gold | 14 | 커넥터, 냉각팬/베어링 | ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 25 | Phanteks Revolt SFX 750W Platinum | 14 | 커넥터, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 출시 시점·출시가, 제품군 버전 차이 |
| 26 | SilverStone SX300-B | 14 | 커넥터, 보증기간 | +12V 출력, ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 27 | Thermaltake Toughpower SFX Gold 450W | 14 | 크기, 보증기간 | ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 28 | Cooler Master V650 SFX Gold | 11 | 커넥터 | ATX 규격, PCIe 전원 규격 |
| 29 | Cooler Master V750 SFX Gold | 11 | 커넥터 |  |
| 30 | Cooler Master V850 SFX Gold | 11 | 커넥터 | +12V 출력, PCIe 전원 규격 |
| 31 | FSP DAGGER PRO 750W | 11 | 보증기간 | ATX 규격, 제품 번호·SKU, 제품군 버전 차이 |
| 32 | LIAN LI SP750 | 11 | 커넥터 | +12V 출력, ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 제품 번호·SKU, 제품군 버전 차이 |
| 33 | Seasonic FOCUS SGX (2021) 550W | 11 | 커넥터 | ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 34 | Seasonic FOCUS SGX (2021) 650W | 11 | 커넥터 | ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 35 | Seasonic FOCUS SGX (2021) 750W | 11 | 커넥터 | ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 36 | Seasonic FOCUS SPX (2021) 650W | 11 | 커넥터 | +12V 출력, ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 37 | Seasonic FOCUS SPX (2021) 750W | 11 | 커넥터 | +12V 출력, ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 38 | SilverStone Extreme 550Rz Gold | 11 | 보증기간 | ATX 규격, 팬 베어링·동작 방식, 제품군 버전 차이 |
| 39 | SilverStone Extreme 650Rz Gold | 11 | 보증기간 | ATX 규격, 팬 베어링·동작 방식, 제품군 버전 차이 |
| 40 | Thermaltake Toughpower SFX Gold 550W | 11 | 커넥터 | +12V 출력, ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 41 | Thermaltake Toughpower SFX Gold 750W ATX 3.0 | 11 | 보증기간 | 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 42 | Thermaltake Toughpower SFX Gold 850W ATX 3.0 | 11 | 보증기간 | 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 43 | ASRock Phantom Gaming PG-1000PSF | 9 | - | 팬 베어링·동작 방식, 제품군 버전 차이 |
| 44 | ASRock Phantom Gaming PG-850PSF | 9 | - | 팬 베어링·동작 방식, 제품군 버전 차이 |
| 45 | Antec SF850X | 9 | - | 팬 베어링·동작 방식, 제품 번호·SKU, 제품군 버전 차이 |
| 46 | Cooler Master V SFX Gold 750 ATX 3.1 | 9 | - | 팬 베어링·동작 방식, 제품군 버전 차이 |
| 47 | Cooler Master V SFX Gold 850 ATX 3.1 | 9 | - | 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 48 | Cooler Master V SFX Platinum 1100 ATX 3.1 | 9 | - | 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 49 | Cooler Master V SFX Platinum 1300 230V ATX 3.1 | 9 | - | 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 50 | FSP DAGGER PM 1000W | 9 | - | 팬 베어링·동작 방식, 제품군 버전 차이 |
| 51 | FSP DAGGER PM 850W | 9 | - | 팬 베어링·동작 방식, 제품군 버전 차이 |
| 52 | LIAN LI SP1000P Platinum | 9 | - | 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 53 | LIAN LI SP750 V2 Gold | 9 | - | 팬 베어링·동작 방식, 제품 번호·SKU, 출시 시점·출시가 |
| 54 | LIAN LI SP850 V2 Gold | 9 | - | 팬 베어링·동작 방식, 제품 번호·SKU, 출시 시점·출시가 |
| 55 | LIAN LI SP850P Platinum | 9 | - | 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 56 | NZXT C850 SFX Gold ATX 3.1 | 9 | - | 팬 베어링·동작 방식, 제품군 버전 차이 |
| 57 | Phanteks Revolt SFX 850W Platinum | 9 | - | +12V 출력, PCIe 전원 규격, 출시 시점·출시가, 제품군 버전 차이 |
| 58 | Thermaltake Toughpower SFX Platinum 1000W | 9 | - | 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 59 | Thermaltake Toughpower SFX Platinum 750W | 9 | - | 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 60 | Thermaltake Toughpower SFX Platinum 850W | 9 | - | 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 61 | CORSAIR SF450 Platinum ATX 2.4 | 8 | - | PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가 |
| 62 | CORSAIR SF600 Platinum ATX 2.4 | 8 | - | PCIe 전원 규격, 출시 시점·출시가 |
| 63 | CORSAIR SF750 Platinum ATX 2.4 | 8 | - | 출시 시점·출시가 |
| 64 | Cooler Master V SFX Gold 750 ATX 3.0 | 8 | - |  |
| 65 | Cooler Master V SFX Gold 850 ATX 3.0 | 8 | 보증기간 | 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 66 | Cooler Master V SFX Platinum 1100 ATX 3.0 | 8 | - | 팬 베어링·동작 방식, 제품군 버전 차이 |
| 67 | EVGA SuperNOVA 450 GM | 8 | - | ATX 규격, PCIe 전원 규격, 출시 시점·출시가, 제품군 버전 차이 |
| 68 | EVGA SuperNOVA 550 GM | 8 | - | ATX 규격, PCIe 전원 규격, 출시 시점·출시가, 제품군 버전 차이 |
| 69 | EVGA SuperNOVA 650 GM | 8 | - | ATX 규격, PCIe 전원 규격, 출시 시점·출시가, 제품군 버전 차이 |
| 70 | EVGA SuperNOVA 750 GM | 8 | - | ATX 규격, PCIe 전원 규격, 출시 시점·출시가, 제품군 버전 차이 |
| 71 | EVGA SuperNOVA 850 GM | 8 | - | ATX 규격, PCIe 전원 규격, 출시 시점·출시가, 제품군 버전 차이 |
| 72 | FSP DAGGER PRO 12VO 750W | 8 | 커넥터 | ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 제품 번호·SKU, 출시 시점·출시가, 제품군 버전 차이 |
| 73 | FSP SFX PRO 350W | 8 | 보증기간 | ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 74 | FSP SFX PRO 450W | 8 | 보증기간 | ATX 규격, PCIe 전원 규격, 팬 베어링·동작 방식, 출시 시점·출시가, 제품군 버전 차이 |
| 75 | LIAN LI SP850 | 8 | - | ATX 규격, 팬 베어링·동작 방식, 제품 번호·SKU, 출시 시점·출시가, 제품군 버전 차이 |
| 76 | Thermaltake Toughpower SFX Gold 650W | 8 | - | +12V 출력, ATX 규격, PCIe 전원 규격, 출시 시점·출시가, 제품군 버전 차이 |
| 77 | FSP DAGGER PRO ATX 3.1 750W | 6 | - | 팬 베어링·동작 방식, 제품 번호·SKU, 출시 시점·출시가 |
| 78 | Be quiet! SFX Power 3 450W | 5 | - | ATX 규격, PCIe 전원 규격, 제품 번호·SKU, 출시 시점·출시가, 제품군 버전 차이 |

## 정리 대상

위키에는 쓰지 않았다. 삭제하지 않고 목록으로만 둔다.

- 표시된 테스트 문서 16건: TestCPU, TestCPU쿨러, TestDRAM, TestFan, TestGPU, TestLaptop, TestMiniPC, TestMonitor, TestMotherboard, TestPSU, TestSSD, TestTabletPC, Testcpu2, Test잡템, 테스트, 테스트 메인보드. 제품 검색과 필터에서 이미 빠진다. `분류:CPU` 등 실제 분류에 남아 있어 분류 목록에는 보인다.
- 표시 없는 테스트성 문서: AutoDocs 연결 테스트, CsrfTestPage10, 김테스트(SF작가), 파이프라인테스트, 폼검증 테스트케이스, 후기 틀 테스트.
- 분류 중복: `Be quiet! SFX Power 3 450W`에 `분류:PSU`와 `분류:파워서플라이`가 함께 있다. `분류:파워서플라이`를 쓰는 문서는 이 1건뿐이다.
- 파일: 34개 중 설명이 빈 문서가 25개, 권리 정보로 보이는 내용이 있는 문서가 5개다. 증빙 부족이며 권리가 없다는 뜻은 아니다.

## 운영 데이터 (2026-11-05 읽기 전용 조회)

- Work: 대기 12건, 게시 2건. 대기 12건은 Intel 12세대 CPU이며 모두 다른 경로의 게시 revision이 있다.
- 비공개 초안 12건: 게시·승인·게시 시도 기록이 없다. 초안에만 있는 정보는 문서당 Intel 사양 페이지 URL 1개다.
- 이미지 작업 74건: 전부 PSU. 후보 보유 73건, 권리 `needs_review` 74건, 모델 `rejected` 6건. 중복은 `Be Quiet` 1쌍이다.
- 처리 worker가 없어 `pending`은 저절로 줄지 않는다.
