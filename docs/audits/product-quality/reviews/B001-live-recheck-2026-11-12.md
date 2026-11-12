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

## 2026-11-13 추가 확인 — 제목/모델 불일치 경고 5건, 이미지 권리, observe 사전검사

### Wiki `PROJECTION_IDENTITY_MISMATCH` 경고 5건 정밀 분류

SFFWiki의 현재 `get_wiki_page`에서 아래 5개 page_id/revision을 직접 재조회했고, 공식 제조사 모델 이름 및 이미 저장된 `identity` / `aliases` / `variant`와 대조했다. 세부 원본: [B001-identity-warning-followup-2026-11-13.json](B001-identity-warning-followup-2026-11-13.json).

| page_id / rev | 제품 | 실제 판정 |
|---|---|---|
| 108 / 828 | G.Skill Z5i Mini-ITX | 공식 모델 Z5i와 부품 번호 GC-MKGW1-Z5I. 제목의 Mini-ITX는 폼팩터 설명이며 aliases에 해당 제목이 기록됨. 제품 충돌 증거 없음. |
| 110 / 839 | Fractal Terra | 제조사 Fractal Design + 모델 Terra. Wiki 제목은 브랜드를 줄여 쓴 형태. SKU FD-C-TER1N-01 제조사 사이트 확인. |
| 130 / 829 | Fractal North | 제조사 Fractal Design + 모델 North. Wiki 제목의 브랜드 약칭; SKU FD-C-NOR1C-01 제조사 사이트 확인. |
| 136 / 832 | NVIDIA RTX PRO 5000 Blackwell 48GB | projection의 `model=RTX PRO 5000 Blackwell` + `variant=48GB`가 제목에 합쳐진 형태. 단, `identity.product_id` 미기재 이력 문제는 그대로 OPEN. |
| 148 / 827 | ZOTAC RTX 4080 SUPER Trinity Black | 정규화 ID의 SKU `ZT-D40820D-10P`와 공식 ZOTAC Black Edition 동일. Wiki 제목의 국내 유통 표현은 aliases에 있음. 제조사 직접 MCP fetch는 HTTP 468 차단됐고, 공식 웹 검색 인덱스에서 모델과 SKU를 확인. |

위 5건은 모두 **제품 ID 오류 확정이 아니다**. 제목 정규화 heuristic은 제조사 약칭, 공식 model + variant, 로컬 판매명 aliases를 구분해야 한다. 경고 자동 삭제·위키 이동·Product ID 변경은 하지 않았다.

제조사 원문: [G.Skill Z5i](https://www.gskill.com/specification/365/368/1624267006/Z5i-Mini-ITX-Case-Specification), [Fractal Terra](https://www.fractal-design.com/products/cases/terra-series/terra/terra-graphite/), [Fractal North](https://www.fractal-design.com/products/cases/north-series/north/north-charcoal-black/), [NVIDIA 48GB](https://www.nvidia.com/ko-kr/products/workstations/professional-desktop-gpus/rtx-pro-5000/), [ZOTAC 공식 모델](https://www.zotac.com/us/product/graphics_card/zotac-gaming-geforce-rtx-4080-super-trinity-black-edition-16gb-gddr6x).

### Fractal North 본문의 조건부 호환성 서술 후보

- Wiki 현재 구조화 데이터는 CPU 쿨러 높이를 Mesh fan bracket 장착 145mm / 미장착 170mm, GPU 길이를 전면 팬 구성 355mm / 360mm 전면 라디에이터 300mm로 구분한다.
- 현재 Wiki 본문은 `팬 브라켓을 사용하면 충분한 여유`, `충분히 큰 모델을 수용` 등으로 표현하여 구체적인 한계를 전달하지 못한다. [Fractal 공식 North 지원 문서](https://support.fractal-design.com/support/solutions/articles/4000189455-north)는 브래킷 상단·중간 위치 145mm / 미장착 170mm라고 구분한다.
- 인포박스의 조건별 값은 보존하고, 추후 승인된 편집에서 본문을 그 조건에 맞춰 수정하는 편집 후보로 남긴다. 지금은 Wiki 쓰기 없음.

### 기존 이미지 5개 실제 조회

`check_wiki_file`를 통해 page_id **108, 130, 136, 150, 152**의 현재 파일을 확인했다. 5개 모두 Wiki 파일 자체는 `verified`; `rights_evidence.status=insufficient`, `upload_permission=not_determined`. 실제 이미지와 공식 제품 이미지의 시각적/바이트 단위 매칭 또는 권리자 이용 허가는 검증되지 않았다. **파일 존재 = 재사용 허가가 아님**.

### 정식 OBSERVE 적용 전 검사

[CLI 적용 전 사전검사 JSON](B001-observe-preflight-2026-11-13.json)에서 다음을 확인했다.

- GitHub 원본 큐 312개 / B001 35개, `B001 READY`, session null, checkpoint sequence 0.
- 준비된 7개 observation의 필수 필드/중복 없음, page_id/제목/기존 revision보다 최신/근거 URL/배치 일치 **7/7 PASS**.
- checkpoint head `5d62c0f050958536b975032e1f17bea979ed418a91905ae0ec71ba5b5672525b`가 두 파생 JSON과 일치.

**주의:** 이 검사는 GitHub 데이터의 구조적 사전검사일 뿐 서버의 `app.cli.product_quality_audit observe` 또는 `validate` 실행 결과가 아니다. 해당 CLI 및 hash-chain event 기록은 아직 미수행. 따라서 `quality-audit-queue.json`, `progress.json`, `events/`는 건드리지 않았으며 완료0/312 유지. 정식 반영 시 해당 checkpoint를 다시 확인하고 CLI `validate → observe → validate`를 실행해야 한다.
