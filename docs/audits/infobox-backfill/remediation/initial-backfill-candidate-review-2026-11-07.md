# 누락된 인포박스 정규화 투영 — 2개 제품 초기 검토 (2026-11-07)

상태: **SOURCE_RECHECK_ONLY / PREPARE_ONLY**. 공개 Wiki/운영 DB/Product Record/Draft/이미지 업로드 수정 없음. 이 검토는 사용자에 의한 게시·백필 승인이 아니다.

## 1. ZOTAC GAMING RTX 4080 SUPER Trinity Black Edition

- 현재 위키 제목: `ZOTAC GAMING 지포스 RTX 4080 SUPER Trinity D6X 16GB Black`
- 현재 Wiki revision: **274** (`get_wiki_page`/`get_wiki_product` 일치)
- `projection_valid=false`, `정규화 사양` 없음
- 기존 저장 Record: `gpu:zotac:geforce-rtx-4080-super-trinity-black-edition-16gb`
- 기존 저장 Record hash: `b1a8385ee2380a3f51eadf8a8bcc65ce030bc407911c13d150f60a4620e10bc3`, Draft 0, field 17/source 2
- 제조사 공식 제품: https://www.zotac.com/kr/product/graphics_card/zotac-gaming-geforce-rtx-4080-super-trinity-black-edition-16gb-gddr6x
- 제조사 표기 SKU: **ZT-D40820D-10P**

| Wiki 현재 정보 | 제조사 확인 결과 | 사본/초안 작성 지침 |
|---|---|---|
| GeForce RTX 4080 SUPER, 16 GB GDDR6X, 256-bit | 동일 | 저장 Record와 현재 Wiki 투영의 중복·차이부터 대조 |
| Boost 2550 MHz, CUDA 10,240 | 동일 | 일반 문자열 그대로 구조화하지 말고 명확한 `boost_clock`·`cores` fact 및 출처 연결 |
| 306.8 × 119.4 × 58.5 mm | 공식 카드 치수 동일 | 제품 페이지의 length/height/width 라벨과 축 순서 확인 후 정규화 |
| 소비전력 320 W, 권장 PSU 750 W | 동일 | **보드 전력**과 **GPU chip TDP**를 혼용하지 않는다 |
| 출시일 '2024년 1월' | 별도 출처 검토 필요 | 공식 페이지에 있는 리뷰/보도 날짜를 출시일이라고 단정하지 않는다 |
| 사진 없음 | 별도 저작권 조사 | 이미지 새 업로드 또는 대체 금지 |

현재 `get_wiki_product`의 `unresolved_fields`: `boost_clock`, `cores`, `memory_bus`, `board_power`, `release_date`. 이 문제는 구조적 파서의 엄격한 출력 형식 문제일 수 있으며 곧바로 Wiki 사양 오류로 판단하지 않는다.

**결론:** 가장 먼저 기존 저장 Record를 재사용하여 source-backed 정규화 투영의 최소 차이를 만드는 데 적합하다. 실제 diff 작성 전 `record_hash`와 현재 Wiki revision을 다시 확인하고 원문 저장/게시 이력을 그대로 유지한다.

## 2. G.Skill Z5i Mini-ITX 케이스

- 현재 Wiki revision: **204**
- `projection_valid=false`, `정규화 사양` 없음, 별도 Product Record는 `not_started`.
- 제조사 공식 제품 사양: https://www.gskill.com/specification/365/368/1624267006/Z5i-Mini-ITX-Case-Specification
- 제조사 공식 제품 개요: https://www.gskill.com/product/365/368/1624267006/Z5i-Mini-ITX-Case
- 제조사 모델명: **Z5i**, 파트 번호: **GC-MKGW1-Z5I**

| Wiki 현재 정보 | 제조사 확인 결과 | 수정 전 확인 |
|---|---|---|
| 307.5 × 190 × 417.5 mm | 공식 페이지에서 `L×W×H`로 명시 | 스키마의 `W/D/H`에 무조건 순서대로 입력 금지. 축 라벨 재대조 필요 |
| GPU 길이 330 mm (HDD 설치 시 230 mm) | 공식 사양과 일치 | HDD 조건을 별도 configuration/condition으로 명시 |
| CPU 쿨러 높이 70 mm 이하 | 공식 사양과 일치 | 최대치 조건을 유지 |
| 3 PCIe 슬롯, Mini-ITX, SFX PSU | 공식 사양과 일치 | slot-width/버전/보드 크기 등의 의미를 혼동하지 않는다 |
| 240/280 mm AIO, 4 mm 강화유리 | 공식 사양과 일치 | 제조사에서 확인된 위치(후면) 등 조건을 유지 |
| 출처 링크 없는 본문·이미지 | 새 공식 자료 연결 가능 | 기존 이미지 권리는 별도 조사. 자동 업로드 금지 |

현재 `get_wiki_product`의 `unresolved_fields`: `dimensions`, `material`, `pcie_slots`, `motherboard_support`, `psu_support`.

**결론:** 공식 근거가 존재하므로 source-backed Record 후보를 별도로 구성할 수 있다. 단, Wiki 치수의 축과 GPU/HDD 조건을 사실로 검증하고, 기존 페이지의 내용 손실 없는 최소 diff를 제시한 후 승인받는다.

## 공통 안전 규칙

1. 각 후보의 제품명·공식 모델·SKU/하드웨어 revision을 독립적으로 확인한다.
2. 기존 Wiki `revision_id` 일치, 기존 저장 Record(있는 경우) 해시 일치, 현재 게시 이력을 검증한다.
3. `normalize_product_record`/투영 검증에 통과하는 완전한 Record/출처를 만들되, 검증되지 않은 선택적 사실은 `unknown` 또는 비표시로 둔다.
4. 기존 위키 본문/이미지/리비전/제3자 수정을 보존하는 별도 **검토용 diff**를 작성한다.
5. **이 보고서만으로 새 DB Record 저장 또는 Wiki 수정/게시를 승인하지 않는다.** 후속 작업에서 명시 승인 절차를 거친다.

참고: [14개 누락 대상 및 전체 운영 감사](infobox-live-readonly-recheck-2026-11-07.md), [후속 작업 큐](queue.json).
