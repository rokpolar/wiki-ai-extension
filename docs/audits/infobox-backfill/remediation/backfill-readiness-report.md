# Backfill 준비 결과 — 2026-11-08 KST

현재 결과(2026-11-09 KST): [삭제 후 전수조사·큐 대조](post-deletion-reconciliation-2026-11-09.md). 원래 14개는 게시3/Wiki수정1/삭제10으로 종료했다. 아래 338개·READY3·보류11개 및 미할당/미게시 표현은 준비 당시의 이력이며 현재 작업 상태가 아니다. 제안 JSON과 원래 판정·revision·출처는 수정하지 않았다.

후속 실행 완료: 사용자 승인으로 PR #56을 병합하고 READY3개를 게시·검증했다. 나머지11개는 보류했다. [게시 결과](backfill-publication-2026-11-08.md)를 참조한다. 아래는 게시 전 준비·승인 입력의 기록이다.

상태: PREPARE_ONLY. 제품 14개를 재검토했고, 검토용 Record 9개와 최소 인포박스 diff 9개를 만들었다. 이 중 완전한 투영 왕복 검증을 통과한 수정안은 3개다. 공개 Wiki, 운영 Record/Draft/게시 이력, 이미지, 서비스는 변경하지 않았다.

## GitHub 및 코드 검증

- PR [#55](https://github.com/rokpolar/wiki-ai-extension/pull/55)는 main `757866a9f2f6093b68ed0ae25b72ac408a5dffb2`에 병합했다. PR #48은 이미 종료 상태였다.
- 검토 중 두 오류를 고쳤다. 다중 제품 템플릿의 revision을 보존하고, 누락/숨김 본문을 `missing_wikitext`로 분류한다. 해당 회귀 테스트는 수정 전 3건 실패, 수정 후 성공했다.
- PR #55 로컬: 백엔드 1,572 passed / 1 skipped, Ruff lint/format 및 product projection 계약 검사 PASS. 건너뛴 1건은 선택적 PDF 의존성에 관한 검사이며 수행 성공으로 세지 않았다.
- PR #55 최신 CI: [run 42388078141](https://github.com/rokpolar/wiki-ai-extension/actions/runs/42388078141), 6/6 PASS.
- 준비 결과 검증: 백엔드 1,590 passed / 1 skipped, 신규 오프라인 결과물 검사 18 passed. Ruff lint/format, projection 계약, JSON 구조·해시·출처 참조·부분안의 수동 값 보존 검사 PASS. 준비 PR 최신 CI는 해당 PR의 체크와 최종 검증 댓글에 기록한다.
- 이 준비 결과는 `feat/infobox-backfill-preparation`에서 작성한다. 준비 PR은 병합하지 않는다. main 병합은 운영 배포를 뜻하지 않는다.

## 전수조사

[원본 카운트 및 교차 검증 JSON](../inventory/before-backfill-2026-11-08.json), [모집단 비교](../inventory/inventory-comparison.md).

| 항목 | 결과 |
|---|---:|
| 공개 namespace 0 전체 | 345 |
| embeddedin 검사 | 338 |
| 제품 / 테스트 / 템플릿 없는 일반 문서 | 322 / 16 / 7 |
| 유효 투영 | 308 |
| 투영 누락 제품 / 테스트 | 14 / 16 |
| stale/invalid / 다중 틀 / 조회·본문·감사 오류 | 모두 0 |
| 별칭 조사 | 7개, 추가 누락 문서 0 |
| 기존 감사 이후 revision 변경 | 0 |

유효 투영 308개는 정규화 및 중첩 출처 참조 검사도 통과했다. 이 수치가 제조사 검증 또는 일괄 게시 승인을 뜻하지 않는다. 이미지·출처 locator·모델 식별 등 기존 감사 이슈는 그대로 남아 있다.

## 14개 판정

| 문서 | revision | 상태 | 핵심 결과 / 수정안 |
|---|---:|---|---|
| ARSYLID M24 pro | 219 | BLOCKED | 공식 제조사 자료/축/모델 확인 불가. [JSON](proposals/arsylid-m24-pro.json) |
| Colorful RTX5070 mini | 77 | BLOCKED | 공식 Mini OC/W OC는 찾았으나 기존 문서의 정확한 SKU 미확정. [JSON](proposals/colorful-rtx-5070-mini.json) |
| Colorful iGame RTX5050 Ultra OC 8GB | 185 | NEEDS_REVIEW | W OC 3팬 모델 근거 확보. 클럭·버스·PSU·bracket 범위 보류. [부분안](proposals/colorful-igame-rtx-5050-ultra-w-oc.json) |
| DAN C4-SFX | 153 | NEEDS_REVIEW | 현재 수치는 V2. 공통 제목의 V1/V2 범위 및 Deep-ITX/소수 슬롯 보존 결정 필요. [부분안](proposals/dan-c4-sfx.json) |
| FormD T1 V2.1 | 283 | NEEDS_REVIEW | 기존 ID/Record 재사용. V2.1 자료 확인, 치수 축 및 표시 누락 문제 보류. [부분안](proposals/formd-t1-v21.json) |
| Fractal North | 228 | READY_FOR_REVIEW | 원형 North, Mesh/TG·팬/라디에이터 조건과 4 SKU 분리. [수정안](proposals/fractal-north.json) |
| Fractal Ridge | 208 | NEEDS_REVIEW | 초기/개선 라이저 SKU 및 방향·SSD·팬별 한도 유지 필요. [부분안](proposals/fractal-ridge.json) |
| G.Skill Z5i Mini-ITX | 204 | READY_FOR_REVIEW | 매뉴얼로 축 확인, HDD 유무 GPU 길이 분리. [수정안](proposals/gskill-z5i.json) |
| LAOPENG LP-P6 | 302 | BLOCKED | V2 식별/공식 출처/GPU 한도 미확정. [JSON](proposals/laopeng-lp-p6.json) |
| LAOPENG LP-P8 | 217 | BLOCKED | 공식 출처/치수 축/GPU 제한 미확정. [JSON](proposals/laopeng-lp-p8.json) |
| LIAN LI DAN B4-mATX | 221 | NEEDS_REVIEW | 제조사 CPU 높이 165/159 대 168/162mm 충돌. [부분안](proposals/lian-li-dan-b4-matx.json) |
| NVIDIA RTX PRO 5000 48GB Blackwell | 235 | NEEDS_REVIEW | 48GB, 384-bit, NVIDIA chipset vendor 교정 근거 확보. 날짜/치수 보류. [부분안](proposals/nvidia-rtx-pro-5000-48gb-blackwell.json) |
| ZOTAC GAMING 지포스 RTX 4080 SUPER Trinity D6X 16GB Black | 274 | READY_FOR_REVIEW | 기존 ID 재사용, SKU/전력/치수 축 및 글로벌 판매일 근거 확인. [수정안](proposals/zotac-rtx-4080-super-trinity-black.json) |
| 인텔 코어 Ultra7 270K Plus | 175 | NOT_APPLICABLE | 표준 문서 revision395와 동일 모델. 별도 통합 판단 대상. [JSON](proposals/intel-core-ultra-7-270k-plus-legacy.json) |

집계: READY_FOR_REVIEW 3 / NEEDS_REVIEW 6 / BLOCKED 4 / NOT_APPLICABLE 1. [기계 판독 요약](backfill-readiness.json).

### ZOTAC — 우선 검토 1

기존 ID `gpu:zotac:geforce-rtx-4080-super-trinity-black-edition-16gb`를 재사용한다. 현재 저장 해시 `b1a8385ee2380a3f51eadf8a8bcc65ce030bc407911c13d150f60a4620e10bc3`는 이전 기록과 일치한다. 기존 두 출처·aliases·SKU·원본 unmapped facts를 후보에 보존했고 DB는 수정하지 않았다.

[제조사 브로슈어](https://www.zotac.com/download/mediadrivers/External/GraphicsCard/4080SUPER/Brochure/ZT-D40820D-10P-brochure.pdf)의 SKU ZT-D40820D-10P, 사양·제품 치수·전원 요구사항 표를 대조했다. 직접 fetch는 HTTP468이었고 제한을 우회하지 않았다. 이 검토의 해당 PDF 근거는 검색 서비스가 제공한 공식 PDF 색인 본문이다. 기존 제조사 페이지 검증 이력은 날짜를 바꾸지 않고 유지했다.

| 항목 | 기존 표시 | 제안하는 사실/표시 |
|---|---|---|
| Boost / CUDA / 메모리 | 2550MHz / 10,240 / 16GB GDDR6X | 같은 값, 필드와 출처 명시 |
| 크기 | 축 없는 306.8×119.4×58.5mm | 길이306.8 / 높이119.4 / 두께58.5mm, 2.5슬롯 |
| 전력 / PSU | 보드320W / 권장750W | 같은 의미를 유지, chip TDP는 unknown |
| 출시일 | 2024년 1월 | 2024-01-31, 글로벌 Pacific 판매 일정임을 표시 |

글로벌 판매일은 [제조사 발표의 Availability 및 Available models](https://www.zotac.com/us/news/zotac-gaming-announces-geforce-rtx-40-super-series?l=en)에 Trinity Black Edition을 포함한 일정이 있어 사용했다. 한국 유통 SKU의 현지 판매일이라고 주장하지 않는다. 기존 페이지에 사진이 없으므로 새 이미지를 만들거나 넣지 않는다.

### G.Skill — 우선 검토 2

[공식 사양표](https://www.gskill.com/specification/365/368/1624267006/Z5i-Mini-ITX-Case-Specification)와 [영문 매뉴얼 p.1](https://www.gskill.com/manuals/GC-MKGW1-Z5I.pdf)을 대조했다. 제품표 직접 fetch는 시간 초과였으며 색인 본문 및 직접 읽은 공식 매뉴얼을 사용했다.

| 항목 | 기존 표시 | 검토용 수정안 |
|---|---|---|
| 식별 | Z5i | Z5i / GC-MKGW1-Z5I |
| 치수 | 307.5×190×417.5mm | W190 / D307.5 / H417.5mm |
| GPU 길이 | 330mm (HDD 시230) | HDD 없음330 / 3.5인치 HDD 있음230mm를 별도 configuration으로 보존 |
| CPU | ≤70mm | 최대70mm |
| 수냉 | 240/280mm | 후면240/280mm AIO·라디에이터 |
| 호환 | Mini-ITX / SFX / 3xPCIe | 동일; 슬롯 크기와 동봉 PCIe3.0 라이저 세대를 구분 |

제품표는 L×W×H, 영문 매뉴얼은 D×W×H다. 매뉴얼의 명시 축에 따라 매핑했다. 기존 사진 파일명과 인포박스 밖 본문을 그대로 보존했다. 후보 ID `case:gskill:z5i`는 아직 할당하지 않았다.

### North — 조건과 SKU

[공식 제품표 pp.5–7](https://assets.fractal-design.com/files/uxzbxy2o/production/23a01a08f4b1cecd7b3efda20f85d8dcee09d891.pdf), [현재 원형 North 제품표](https://www.fractal-design.com/products/cases/north-series/north/north-charcoal-black/)를 사용했다. XL/Momentum 사양은 사용하지 않았다.

Mesh 브래킷 장착 CPU145mm, 제거170mm, TG170mm를 분리했다. GPU355mm(전면 팬) /300mm(전면360mm 라디에이터)도 분리했다. CPU/GPU 최대치를 조합 가능한 한 구성으로 묶지 않았다. FD-C-NOR1C-01/02/03/04의 색상·Mesh/TG 옵션과 공통 외형을 보존한다. 외형 표의 L447/W215/H469mm는 스키마 W215/D447/H469mm로 매핑하며, 발/돌출부 제외 외형과 혼합하지 않는다.

### 추가 판단이 필요한 6개

- DAN: [공식 표와 changelog](https://www.dan-cases.com/c4sfx_spec.html)는 V1 H253/W166/D350mm·14.70L와 V2 H246/W166/D340mm·13.88L를 구분한다. 기존 문서는 V2 수치지만 일반 제목이다. 후보는 V2에만 한정했다. 3.7슬롯은 정수 슬롯 필드로 바꾸지 않았다.
- FormD: [현 제조사 V2.1 선택·사양](https://formdt1.com/products/t1customize)과 [버전별 매뉴얼 목록](https://formdworks.com/pages/t1-user-manuals)을 확인했다. V2.5 혼입은 피했다. 기존 Record의 `original_dimensions_cm` 축은 과거 기록이며, 이번에는 원문에 보이는 축 없는 숫자만 재확인했다. Deep-ITX·1.00–3.25슬롯·GPU 높이는 현재 렌더러만으로 표시를 모두 보존할 수 없어 완전한 투영으로 승인하지 않는다.
- Ridge: [공식 FAQ](https://support.fractal-design.com/support/solutions/articles/4000188965-ridge)는 초기 FD-C-RID1N-01/-02와 개선 -11/-12를 구분한다. 둘 다 PCIe4 규격이므로 세대 표기만으로 revision을 정하지 않는다. [현재 -11 제품표](https://www.fractal-design.com/products/cases/ridge-series/ridge/ridge-pcie-4-0-black/)만 범위를 확정한 부분 후보를 만들었다. 기존 방향·발·SSD·팬 조건은 덮어쓰지 않았다.
- Colorful5050: [공식 발표](https://www.colorful.cn/home/new?id=1a9f99ad-0bdc-42db-a32d-a99cae2d8e2c)는 W OC 3팬과 DUO 2팬을 구분한다. 메모리8GB GDDR6·CUDA2560·bracket 제외 치수는 확인했다. 지역 -V SKU, 클럭의 OC 조건, 권장 PSU와 기존8pin의 필드 의미는 추가 확인이 필요하다. 판매점 수치를 공식 값으로 사용하지 않았다.
- B4: [현재 제품표](https://lian-li.com/product/b4-matx/)의165mm/브래킷 장착159mm와 [2026-06-26 발표](https://lian-li.com/lian-li-unveils-b4-matx/)의168mm/브래킷 장착162mm가 다르다. Wiki168mm에는 발표문 근거가 있다. 이를 단순 오기라고 판정하거나 현재 수치로 덮어쓰지 않았다. 충돌한 높이는 후보의 확정 필드에서 제외했고 현재168mm 표시를 부분 diff에 남겼다.
- NVIDIA: [48GB 전용 MAR25 PDF p.3](https://www.nvidia.com/content/dam/en-zz/Solutions/design-visualization/quadro-product-literature/workstation-datasheet-blackwell-rtx-pro-5000-gtc25-spring-nvidia-3658700.pdf)와 [48/72GB 비교 JUL26 PDF p.3](https://www.nvidia.com/content/dam/en-zz/Solutions/products/workstations/professional-desktop-gpus/rtx-pro-5000-blackwell/workstation-datasheet-blackwell-rtx-pro-5000-5488550-nvidia.pdf)는384-bit를 명시한다. 512-bit 및 chipset vendor TSMC에는 교정 근거가 있다. 48GB를72GB로 바꾸지 않았다. PDF 개정일을 소매 출시일로 쓰지 않으며 기존25/07 및 mm 치수·축은 보류한다.

이 6개는 Record 구조 검증에 성공했지만, 남겨 둔 수동 필드 또는 표시 조건 때문에 전체 투영 왕복 검사는 FAIL이다. 이는 미완성 preview를 게시 불가로 판정한 예상 결과다. 검사를 완화하거나 남은 원문을 삭제해 통과시키지 않았다. JSON의 `uncovered_legacy_parameters`, `preserved_pending_review_parameters`, `semantic_display_gaps`를 해결한 후 다시 검사해야 한다. DAN/FormD의 GPU 높이·Deep-ITX, Ridge의 방향·조건별 치수, NVIDIA의 기존 크기처럼 현재 렌더러가 축약하는 값은 부분 diff에서도 원래 표시를 유지했다.

### 차단 4개와 중복 1개

ARSYLID M24 pro, LP-P6, LP-P8은 제조사 직접 자료를 확보하지 못했다. 검색 결과에 자료가 없다는 것이 제품이나 자료의 부재를 증명하지는 않는다. 공식 판매 주체의 원본 설명·도면·실물 SKU 증빙을 확보해야 한다. 미확정 값을 채운 Record나 diff는 만들지 않았다.

Colorful5070은 공식 [Mini OC](https://www.colorful.cn/home/product?id=c172b165-7ea6-4d2c-96f7-2d0b92a80eef&mid=102)와 [Mini W OC](https://www.colorful.cn/home/product?id=91da7847-7dc7-467f-a6ae-5d1854e1e273&mid=102) 모델을 찾았다. Wiki가 어느 모델/지역 SKU인지 입증하지 못해 공통 치수·클럭만으로 제품을 할당하지 않았다.

Intel은 [공식 SKU245692](https://www.intel.com/content/www/us/en/products/sku/245692/intel-core-ultra-7-processor-270k-plus-36m-cache-up-to-5-50-ghz/specifications.html) 및 현재 표준 `Intel Core Ultra 7 270K Plus` revision395와 대조했다. 동일 모델이며125W base와250W turbo는 구성별 전력 조건이다. legacy 문서의 일반 Backfill은 중복을 고정할 수 있어 NOT_APPLICABLE로 분류했다. 고유 본문/사진 권리 검토와 별도 통합 승인이 필요하며 리다이렉트는 만들지 않았다.

## 원본·이력·이미지 보존

운영 DB의 기존 저장 정보가 필요한 두 제품은 SQLite `mode=ro`, `PRAGMA query_only=ON`, 단일 읽기 트랜잭션의 SELECT로 재확인했다. 앱의 DB 초기화 함수는 호출하지 않았다. DB 사본·전체 dump·계정 값·인증정보는 Git에 넣지 않았다.

| 대상 | 현재 저장 해시 | 결과 |
|---|---|---|
| FormD | `de12787efb0d7010d0319c7bf96522eb5a523bb531e0363f0f325b1d856a1f70` | 이전 기록과 일치, 기존 ID 재사용 |
| ZOTAC | `b1a8385ee2380a3f51eadf8a8bcc65ce030bc407911c13d150f60a4620e10bc3` | 이전 기록과 일치, 기존 ID 재사용 |

14개 정확한 제목 기준 저장 Record는2개, 게시 영수증·Draft는 각각0개였다. 이후 별도 읽기 트랜잭션에서 모든 소유자의 정확한 제목 OR 제안 ID 및 legacy/canonical 별칭을 재확인했다. 기존 두 해시가 그대로였고 예상 밖 ID·별칭·Draft·게시 이력 충돌은 없었다. 조회 시각과 범위는 각 JSON의 `identity_guard.snapshot_preflight`에 기록했다. 새 ID는 제안만 했고, 실제 할당 전 owner/account/wiki 범위와 ID·별칭·제목 충돌을 다시 검사해야 한다. Wiki가 존재해도 이 앱의 게시 영수증이 있다는 뜻은 아니다. 직접 Wiki 편집 이력은 현재 revision guard로 보존한다.

각 JSON에는 현재 인포박스, 전체 본문·인포박스 SHA-256, revision guard, 기존 Record 해시, 제목별 게시 이력 digest, 출처/필드 대응, 새 Record 해시를 넣었다. 9개 preview는 원문에서 정확히 한 제품 인포박스만 바꿨다. 인포박스 밖 문자열과 `사진` 값은 실행 중 직접 비교했으며, before/after 해시도 기록했다. 원문 전체는 공개 저장소에 복제하지 않았다.

준비 PR 작성 직전 공개 GET으로 338개 revision 및 대상14개의 전체 본문 해시를 재확인했고 모두 동일했다. 해당 시각은 인벤토리 `execution.final_revision_recheck`와 각 수정안 `wiki_guard.final_recheck`에 기록했다. 이 결과는 그 시점의 관측이며, 미래 게시 시 revision guard를 대신하지 않는다.

## 후속 실행 순서와 승인

1. 별도 승인 후 ZOTAC 한 문서로 시작한다. 기존 Record 재사용과 최소 diff를 검토하고, 현재 revision·본문/인포박스 해시·Record 해시가 이 결과와 같을 때만 진행한다.
2. 게시 후 새 revision, 투영 유효성, 필드/출처/SKU, 본문·이미지 불변성, 이력 영수증을 확인한다. 성공하면 G.Skill, North 순으로 진행한다. 초기 후속 배치는 최대2개를 권장한다. 안전성이 운영에서 검증된 수치라는 의미는 아니다.
3. NEEDS_REVIEW6개는 각 결정을 해결하고 새 diff/hash/정규화 결과를 만든 후 별도 승인한다. BLOCKED4개는 먼저 모델/1차 출처를 확보한다. Intel은 별도 통합 검토로 처리한다.
4. 실제 저장/게시 직전에 owner/account/wiki scope, ID·별칭 충돌, 활성 Draft/게시 작업, 기존 hash와 현재 Wiki revision을 다시 확인한다. 한 항목이라도 달라지면 해당 배치를 중단하고 재검토한다.
5. 실패 후 과거 원문으로 일괄 복원하지 않는다. 쓰기 전 snapshot과 영수증을 보존하고 최신 제3자 편집 여부를 확인한 뒤, 실패한 항목만 승인된 복구 diff로 처리한다. DB 백업·복구 또는 서비스 조작이 필요하면 별도 작업 승인을 받는다.

현재 실제 게시/저장/이미지/통합/배포/재시작은 모두 NOT_EXECUTED다. READY3개도 게시 승인을 받지 않았다. 새 준비 PR은 검토용으로 열린 상태를 유지한다.
