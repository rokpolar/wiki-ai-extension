# 문서 보완 계획 (2026-11-05)

아래 변경안은 위키에 적용되지 않았다. 문서별 승인 후 `prepare_document`부터 시작하는 게시 흐름으로 적용한다. 그 과정에서 표준 표기와 정규화 사양이 생성되고 최신 revision을 다시 확인한다.

외부 자료는 사실 확인에만 썼고 문장은 새로 작성했다. 수정안을 감사 검사로 다시 돌려 높음 문제가 남는지 확인했다. 정규화 사양과 대표 이미지 관련 항목, Case·GPU의 표기 항목은 게시 단계에서 처리되므로 남아 있다.

| 문서 | 상태 | 이유 |
|---|---|---|
| MSI GeForce RTX5080 16G INSPIRE 3X OC | 승인 전 재확인 필요 | 인포박스 이름이 `INSPIRE`로 줄어 있고 제조사, GPU 핵심 사양, 출처가 없다. |
| Colorful RTX5070 mini | 승인 후 적용 가능 | 제조사와 칩셋이 없고 본문과 출처가 없다. 대상은 흰색 Mini W OC로 확인했다. |
| Fractal Ridge | 승인 후 적용 가능 | 라이저 수정 전후가 구분되지 않고 제조사와 출처가 없다. |
| DAN C4-SFX | 승인 후 적용 가능 | V1과 V2가 섞여 있고 인포박스가 어느 버전인지 표시되지 않는다. |
| LAOPENG LP-P6 | 사용자 판단 필요 | 중국어, 영어, 한국어가 섞여 있고 GPU 호환성 주장이 충돌한다. 출처가 없다. |
| Fractal North | 승인 후 적용 가능 | 출처가 없고 본문이 일반적이며 PSU 설명에 번역 오류가 있다. |

## MSI GeForce RTX5080 16G INSPIRE 3X OC

- 상태: **승인 전 재확인 필요**
- 기준 revision: 104
- 문제: 인포박스 이름이 `INSPIRE`로 줄어 있고 제조사, GPU 핵심 사양, 출처가 없다.

출처:

- [MSI 공식 사양(직접 조회 실패)](https://www.msi.com/Graphics-Card/GeForce-RTX-5080-16G-INSPIRE-3X-OC/Specification)
- [유통사 사양](https://www.memoryexpress.com/Products/MX00132606)

미확인 사항:

- MSI 공식 사양 페이지는 자동 조회가 거부되어 직접 읽지 못했다. 코어 수, 클럭, 메모리, 전원 값은 검색 결과 요약과 유통사 정보 기준이므로 적용 전에 사람이 공식 페이지와 대조해야 한다.
- 기존 크기 288 x 112 x 50 mm 중 길이 288 mm만 다른 자료로 확인했다. 폭과 두께는 공식 대조가 필요하다.
- 출시일과 출시가격은 비워 둔다.

판단 필요:

- 문서 제목을 공식 표기 `MSI GeForce RTX 5080 16G INSPIRE 3X OC`로 옮길지 정해야 한다.

<details><summary>변경안 diff</summary>

```diff
--- 현재
+++ 수정안
@@ -1,12 +1,12 @@
 {{GPU
-|이름=INSPIRE
+|이름=MSI GeForce RTX 5080 16G INSPIRE 3X OC
 |사진=
-|제조사=
-|칩셋제조사=
-|칩셋명=
-|클럭=
-|코어 수=
-|메모리=
-|메모리 버스=
-|인터페이스=
+|제조사=MSI
+|칩셋제조사=NVIDIA
+|칩셋명=GeForce RTX 5080
+|클럭=2640 MHz (Boost) / 2655 MHz (Extreme Performance)
+|코어 수=10752
+|메모리=16GB GDDR7
+|메모리 버스=256bit
+|인터페이스=PCIe 5.0
 |크기=288 x 112 x 50 mm
@@ -18,2 +18,9 @@
 
-INSPIRE는 소형 폼 팩터(SFF) GeForce 그래픽 카드로, 현대적인 몬드리안 격자 디자인으로 현대 미술과 첨단 기술을 결합하여 창의성을 영감주고 생산성을 향상시킵니다. 이 카드는 고성능을 유지하면서도 작은 부피에 장착 가능하며, HDCP와 G‑SYNC 기술을 지원하고 DirectX 12 Ultimate, OpenGL 4.6, 최대 4대 디스플레이, 7680×4320 해상도를 지원합니다. 전력 소모는 360W이며, 권장 전원 공급 장치는 850W이며, 카드 크기는 288×112×50 mm, 무게는 950 g(패키지 1437 g)입니다.
+== 개요 ==
+'''MSI GeForce RTX 5080 16G INSPIRE 3X OC'''는 MSI의 INSPIRE 라인에 속하는 GeForce RTX 5080 그래픽 카드다. 제품 번호는 G5080-16I3C이며, 3팬 구성에 길이 288 mm로 소형 시스템을 겨냥한다.
+
+== 상세 ==
+기본 부스트 클럭은 2640 MHz이고 MSI Center의 Extreme Performance 모드에서 2655 MHz로 동작한다. 16GB GDDR7 메모리를 30 Gbps, 256비트 버스로 사용한다. 전원은 16핀 커넥터 하나로 받으며 제조사는 850 W 이상의 ATX 3.1 파워서플라이를 권장한다. 출력 단자는 HDMI 2.1b 1개와 DisplayPort 2.1b 3개다.
+
+== 각주 ==
+* [https://www.msi.com/Graphics-Card/GeForce-RTX-5080-16G-INSPIRE-3X-OC/Specification MSI 공식 사양]
```

</details>

## Colorful RTX5070 mini

- 상태: **승인 후 적용 가능**
- 기준 revision: 77
- 문제: 제조사와 칩셋이 없고 본문과 출처가 없다. 사용자 확인으로 대상은 흰색 Mini W OC로 정했다.

출처:

- [Guru3D](https://www.guru3d.com/story/colorful-unveils-white-rtx-5070-igame-mini-w-oc-for-sff/)
- [FunkyKit](https://www.funkykit.com/news/pc-computers/colorful-releases-igame-rtx-5070-mini-oc-series-white-edition/)
- [Netcodex 판매 정보](https://netcodex.ph/product/colorful-igame-geforce-rtx-5070-mini-w-oc-12gb-gddr7-white-edition-colorful-igame-geforce-rtx5070-mini-w-oc-12gb-v/)

미확인 사항:

- Colorful 공식 페이지는 읽지 못했다. 기사 2건과 판매 정보가 클럭, 코어 수, 메모리, 크기, 단자에서 일치한다.
- TDP 250 W와 권장 파워 650 W, 메모리 버스, SKU `RTX5070 MINI W OC 12GB-V`는 판매 정보에서만 확인했다. 기사 2건은 250 W를 커넥터 입력 정격으로 적었다.
- 인터페이스, 출시일, 출시가격은 비워 둔다.

제목은 `Colorful RTX5070 mini`로 유지하기로 했다. 인포박스 이름은 정식 제품명을 쓰므로 감사의 `NAME_MISMATCH`는 알고 남겨 두는 항목이다.

<details><summary>변경안 diff</summary>

```diff
--- 현재
+++ 수정안
@@ -1,10 +1,10 @@
 {{GPU
-|이름=GeForce RTX 5070
+|이름=Colorful iGame GeForce RTX 5070 Mini W OC 12GB
 |사진=
-|제조사=
-|칩셋제조사=
-|칩셋명=
+|제조사=Colorful
+|칩셋제조사=NVIDIA
+|칩셋명=GeForce RTX 5070
 |클럭=2325MHz (Base) / 2557MHz (Boost)
 |코어 수=6144
-|메모리=12GB
+|메모리=12GB GDDR7
 |메모리 버스=192bit
@@ -17 +17,12 @@
 }}
+
+== 개요 ==
+'''Colorful iGame GeForce RTX 5070 Mini W OC 12GB'''는 길이 180 mm, 2슬롯 두께의 흰색 GeForce RTX 5070 그래픽 카드다. 검정 iGame RTX 5070 Mini OC와 같은 사양의 흰색 제품으로 2026년 1월에 공개되었다.
+
+== 상세 ==
+팬 하나로 냉각하며 저부하에서 팬이 멈춘다. 전원은 250 W 입력 정격의 16핀 12V-2x6 커넥터로 받는다. 12GB GDDR7 메모리는 192비트 버스, 28 Gbps로 동작한다. 출력 단자는 DisplayPort 2.1b 3개와 HDMI 2.1b 1개다. 유통 정보의 무게는 0.85 kg이다.
+
+== 각주 ==
+* [https://www.guru3d.com/story/colorful-unveils-white-rtx-5070-igame-mini-w-oc-for-sff/ Guru3D, 흰색 iGame RTX 5070 Mini W OC 공개]
+* [https://www.funkykit.com/news/pc-computers/colorful-releases-igame-rtx-5070-mini-oc-series-white-edition/ FunkyKit, iGame RTX 5070 Mini OC 흰색 제품]
+* [https://netcodex.ph/product/colorful-igame-geforce-rtx-5070-mini-w-oc-12gb-gddr7-white-edition-colorful-igame-geforce-rtx5070-mini-w-oc-12gb-v/ Netcodex 판매 정보]
```

</details>

## Fractal Ridge

- 상태: **승인 후 적용 가능**
- 기준 revision: 208
- 문제: 라이저 수정 전후가 구분되지 않고 제조사와 출처가 없다.

출처:

- [공식 사양](https://www.fractal-design.com/products/cases/ridge/ridge/black/)
- [라이저 공지](https://www.fractal-design.com/news/ridge-riser-card-pcie-4-0/)
- [지원 문서](https://support.fractal-design.com/support/solutions/articles/4000188965-ridge)

미확인 사항:

- 제조사 공지의 날짜 표기는 `일-월-연`으로 해석했다.
- 기존 문서의 SSD 장착 시 GPU 325 mm, 높이 137 mm, 측면 팬 없을 때 두께 82 mm, 라디에이터 280 mm는 공식 사양 페이지에서 확인하지 못해 수정안에서 뺐다.
- 기존 전면 단자 표기(USB 3.1 Gen 2)와 공식 표기(20 Gbps)가 다르다. 수정안은 현재 공식 표기를 따랐고, 초기 SKU도 같은지는 확인하지 못했다.
- 공식 표기 L×W×H를 W×D×H 표준으로 옮기는 방법을 정해야 한다.

<details><summary>변경안 diff</summary>

```diff
--- 현재
+++ 수정안
@@ -1,7 +1,10 @@
 {{Case
-|사이즈=Vertical 374 × 395.4 × 110 mm, Horizontal 360 × 115 × 375 mm (발 foot 제외 355 × 375 × 94.6 mm)
-|재질=Steel side panels
+|이름=Fractal Design Ridge
+|제조사=Fractal Design
+|사이즈=374 × 110 × 395.4 mm (L×W×H)
+|부피=12.6 L
+|재질=스틸 측면 패널, 패브릭 전면, CNC 가공 알루미늄 프레임
 |CPU 높이=70 mm
-|GPU 크기=325 mm (SSD 장착 시) / 335 mm (비 SSD), 125 mm (상단 팬 설치 시) / 137 mm (미설치), 57 mm (2×140 mm 팬 설치 시) / 82 mm (사이드 팬 미설치)
-|PCIe 슬롯=3-slot
+|GPU 크기=길이 335 mm, 폭 125 mm, 두께 57 mm
+|PCIe 슬롯=3
 |메인보드 호환=m-ITX
@@ -12,12 +15,28 @@
 == 개요 ==
-이 케이스는 2.5" 드라이브 4개와 5.25" 드라이브 0개를 지원하며, 3개의 확장 슬롯을 제공한다. m-ITX 마더보드와 SFX, SFX-L 전원 공급을 호환한다. 전면 인터페이스는 USB 3.1 Gen 2 Type‑C 1개, USB 3.0 2개, 오디오/마이크 콤보 잭, 전원 버튼, 전원 LED를 포함한다. 총 팬 마운트는 2×120/140 mm와 3×80 mm이며, 사이드 팬 2×120/140 mm(2×PWM Aspect 140 mm 포함), 상단 팬 3×80 mm(미포함), 측면 라디에이터 120 mm(길이 175 mm 이하 GPU 장착 시) 또는 280 mm(GPU 미장착 시)이다. 파워서플라이 최대 길이는 SFX‑L 130 mm이며, GPU 최대 길이는 SSD 장착 시 325 mm, 비 SSD 장착 시 335 mm, 최대 높이 125 mm(상단 팬 설치 시) 또는 137 mm(미설치), 최대 두께 57 mm(2×140 mm 팬 설치 시) 또는 82 mm(사이드 팬 미설치)이다. CPU 쿨러 최대 높이 70 mm이며, 케이스 무게는 4.3 kg이다.
+'''Fractal Design Ridge'''는 m-ITX 메인보드와 SFX·SFX-L 파워서플라이를 쓰는 12.6 L 슬림 케이스다. 초기 제품과 이후 제품은 동봉된 PCIe 라이저가 다르므로 구입 전에 SKU를 확인해야 한다.
+
+== 라이저 버전 ==
+초기 라이저는 일부 구성에서 PCIe 4.0으로 동작할 때 호환성 문제가 확인되었다. 제조사는 2023년 1월 이를 공지하고, 해결 전까지 메인보드 BIOS에서 PCIe 3.0으로 설정하도록 안내했다.
+
+{| class="wikitable"
+! 구분 !! 검정 !! 흰색 !! 라이저
+|-
+| 초기 제품 || FD-C-RID1N-01 || FD-C-RID1N-02 || 초기 라이저. 일부 구성에서 PCIe 3.0 설정 필요
+|-
+| 이후 제품 || FD-C-RID1N-11 || FD-C-RID1N-12 || 수정 라이저 동봉
+|}
+
+SKU는 왼쪽 측면 패널 안쪽이나 제품 상자에서 확인한다. 라이저만 보면 수정 카드는 왼쪽에 Fractal이 인쇄되어 있고 초기 카드에는 없다. 초기 라이저로 문제를 겪는 사용자는 제조사 지원 메일로 수정 라이저를 요청할 수 있다. PCIe 5.0을 지원하는 GPU와 메인보드를 쓸 때는 슬롯을 PCIe 4.0으로 설정하도록 안내되어 있다.
 
 == 특징 ==
-* 전면 인터페이스: USB 3.1 Gen 2 Type‑C 1개, USB 3.0 2개, 콤보 오디오/마이크 잭, 전원 버튼, 전원 LED
-* 팬 구성: 사이드 팬 2×120/140 mm(2×PWM Aspect 140 mm 포함), 상단 팬 3×80 mm(미포함), 총 팬 마운트 2×120/140 mm + 3×80 mm
-* GPU 사양: 길이 325 mm(SSD 장착 시) 또는 335 mm(비 SSD), 높이 125 mm(상단 팬 설치 시) 또는 137 mm(미설치), 두께 57 mm(2×140 mm 팬 설치 시) 또는 82 mm(사이드 팬 미설치)
-* 메인보드 호환: m-ITX
-* 파워서플라이 호환: SFX, SFX‑L
-* 케이스 크기: Vertical 374 × 395.4 × 110 mm, Horizontal 360 × 115 × 375 mm(발 foot 제외 355 × 375 × 94.6 mm)
-* 무게: 4.3 kg
-* 재질: Steel side panels
+* GPU: 최대 길이 335 mm, 폭 125 mm, 두께 57 mm
+* 냉각: 측면 2 × 120/140 mm 팬(Aspect 14 PWM 2개 포함), 상단 3 × 80 mm 팬, 측면 120 mm 라디에이터
+* 파워서플라이: 최대 길이 130 mm
+* 전면 단자: USB Type-A 5 Gbps 2개, USB Type-C 20 Gbps 1개, 오디오·마이크 콤보 잭
+* 저장 장치: 2.5인치 4개
+* 무게: 4.3 kg
+
+== 각주 ==
+* [https://www.fractal-design.com/products/cases/ridge/ridge/black/ Fractal Design Ridge PCIe 4.0 Black 공식 사양]
+* [https://www.fractal-design.com/news/ridge-riser-card-pcie-4-0/ Fractal Design, Ridge 라이저 카드 공지]
+* [https://support.fractal-design.com/support/solutions/articles/4000188965-ridge Fractal Design 지원 문서]
```

</details>

## DAN C4-SFX

- 상태: **승인 후 적용 가능**
- 기준 revision: 153
- 문제: V1과 V2가 섞여 있고 인포박스가 어느 버전인지 표시되지 않는다.

출처:

- [제조사 사양표](https://www.dan-cases.com/c4sfx_spec.html)

미확인 사항:

- V1 사양은 변경 이력의 크기, 부피, I/O 위치만 확인했다. 다른 V1 값은 적지 않았다.
- `dancases.com`은 내용이 비어 있어 `dan-cases.com` 사양표를 썼다. 포럼에는 다른 수치도 있으나 제조사 표를 우선했다.
- 기존 본문의 상단/후면 팬 설명, 내부 Type-C 표기는 사양표와 달라 고쳤다.
- 한 문서 안의 버전은 정책상 정규화 `revisions`에도 기록해야 한다. 게시 흐름에서 함께 생성한다.

<details><summary>변경안 diff</summary>

```diff
--- 현재
+++ 수정안
@@ -1,8 +1,11 @@
 {{Case
-|사이즈=246 (H) x 166 (W) x 340 mm(D)
-|부피=13.88 L
+|이름=DAN C4-SFX
+|제조사=DAN Cases
+|사이즈=166 × 340 × 246 mm (W×D×H), V2 기준
+|부피=13.88 L (V2)
+|재질=1.5 mm 알루미늄, 1.2 mm 스틸
 |CPU 높이=145 mm
-|수냉=240/280 mm radiator
-|GPU 크기=3.7 Slot, 138 mm height, 72 mm width, 336 mm length
-|PCIe 슬롯=3.7 Slot
+|수냉=240/280 mm 라디에이터
+|GPU 크기=3.7 슬롯, 높이 138 mm, 폭 72 mm, 길이 336 mm
+|PCIe 슬롯=3.7 슬롯
 |메인보드 호환=Mini-ITX, DTX, Deep-ITX
@@ -13,18 +16,28 @@
 == 개요 ==
-V2 케이스는 높이 246 mm, 가로 166 mm, 깊이 340 mm이며 부피 13.88 L, 무게 3 kg으로 V1(253 mm × 166 mm × 350 mm, 14.70 L)보다 작아졌습니다. 내부 구조가 수정되어 CPU 에어플로우 터널이 추가되고 상단 I/O가 전면 I/O로 변경되었습니다.
+'''DAN C4-SFX'''는 DAN Cases의 소형 케이스다. 이 문서의 인포박스는 현재 제조사 사양표에 실린 V2 기준이다. 공통 사양과 버전별 차이는 아래에 나눠 적는다.
+
+== 버전별 사양 ==
+{| class="wikitable"
+! 구분 !! V1 !! V2
+|-
+| 크기 (H × W × D) || 253 × 166 × 350 mm || 246 × 166 × 340 mm
+|-
+| 부피 || 14.70 L || 13.88 L
+|-
+| 전원 버튼·단자 위치 || 상단 || 전면
+|-
+| 내부 구조 || 초기 설계 || CPU 에어플로 터널 추가, 내부 구조 변경, 받침 높이 축소
+|}
 
 == 특징 ==
-- **사이즈**: 246 (H) × 166 (W) × 340 (D) mm, 부피 13.88 L, 무게 3 kg.
-- **부피 감소**: V1 대비 약 6 % 감소.
-- **높이 감소**: 253 mm → 246 mm.
-- **I/O 위치 변경**: 상단 I/O → 전면 I/O.
-- **CPU 에어플로우 터널**: 내부 공기 흐름 설계 개선.
-- **마더보드 호환**: Mini-ITX, DTX, Deep-ITX.
-- **파워서플라이**: SFX, SFX‑L.
-- **GPU 지원**: 3.7 슬롯, 최대 336 mm 길이, 138 mm 높이, 72 mm 너비.
-- **워터쿨링**: 240/280 mm 라디에이터 지원.
-- **스토리지**: 2 × 2.5″ SSD/HDD.
-- **팬**: 2 × 120/140 mm 상단/후면, 1 × 92 mm 후면 팬.
-- **전면 포트**: 2 × USB 3.2 gen2 Type‑C (internal).
-- **재질**: 1.5 mm 알루미늄·1.2 mm 스틸.
-- **색상**: 아노다이드 블랙/실버 외관, 매트 블랙 내부.
+V2 기준이다.
+* 받침 포함 크기: 260 (H) × 166 (W) × 342 (D) mm
+* 무게: 3 kg
+* 팬: 상단 2 × 120/140 mm, 측면 2 × 120/140 mm, 후면 공기 터널 92 mm 1개
+* 라디에이터: 240/280 mm, 최대 330 × 145 × 45 mm
+* 저장 장치: 2.5인치 2개
+* 전면 단자: USB 3.2 Gen 2 Type-C 2개
+* 색상: 외부 아노다이즈드 블랙 또는 실버
+
+== 각주 ==
+* [https://www.dan-cases.com/c4sfx_spec.html DAN Cases C4-SFX 사양표와 변경 이력]
```

</details>

## LAOPENG LP-P6

- 상태: **사용자 판단 필요**
- 기준 revision: 302
- 문제: 중국어, 영어, 한국어가 섞여 있고 GPU 호환성 주장이 충돌한다. 출처가 없다.

출처:

- 찾지 못했다


미확인 사항:

- 공식 자료나 신뢰할 수 있는 출처를 찾지 못했다. 수정안은 기존 문장의 언어만 고친 것이고 사실 검증이 아니다.
- GPU 호환 문장과 쿨러 예시(`레일`, `구주`, `아스트`)는 번역이 불명확해 뺐다. 원문을 알면 제품명을 복원할 수 있다.
- `150 배`는 뜻을 확정할 수 없어 뺐다.
- 5060 LP 호환성은 장착 사례나 제조사 자료가 있어야 쓸 수 있다.

판단 필요:

- 출처 없이 표현만 고칠지, 판매 페이지나 원문 자료를 받은 뒤 고칠지 정해야 한다.
- 제목 `LP-P6`와 이름 `LP-P6 V2` 중 어느 쪽이 맞는지, 초기형이 따로 있는지 정해야 한다.

<details><summary>변경안 diff</summary>

```diff
--- 현재
+++ 수정안
@@ -1,9 +1,10 @@
 {{Case
-|이름=LP-P6 V2
-|사이즈=234x108x232mm
-|재질=6061铝合金
-|CPU 높이=82mm
-|GPU 크기=GPU 길이 미확인; 4060LP 모델명 기재, 5060LP 호환성 미확인 (LP-P6 V2)
+|이름=LAOPENG LP-P6 V2
+|제조사=LAOPENG
+|사이즈=234 × 108 × 232 mm
+|재질=6061 알루미늄 합금
+|CPU 높이=82 mm
+|GPU 크기=
 |메인보드 호환=ITX/DTX
-|파워서플라이 호환=Flex 1U 170mm
+|파워서플라이 호환=Flex 1U 170 mm
 |사진=7498.jpg
@@ -12,12 +13,10 @@
 == 개요 ==
-LP-P6 V2는 234 mm × 108 mm × 232 mm 크기의 미니塔型 케이스로, 5.8 L 용량과 1.8 kg 무게를 갖춘 6061 알루미늄 합금으로 제작되었습니다. 표면은 150 배 모래blast 안odizing 처리되어 있으며, ITX/DTX 메인보드와 82 mm 고도 CPU 쿨러를 지원합니다.
+'''LAOPENG LP-P6 V2'''는 234 × 108 × 232 mm 크기, 약 5.8 L 용량의 소형 타워형 케이스다. 무게는 1.8 kg이며 6061 알루미늄 합금에 샌드블라스트와 아노다이징으로 표면을 처리했다. ITX·DTX 메인보드와 높이 82 mm까지의 CPU 쿨러를 지원한다.
 
 == 특징 ==
-* 메인보드 유형: ITX/DTX 지원  
-* CPU cooler: 최대 82 mm 높이, 호환 가능한 쿨러로는 레일 AXP120X67, 구주 AN600, 아스트 IS-67‑XT 등 12025 mm 두께 쿨러도 가능  
-* GPU 지원: 기존 사양표에는 4060LP/5060LP라는 모델명이 기재되어 있었으나, 본문에는 5060LP 장착 불가라는 설명도 있어 서로 충돌합니다. 이 문서의 제품명은 LP-P6 V2입니다. 해당 버전의 제조사 사양이나 장착 시험 출처를 확인하기 전까지 5060LP 호환성과 GPU 최대 길이는 미확인으로 처리합니다. 모델명은 GPU 길이(mm)가 아닙니다.  
-* 전원: Flex 1U 전원 170 mm 이내, 전원선은 기본적으로 정방향, 일부는 역방향 필요  
-* 팬: 상단 9215 × 1, 후면 4030 × 3, 8025 팬 2개 장착 가능 (GPU 장착 시)  
-* 저장: 상단 팬 아래 2 × 2.5 인치 SSD(7 mm 이하) 및 GPU 밑 2 × 2.5 인치 SSD 지원  
-* 케이스 부품: 1U 전원 연장선(정방향 기본, 일부 역방향 필요), 구리 테일, 전원 브래킷, 케이스 발판, 케이블 ties, 케이블 정리용 블랙 케이블 등  
-* 배선 길이: 정방향 설치 시 CPU 33 cm, 메인보드 17 cm, GPU 7 cm(16.5 cm 여유); 역방향 설치 시 CPU 41 cm, 메인보드 26 cm, GPU 9 cm
+* 메인보드: ITX, DTX
+* CPU 쿨러: 최대 높이 82 mm. 12025 규격 두께의 쿨러도 장착할 수 있다고 소개된다.
+* 전원: Flex 1U 규격, 길이 170 mm 이내. 전원 연장선은 기본 정방향이며 구성에 따라 역방향이 필요할 수 있다.
+* 팬: 상단 9215 1개, 후면 4030 3개. GPU 장착 시 8025 팬 2개 추가 가능
+* 저장 장치: 상단 팬 아래 7 mm 이하 2.5인치 SSD 2개, GPU 아래 2.5인치 SSD 2개
+* 배선 길이: 정방향 설치 시 CPU 33 cm, 메인보드 17 cm, GPU 7 cm(여유 16.5 cm), 역방향 설치 시 CPU 41 cm, 메인보드 26 cm, GPU 9 cm
```

</details>

## Fractal North

- 상태: **승인 후 적용 가능**
- 기준 revision: 228
- 문제: 출처가 없고 본문이 일반적이며 PSU 설명에 번역 오류가 있다.

출처:

- [공식 사양](https://www.fractal-design.com/products/cases/north/north/)

미확인 사항:

- 제조사 페이지에서 확인한 것은 Chalk White 메시 제품뿐이다. 강화유리형의 값은 비교하지 못했다.
- 유통사 자료의 CPU 쿨러 170 mm(브래킷 없음 또는 강화유리형)는 공식 표에서 확인하지 못해 뺐다.
- 제목 `Fractal North`와 제조사 표기 `Fractal Design North`를 맞출지는 다른 Fractal 문서와 함께 정해야 한다.

<details><summary>변경안 diff</summary>

```diff
--- 현재
+++ 수정안
@@ -1,6 +1,9 @@
 {{Case
-|사이즈=447 x 215 x 469 mm
-|재질=메시, 스틸
-|CPU 높이=145 mm (팬 브래킷) / 170 mm (와/o)
-|GPU 크기=355 mm (전면 팬 장착) / 300 mm (360 mm 라디에이터 장착)
+|이름=Fractal Design North
+|제조사=Fractal Design
+|사이즈=447 × 215 × 469 mm (L×W×H)
+|부피=42 L
+|재질=메시 왼쪽 패널, 스틸 오른쪽 패널, 원목 전면 바
+|CPU 높이=145 mm (Mesh)
+|GPU 크기=355 mm, 360 mm 전면 라디에이터 사용 시 300 mm
 |PCIe 슬롯=7
@@ -12,10 +15,16 @@
 == 개요 ==
-이 케이스는 ATX 규격을 따르며, ATX, mATX, Mini-ITX 메인보드를 지원한다. 전면에는 USB‑C 3.1 Gen 2 포트와 USB 3.0 포트, 오디오·마이크 단자가 배치되어 있다. 풍량과 냉각을 위해 다양한 팬 마운트와 라디에이터 마운트 옵션을 제공한다.
+'''Fractal Design North'''는 ATX, Micro ATX, Mini-ITX 메인보드를 지원하는 42 L 미드타워 케이스다. 전면에 오크 또는 월넛 원목 바를 사용한 것이 외형의 특징이다.
+
+== 버전별 차이 ==
+측면 패널에 따라 메시형과 강화유리형이 있다. 이 문서의 수치는 제조사의 North Chalk White(FD-C-NOR1C-03, 메시 패널) 사양이다. CPU 쿨러 높이 145 mm는 이 제품의 제조사 사양값이다.
 
 == 특징 ==
-* 상단, 후면, 사이드에 다양한 팬 크기의 팬을 추가로 설치할 수 있는 유연한 구성을 지원한다.
-* 전면 라디에이터는 최대 길이까지 확장 가능하고, 상단과 후면에도 라디에이터 마운트가 가능하다.
-* 그래픽카드 길이는 전면 팬과 라디에이터 구성에 따라 충분히 큰 모델을 수용한다.
-* CPU 쿨러 높이는 팬 브래킹을 사용하면 충분한 여유를 제공한다.
-* 전원 공급 장치는 1베이와 2베이 HDD 마운트를 모두 지원한다.
-* 케이스 무게는 가벼운 편이며, 좌측 면판은 메시 소재, 우측 면판은 스틸로 제작되어 디자인과 내구성을 겸비한다.
+* 냉각: 전면 3 × 120 또는 2 × 140 mm 팬(Aspect 14 PWM 2개 포함), 상단 2 × 120/140 mm, 측면 2 × 120/140 mm, 후면 120 mm
+* 라디에이터: 전면 최대 360 mm, 상단 최대 240 mm, 후면 120 mm
+* 파워서플라이: 최대 길이 255 mm
+* 전면 단자: USB Type-A 5 Gbps 2개, USB Type-C 20 Gbps 1개, 오디오 잭, 마이크 잭
+* 저장 장치: 2.5인치 전용 2개, 3.5/2.5인치 겸용 2개
+* 무게: 7.6 kg
+
+== 각주 ==
+* [https://www.fractal-design.com/products/cases/north/north/ Fractal Design North 공식 사양]
```

</details>

## PSU 크기 오류 4건

상태: **승인 전 재확인 필요**. 제조사 페이지에서 축이 표시된 치수를 확인하지 못했다. Corsair 제품 페이지에는 치수가 없고 FSP 제품 페이지는 찾지 못했다. 유통사와 리뷰의 125(폭) × 63.5(높이) × 100(깊이) mm 표기와 SFX 규격을 근거로 한다. FSP 문서는 정규화 사양의 `dimensions`도 함께 고쳐야 한다. 게시 흐름은 값을 고치면 W 125, H 63.5 규칙을 검사한다.

| 문서 | revision | 현재 | 수정안 |
|---|---|---|---|
| CORSAIR SF750 Platinum ATX 3.1 | 255 | 100 × 63 × 125 mm | 125 × 100 × 63.5 mm (W×D×H) |
| CORSAIR SF850 Platinum ATX 3.1 | 257 | 100 × 63 × 125 mm | 125 × 100 × 63.5 mm (W×D×H) |
| CORSAIR SF1000 Platinum ATX 3.1 | 256 | 100 × 63 × 125 mm | 125 × 100 × 63.5 mm (W×D×H) |
| FSP DAGGER PRO ATX 3.0 850W | 729 | 100 × 125 × 63.5 mm (W×D×H) | 125 × 100 × 63.5 mm (W×D×H) |

## 외부 판단이 필요한 항목

- 제조사 이미지 업로드는 재사용 허가 근거가 있어야 한다. 공식 이미지라는 사실만으로는 올리지 않는다.
- 기존 파일 29개의 권리 근거를 채우려면 업로드한 사람의 확인이 필요하다.
- 테스트 문서의 삭제나 비공개 처리는 사용자가 정한다.
