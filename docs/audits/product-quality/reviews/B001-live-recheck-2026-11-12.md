# B001 35개 Wiki 최신 재검사 및 선택 주장 후속 검토 — 2026-11-12 KST

## 실행 범위와 보존 원칙

- SFFWiki 연결: 기존 계정의 `audit_wiki_pages(titles=35)` 읽기 전용 실행. 결과 run: `audit-20261112T150041Z-feaf5d44` (UTC 2026-11-12T15:00:41).
- 기준: [2026-11-09 B001 감사](B001-wiki-audit-2026-11-09.json) (`audit-20261109T053042Z-abbc307a`), [Wiki 수정 체크포인트](../remediation/B001-wiki-edits-2026-11-09.json).
- 영속 원본: [최신 35개 감사 JSON](B001-live-wiki-audit-2026-11-12.json). 읽기 도구가 반환한 메타데이터, 35개 페이지, 개별 발견사항을 포함한다.
- `GITHUB_DOCS_ONLY`: Wiki 생성/수정/이동/삭제, Product Record/운영 DB/이미지/별칭/게시 영수증 변경 없음. 품질 큐·progress·hash-chain events도 **변경하지 않음**.
- `COMPLETED`로 판정된 제품 **0/35**. 구조 검사 정상과 제조사 사실·사진 권리 5-check 완료를 구분한다.

## 최신 Wiki revision 대조 — 35/35

이전 감사의 동일 page_id와 제목 35개 모두 확인. revision 차이는 다음의 **기록된 기존 수정 7건**뿐이며 예상 외 변화는 없다. 나머지 28개는 초기 snapshot revision과 동일하다.

| page_id | 제목 | 이전 → 현재 revision |
|---:|---|---|
| 110 | Fractal Terra | 817 → 839 |
| 141 | CORSAIR SF750 Platinum ATX 3.1 | 809 → 837 |
| 142 | CORSAIR SF1000 Platinum ATX 3.1 | 810 → 841 |
| 143 | CORSAIR SF850 Platinum ATX 3.1 | 807 → 838 |
| 147 | SSUPD MESHROOM D | 815 → 842 |
| 150 | LIAN LI A4-H2O | 814 → 836 |
| 153 | Phanteks T30-120 | 816 → 840 |

이 값의 [`observe` 입력용 JSON](B001-revision-observations-2026-11-12.json)을 준비했다. **아직 `observe` 실행/이벤트 커밋은 아니다.** 정확한 page_id와 revision을 보존하고, 기존 원장/Canonical Product ID의 별칭을 다시 이전하지 않는다.

## 자동 검사 비교 (2026-11-09 → 2026-11-12)

| 검사 | 기존 | 이번 |
|---|---:|---:|
| 실제 검사 문서 | 35 | 35 |
| 구조 정상 | 35 | 35 |
| 중간 심각도 issue | 41 | 40 |
| 낮은 심각도 issue | 152 | 151 |
| 이미지 필드 없음 | 18 | 18 |
| 이미지 모델 일치 미검증 | 17 | 17 |
| 이미지 권리 근거 부족 경고 | 14 | 14 |
| source links `not_checked` | 35 | 35 |
| `PROJECTION_IDENTITY_MISMATCH` | 5 | 5 |
| `SOURCE_LOCATOR_PLACEHOLDER` | 26 | 25 |
| `VERSION_SCOPE_UNCLEAR` | 1 | 0 |

구조적 warning은 편집 확정이나 제품 규격 오류의 증거가 아니다. 자동 검사는 외부 URL과 이미지 저작권을 확인하지 않았다.

## 제조사 원문과 선택 주장 재대조 — 3개 제품, 부분 검토

### 106 — LIAN LI A3-mATX (rev812)

- [LIAN LI 공식 제품 사양](https://lian-li.com/product/a3-matx/) — `SPECIFICATIONS > MODEL NAME / MODEL NO. / MATERIAL / DIMENSION` 테이블을 직접 확인.
- A3-mATX 기본형: `A3-mATX BLACK` / `A3-mATX WHITE`. Wood: `A3-mATX-WD BLACK` / `A3-mATX-WD WHITE`. Glass: `A3-mATX-WDG BLACK` / `A3-mATX-WDG WHITE`.
- 제조사 구분 소재: 기본형 Steel, Wood Steel/Wood, Glass Steel/3mm tempered glass/Wood. Glass Edition에는 side fan bracket이 포함되지 않는다는 본문 주의사항이 있다.
- 현재 Wiki page_id106/rev812의 `정규화 사양.skus=[]`, `revisions=[]`, 공통 `재질=강철`; 옵션별 소재·포함품 조건을 표로 분리하는 구조화가 필요하다. 재질에 강철이 포함된다는 사실 자체는 거짓으로 확정하지 않는다.
- 415mm GPU 길이 및 165mm CPU 쿨러 높이는 구성에 따른 상한이다. 모든 부품을 동시에 해당 최대치로 설치할 수 있다는 뜻이 아니다.
- 판정: **부분 근거 확인, SKU/에디션 조건 미구조화**. Wiki/Record 변경 없음. 상세 이미지 매칭 및 이용 허가 미검증.

### 108 — G.Skill Z5i Mini-ITX (rev828)

- [G.SKILL 공식 Specifications](https://www.gskill.com/specification/365/368/1624267006/Z5i-Mini-ITX-Case-Specification)에서 `Model Number Z5i`, `Part Number GC-MKGW1-Z5I`, `Dimensions (L×W×H) 307.5×190×417.5mm`, GPU 330mm/HDD 장착 시 230mm, CPU 쿨러 ≤70mm, SFX, 후면 240/280mm 라디에이터를 직접 확인.
- Wiki 인포박스의 W190×D307.5×H417.5mm, HDD 조건별 GPU 길이, 높이와 단품 SKU는 해당 공식 자료와 일치한다.
- 제조사 Additional Notes에는 `PCIe 3.0 Extension Cable Included`가 있으나 현재 Wiki 본문/정규화 투영에서는 라이저 규격을 명시하지 않는다. 제공 구성품과 PCIe 버전은 SFF 조립 호환성에 유용한 정보이므로 근거가 있는 본문 보강 후보로 기록한다.
- 기존 본문의 영어/한국어 혼용 및 `템pered` 표기는 스타일 검토 대상이다. 이 사실만으로 인포박스 구조나 사양을 오기라고 판정하지 않는다.
- 판정: **핵심 선택 필드 일치, PCIe 3.0 연장 케이블 설명 누락**. 이미지 모델/재사용 권리 미확정.

### 136 — NVIDIA RTX PRO 5000 Blackwell 48GB (rev832)

- [NVIDIA 한국 공식 48GB 제품 페이지](https://www.nvidia.com/ko-kr/products/workstations/professional-desktop-gpus/rtx-pro-5000/)에서 48GB GDDR7 모델 범위를 확인했다.
- [PNY 보드 파트너의 RTX PRO 5000 Blackwell 제품표](https://www.pny.com/nvidia-rtx-pro-5000-blackwell?iscommercial=true)는 48GB ECC GDDR7, CUDA 14,080, 버스 384-bit, 최대 보드 전력 300W를 표기한다. Wiki page_id136/rev832의 해당 필드와 일치한다. Wiki의 72GB 제품과 혼동하지 않는다.
- PNY 사이트의 제품 코드 `VCNRTXPRO5000B-PB` / `VCNRTXPRO5000B-BLK`는 **PNY 제품군에 한정된 파트 번호**로, NVIDIA 전체 제품의 공통 공식 SKU라고 단정하지 않는다.
- 현재 embedded projection에 `identity.product_id`가 없으며 과거 연결 이력 미확정 문제는 별도 보존한다. 새 Product ID를 임의 생성하지 않는다.
- 판정: **선택 GPU 수치 교차 확인, 제품 ID/전체 출처 locator/이미지 권리 미검증**.

## 남은 정식 작업

1. 본 브랜치의 관찰 패킷을 최신 `progress.json`/queue의 checkpoint와 대조하여 전용 CLI `observe`로 반영하고 `validate` 통과 확인. 기존 이벤트와 초기 스냅샷은 덮어쓰지 않는다.
2. 각 제품의 나머지 필드·SKU/버전·source locator·이미지 라이선스/모델 매칭을 개별 확인. 공식 사이트 접근 실패는 실패로 기록한다.
3. 현재 revision을 `get_wiki_page` 최신 조회하여 제품별 result schema의 `latest_wiki_read`를 채우고, 실제 모든 5-check 충족 시에만 `COMPLETED`를 기록한다.
4. Issue #62에 PR과 미완료 범위를 연결하고 사용자 승인 없이 Wiki/DB/이미지/ID 변경 또는 자동 병합은 하지 않는다.
