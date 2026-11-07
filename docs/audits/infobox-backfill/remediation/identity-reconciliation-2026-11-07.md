# SFFWiki Product ID 정합성 2차 검토 (AUDIT_ONLY)

- 실행일: 2026-11-07 (Asia/Seoul)
- 저장소/브랜치: `rokpolar/wiki-ai-extension` / `docs/infobox-remediation-2026-11`
- 기준: `product-id-queue.json`의 302/302 조회 완료. 8개 예외(2중 ID 7개, 게시 revision 차이 1개)에 한정.
- 읽기 전용 실행: `audit_wiki_pages`, `get_product_draft_status`, `get_wiki_product`, `get_wiki_page`, `find_matching_product_page`, MediaWiki 공개 revision API, GitHub 저장소 코드 열람. 실제 SFFWiki 쓰기/게시/Record 수정/이미지 업로드 **0건**.

## 결론

- 8개 모두 현재 위키 revision이 이전 manifest와 일치한다. 재감사 run: `audit-20261107T025346Z-71e761f7` (`writes=none`).
- 7개는 동일 위키 제목에 대해 *저장 Product Record ID와 게시 영수증 Product ID가 서로 다름*. 직접 ID별로 조회해 확인했다. 아직 canonical ID를 확정하거나 물리적 Record 이전을 수행하지 않았다.
- 1개(`Intel Core i5-12400F`)는 게시 리비전 차이 원인을 **이미지 필드 추가 1줄**로 규명했다. Product ID 자체나 정규화 사양은 바뀌지 않았다. 게시 영수증 rev 386과 실시간 위키 rev 393은 구분해 유지한다.
- 단일 권고 원칙: 이미 공개된 ID를 우선 *후보*로 검토하여 게시 계보의 연속성을 유지하되, 원본 Record의 출처/조건별 사양/SKU를 유실하지 않아야 한다. 공식 모델명이 현재 게시 ID에 반영되지 않은 MSI/NVIDIA는 별도의 정규 ID 매핑과 이력 보존이 필요하다. 이후 사용자 지시에 따라 정규 ID 매핑을 확정했으며 서버 이전은 별도 단계다.

## 구현 근거와 보류 원칙

- `backend/app/plugin/workflow.py` `status()`는 저장 Record의 `product_id`와 `document_publications`의 `product_id`를 제목 기준으로 합친다. 서로 다르면 `ambiguous`를 반환하고 `select product_id`를 요구한다.
- `backend/app/products/normalize.py`의 `canonical_product_id(category, manufacturer, model)`은 제조사/모델의 `identity_key()`에서 `category:maker:model` 형태를 도출한다. 하지만 모델을 영문/한국어/유통명 중 무엇으로 확정하는지는 별개 결정이다.
- `backend/app/products/page_identity.py`는 비슷한 제목만으로 동일 제품을 입증하지 않는다. 공개 위키 투영/인포박스·저장 Record·공식 출처의 정합성을 확인해야 한다.
- `backend/app/products/wiki_record.py`는 현재 위키 투영을 기준으로 읽는다. 저장 Record로 최신 위키 내용을 무조건 덮어쓰지 않는다.
- `find_matching_product_page`가 7개 대상 모두 기존 대상 제목을 찾았으나 `identity_confirmed=false`여서 자동 편집 판단 근거로는 불충분하다.

## 7개 이중 Product ID 상세 검토

| Queue | 문서 | 저장된 Record ID | 게시 영수증 ID | 권고 방향 |
|---:|---|---|---|---|
| 140 | ASUS ROG STRIX Z890-I GAMING WIFI | `motherboard:asus:rog-strix-z890-i-gaming-wifi` | `motherboard:asus:rogstrixz890igamingwifi` | 게시 ID 유지 검토 |
| 175 | Fractal Terra | `fractal-design-terra` | `case:fractaldesign:terra` | 게시 ID 유지 검토 |
| 245 | LIAN LI A3-mATX | `case:lian-li:a3-matx` | `case:lianli:a3matx` | 게시 ID 유지 검토 |
| 246 | LIAN LI A4-H2O | `case:lian-li:a4-h2o` | `case:lianli:a4h2o` | 게시 ID 조건부 검토 |
| 257 | MSI MPG B850I 엣지 TI WIFI | `motherboard:msi:mpg-b850i-edge-ti-wifi` | `motherboard:msi:mpgb850i엣지tiwifi` | 공식 모델 정규 ID 선택 / 데이터 이전 대기 |
| 261 | NVIDIA RTX A4000 D6 16GB | `gpu:nvidia:rtx-a4000-16gb` | `gpu:nvidia:rtxa4000d616gb` | 모델/출처 정책 확인 후 결정 |
| 269 | Phanteks T30-120 | `fan:phanteks:t30-120` | `fan:phanteks:t30120` | 게시 ID 유지 검토 |

### 140. ASUS ROG STRIX Z890-I GAMING WIFI (위키 rev 594)

- 저장 Record: `motherboard:asus:rog-strix-z890-i-gaming-wifi` / 게시 영수증: `motherboard:asus:rogstrixz890igamingwifi`. 현재 원본 Record는 전자에만 있고 후자는 게시 이력만 있다.
- 증거: 저장 Record는 RAM 슬롯 2개·최대 128 GB를 포함하지만, 공개 투영은 VRM·M.2 정보를 포함함. 공통 필드 소켓/칩셋/메모리 규격은 일치.
- 해결 전 검토:
  - 두 저장소의 필드 합집합을 공식 출처로 검증
  - 기존 기록의 canonical ID 변경/별칭 매핑 정책 승인
- 상태: `reviewed_readonly` / `canonical_selection=pending` / `wiki_write=none` / `record_write=none`.

### 175. Fractal Terra (위키 rev 817)

- 저장 Record: `fractal-design-terra` / 게시 영수증: `case:fractaldesign:terra`. 현재 원본 Record는 전자에만 있고 후자는 게시 이력만 있다.
- 증거: 저장 Record 구성 2개, 공개 위키 구성 5개. 저장 Record는 Graphite/Silver/Jade의 3종 SKU 범위 출처를 갖지만 skus 배열은 비어 있음. 제목 Fractal Terra와 인포박스 Fractal Design Terra가 다름.
- 해결 전 검토:
  - 현재 구성 5개와 저장 Record의 조건별 사양 병합 검증
  - 제조사 색상 SKU 3종에 대한 skus 구조화 및 제목 정책 결정
- 상태: `reviewed_readonly` / `canonical_selection=pending` / `wiki_write=none` / `record_write=none`.

### 245. LIAN LI A3-mATX (위키 rev 812)

- 저장 Record: `case:lian-li:a3-matx` / 게시 영수증: `case:lianli:a3matx`. 현재 원본 Record는 전자에만 있고 후자는 게시 이력만 있다.
- 증거: 저장 Record 사양 필드 3개·구성 0개, 현재 위키 사양 필드 7개·구성 3개. 저장 Record만으로 재투영하면 현행 치수·재질·냉각/호환성 정보가 유실될 수 있음.
- 해결 전 검토:
  - 현재 위키의 사양/배치 조건을 보존하면서 공식 제품 사양 재검증
  - 현재 게시 ID를 유지하고 구 Record를 이전/참조할지 결정
- 상태: `reviewed_readonly` / `canonical_selection=pending` / `wiki_write=none` / `record_write=none`.

### 246. LIAN LI A4-H2O (위키 rev 814)

- 저장 Record: `case:lian-li:a4-h2o` / 게시 영수증: `case:lianli:a4h2o`. 현재 원본 Record는 전자에만 있고 후자는 게시 이력만 있다.
- 증거: 두 기록의 치수/부피/PCIe 슬롯 등 기본 사양은 호환되지만 저장 Record에는 PCIe 5.0 라이저의 X5/A5 SKU 2개가 있고 공개 투영 skus는 0개. 모델/라이저 옵션 범위 확인 필요.
- 해결 전 검토:
  - X5/A5 및 실제 공개 문서의 라이저 버전·옵션 범위 확인
  - 하드웨어 revision 분리 필요 여부와 canonical ID 승인
- 상태: `reviewed_readonly` / `canonical_selection=pending` / `wiki_write=none` / `record_write=none`.

### 257. MSI MPG B850I 엣지 TI WIFI (위키 rev 595)

- 저장 Record: `motherboard:msi:mpg-b850i-edge-ti-wifi` / 게시 영수증: `motherboard:msi:mpgb850i엣지tiwifi`. 현재 원본 Record는 전자에만 있고 후자는 게시 이력만 있다.
- 증거: 저장 Record 모델명은 MPG B850I EDGE TI WIFI(영문 공식 표기), 공개 투영은 MPG B850I 엣지 TI WIFI(혼용). 저장 Record에 메모리 슬롯/최대 용량/치수 및 M.2 조건 정보가 더 있음.
- 해결 전 검토:
  - 영문 공식 표기와 한국어 문서 제목의 정체성/별칭 정책 결정
  - 이전 ID 재사용 또는 공개 ID 유지의 데이터 이전 절차 결정
- 상태: `reviewed_readonly` / `canonical_selection=pending` / `wiki_write=none` / `record_write=none`.

### 261. NVIDIA RTX A4000 D6 16GB (위키 rev 821)

- 저장 Record: `gpu:nvidia:rtx-a4000-16gb` / 게시 영수증: `gpu:nvidia:rtxa4000d616gb`. 현재 원본 Record는 전자에만 있고 후자는 게시 이력만 있다.
- 증거(재확인): 저장 Record의 board_power=140 W, 현재 위키 board_power=160 W. NVIDIA 공식 제품 페이지·gtcs21 PDF는 140 W지만 다른 공식 products/workstations PDF는 160 W이므로 제조사 공식 자료끼리 충돌한다. 기존 자료의 '두 공식 PDF 모두 140 W' 서술은 오류였다. 모델 표기 GDDR6 ECC/GDDR6 및 정규 모델명/문서명 차이도 남아 있다.
- 해결 전 검토:
  - NVIDIA 공식 자료가 140 W 및 160 W로 상충하므로 revision/정오표 적용 범위를 확인하기 전에는 board_power를 확정하거나 위키에 쓰지 않는다.
  - 공식 모델명 RTX A4000과 문서 제목의 유통명 D6 16GB 정체성 정책 결정
  - 해결 전 board_power 자동 채택·ID 합병·공개 갱신 금지
- 상태: `reviewed_readonly` / `canonical_selection=pending` / `wiki_write=none` / `record_write=none`.

### 269. Phanteks T30-120 (위키 rev 816)

- 저장 Record: `fan:phanteks:t30-120` / 게시 영수증: `fan:phanteks:t30120`. 현재 원본 Record는 전자에만 있고 후자는 게시 이력만 있다.
- 증거: 저장 Record에는 팬 두께 30mm, 속도 모드 Hybrid/Performance/Advanced 3개 구성, 단품/3팩 SKU 2개가 있으나 공개 투영에는 해당 조건/sku 배열이 없음. 팬 속도·풍량·풍압의 주요 수치는 양쪽에서 일치.
- 해결 전 검토:
  - 속도별 조건과 SKU 2개를 공식 제품 근거로 확인 후 보존
  - 기존 게시 ID를 canonical로 재사용할지 승인
- 상태: `reviewed_readonly` / `canonical_selection=pending` / `wiki_write=none` / `record_write=none`.

## Intel Core i5-12400F 리비전 386 → 393 증거 검토

- 큐 index `205`, 문서 `Intel Core i5-12400F`, Product ID `cpu:intel:corei512400f`.
- 서버 게시 이력 `sub_75d9285ae2d444d5`는 rev **386**. 현재 위키와 기존 manifest는 rev **393**.
- MediaWiki revisions API에서 rev 393의 `parentid=386`, 두 편집 모두 `Sffwikibot` 수행 확인. 393의 편집 시각 `2026-10-29T06:23:09Z`, 요약은 정확한 CPU 모델 이미지 추가.
- MediaWiki compare API `fromrev=386&torev=393`의 diff에서 유일한 변경행은 `|사진=Intel Core i5-12400F ... .jpg` 한 줄 추가. CPU 사양, 출처 링크 및 정규화 사양을 바꾼 행은 없음.
- 따라서 이전의 `PUBLICATION_REVISION_DRIFT`는 **원인이 설명된 후속 이미지 편집**으로 분류한다. 기존 게시 영수증의 revision을 393으로 위조/수정하지 않으며 이후 작업의 optimistic lock 기준은 새롭게 읽은 위키 revision이다.
- 원래 비공개 Draft `drf_2240a6949d8b4c68`(`preview_verified`)는 별도 보존한다. 이미지의 권리 자체를 이 조사에서 새로 검증했다고 주장하지 않는다.
- 증거 API: `https://sffwiki.org/api.php?action=query&prop=revisions&titles=Intel_Core_i5-12400F&rvstartid=393&rvendid=386&rvprop=ids%7Ctimestamp%7Cuser%7Ccomment&format=json` 및 `https://sffwiki.org/api.php?action=compare&fromrev=386&torev=393&format=xml`.
- 상태: `reviewed_readonly`, `revision_delta_explained=image_only`, `ledger_unchanged=true`. 실제 최신 게시 영수증 갱신/위키 수정 0건.

## NVIDIA RTX A4000의 공식 출처 상충 — 원문 재검증 정정

- NVIDIA 공식 제품 페이지 `https://www.nvidia.com/en-us/products/workstations/rtx-a4000/`: Max Power Consumption **140 W**.
- NVIDIA 공식 PDF A(©2022 MAY22) `https://www.nvidia.com/content/dam/en-zz/Solutions/products/workstations/nvidia-rtx-a4000-datasheet.pdf`: Total Board Power **160 W**. 별도 공식 PDF B(©2022 MAY22) `https://www.nvidia.com/content/dam/en-zz/Solutions/gtcs21/rtx-a4000/nvidia-rtx-a4000-datasheet.pdf`: **140 W**. 두 PDF의 첫 페이지를 직접 대조했으며 상충한다.
- SFFWiki 저장 Record는 **140 W**, 현재 위키 rev 821은 **160 W**다. 공식 자료에도 두 값이 공존한다. 따라서 위키 160 W가 오기라고 단정할 수 없으며 단일 정규값 선택을 보류한다. 양쪽 사양은 source_conflicts로 남기고 과거 게시 영수증은 보존한다.
- 공식 제품명은 **NVIDIA RTX A4000**이다. 현재 문서 제목의 `D6 16GB` 표현은 구 제목/별칭으로 보존한다. 사용자 지시에 따라 신규 정규 ID `gpu:nvidia:rtxa4000`을 채택하되, 실제 Product Record 이전 전에는 임의 저장하거나 새 위키 문서를 생성하지 않는다.

## 승인/후속 작업

1. canonical Product ID 원칙을 승인한다. 권고: 140/175/245/246/269는 기존 게시 ID를 우선 채택하되 조건·SKU를 대조해 데이터 손실 없는 이전 계획을 세운다. MSI 257과 NVIDIA 261은 공식 영문 모델 기준의 새 정규 ID를 배정하되, 별도 DB 이전과 출처 검증이 완료되기 전에는 Wiki/Record를 변경하지 않는다.
2. 공식 제품 사양과 모델 옵션을 확인하고 `source_conflicts` / `skus` / `configurations`를 분리한다. 특히 NVIDIA의 공식 자료 140/160 W 충돌은 불확정 상태로 보존한다. A4-H2O의 라이저 세대/구성 조건도 단일 옵션으로 덮어쓰지 않는다.
3. 기존 저장 Record는 삭제하지 않는다. 기존 ID, record_hash, 게시 submission, wiki revision을 기록하고, 이력 보존/alias 또는 DB migration 설계 및 사용자 승인을 거친다.
4. 이미지 권리, 본문, 표준 인포박스 투영을 검토한 다음, 새 최신 revision guard로 검증한다.
5. 실제 저장/게시/Backfill은 별도 요청과 필요한 승인 절차가 있을 때만 실행한다.

이 보고서는 읽기 전용 조사 기록이다. **canonical ID 결정/병합을 수행한 기록이 아니다.**

## 정규 Product ID 계획 확정 (2026-11-07 후속 결정)

- 사용자 지시: 새 ID를 허용하며 추후 명명 규칙과 데이터 상태가 깔끔하게 유지되는 방식을 우선한다.
- 기준: `카테고리:정규화된 제조사:정규화된 공식 모델`. 7건 중 기존 게시 ID가 이미 적합한 5건은 유지하고 MSI/NVIDIA만 공식 영문 모델 기준 새 ID를 선택했다.
- 정규 매핑, 과거 Record/게시 ID, 출처 검증/이전 전 조건은 [canonical-product-id-plan.json](canonical-product-id-plan.json)에 저장했다.
- 실제 DB alias 추가·Record 이전·문서명 이동·위키 수정은 아직 실행하지 않았다. 현재 운영 조회의 `ambiguous`는 이 계획만으로 사라지지 않는다.
- 오류 정정에 대한 재정정: 과거 '공식 PDF 160 W' 기록이 오히려 맞았던 한 PDF가 존재한다. NVIDIA의 products/workstations PDF는 160 W이고 gtcs21 PDF는 140 W다. '두 공식 PDF 모두 140 W'라는 직전 수정 기록은 사실 오류였으므로 철회한다. [공식 출처 충돌 분석](nvidia-rtx-a4000-official-power-conflict.md).

참고: 2026-11-07 후속 검증에 따른 최신 정정은 [NVIDIA RTX A4000 공식 전력 출처 충돌 보고서](nvidia-rtx-a4000-official-power-conflict.md)를 우선한다. 본 문서의 초기 조사 기록은 위키에 반영된 결정이 아니다.

## 후속 확정: NVIDIA RTX A4000 160 W 편집 선택 (2026-11-07)

위의 NVIDIA 140 W/160 W 조사·보류 문단은 당시 이력이다. **최신 결정은 다음과 같다.**

- 사용자 지시로 SFFWiki 정규 `gpu:nvidia:rtxa4000`의 `board_power` 값을 **160 W**로 채택한다. 공식 근거는 [NVIDIA products/workstations PDF](https://www.nvidia.com/content/dam/en-zz/Solutions/products/workstations/nvidia-rtx-a4000-datasheet.pdf)다.
- 공식 제품 페이지/gtcs21 PDF의 140 W는 정오표로 확인된 값이 아니므로 잘못된 출처라고 단정하지 않는다. 140 W Legacy Record, 양쪽 공식 링크, 출처 차이 메모 및 원본 스냅샷을 모두 보존한다.
- RTX A4000도 `approved` / `backup_copy_only`에 포함하며 7건 전체의 SQLite **사본** 이전을 검증한다. 원본 DB·실제 Wiki 수정·PR 병합은 여전히 별도 승인 대상이다.
- 새 Record의 활성 `source_conflicts`는 비워 160 W가 렌더링되도록 하고, 출처 차이는 `unmapped_facts.board_power_official_document_discrepancy`와 [결정 문서](nvidia-rtx-a4000-official-power-conflict.md)에 보존한다.
