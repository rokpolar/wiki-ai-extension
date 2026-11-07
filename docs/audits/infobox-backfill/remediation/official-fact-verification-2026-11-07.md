# 7개 정규 Product ID 병합 후보 — 제조사 공식 자료 재검증

- 일시: 2026-11-07
- 범위: Product ID 충돌에 해당하는 7개 Product Record 후보
- 상태: 읽기 전용 출처 검증 + [병합 후보 JSON](canonical-merged-record-candidates.json) 갱신. 운영 데이터 변경 없음.
- 기준: `canonical-product-id-plan.json`, `canonical-migration-runbook.md`.
- 최종 위키 읽기 전용 재검사: `audit-20261107T035348Z-c02cf6ce` (`writes=none`). 7개 문서의 wiki revision은 전부 기존 manifest와 일치. Fractal Terra만 별도의 인포박스 이름/문서 제목 불일치 경고가 남아 있음.

## 공식 근거와 검증 결과

| Queue | 대상 제품 | 제조사 공식 근거 | 검증한 핵심 값 | 남은 결정 |
|---:|---|---|---|---|
| 140 | ASUS ROG STRIX Z890-I GAMING WIFI | [ASUS 기술 사양](https://rog.asus.com/kr/motherboards/rog-strix/rog-strix-z890-i-gaming-wifi/spec/), [제품 소개](https://rog.asus.com/kr/motherboards/rog-strix/rog-strix-z890-i-gaming-wifi/) | LGA1851/Z890, DDR5 2슬롯·최대 128GB, VRM 10(110A)+1(90A)+2(90A)+1(80A), Gen5 M.2 2개. M.2_2 사용 시 PCIe x16 슬롯 x8 | 기타 미검증 필드 및 제목/정규 ID 연결 재검토 |
| 175 | Fractal Design Terra | [Graphite](https://www.fractal-design.com/products/cases/terra-series/terra/terra-graphite/), [Silver](https://www.fractal-design.com/products/cases/terra-series/terra/terra-silver/), [Jade](https://www.fractal-design.com/products/cases/terra-series/terra/terra-jade/), [CPU/GPU 호환성](https://support.fractal-design.com/support/solutions/articles/4000194849-terra-cpu-cooler-gpu-support) | 색상 SKU 3개: FD-C-TER1N-01/02/03. 10.4L, 343×153×218mm. Spine 7단계별 CPU 쿨러 높이 77/72/67/62/57/53/48mm, GPU 두께(높이 131mm) 43/48/53/58/63/67/72mm, GPU 높이 145mm일 때 33/38/43/48/53/57/62mm. 라디에이터 장착 시 GPU 길이 200mm | 구 구성 2개와 공개 구성 2개의 동등성을 공식 수치로 확인해 alias 매핑. 문서 표제와 정규 이름 정합성, 공개 표시 시 전체 14개 조건을 한꺼번에 노출할지 결정 |
| 245 | LIAN LI A3-mATX | [공식 사양](https://lian-li.com/product/a3-matx/) | 26.3L, 본체 443×194×321.5mm(받침 포함), CPU 165mm, GPU 최대 415mm, 확장 슬롯 4개. 기본형 강철 모델 번호 A3-mATX BLACK / WHITE를 SKU 2개로 추가 | Wood Edition, Glass Edition은 공식 표에서 별도 Edition으로 구분. 기본형의 강철 재질을 다른 Edition에 자동 상속하지 말 것 |
| 246 | LIAN LI A4-H2O | [제조사 현행 사양](https://lian-li.com/product/a4h2o/), [일본 공식 유통사 제품 사양](https://dirac.co.jp/a4h2o/) | 11L, 326×140×244mm, CPU 55mm, GPU 최대 322mm, 240mm 라디에이터·팬 합계 최대 55mm. 출시형 X3/A3(PCIe 3.0)·X4/A4(PCIe 4.0), 현행 X5/A5(PCIe 5.0) 총 6개 라이저 번들 SKU 확인 | 6개 SKU는 같은 케이스 문서의 라이저 번들 옵션으로 보존하고, 실제 섀시 하드웨어 리비전이 별도라는 근거가 나오기 전에는 임의로 문서를 분리하지 않음 |
| 257 | MSI MPG B850I EDGE TI WIFI | [MSI 기술 사양](https://kr.msi.com/Motherboard/MPG-B850I-EDGE-TI-WIFI/Specification), [MSI 한국 데이터시트](https://storage-asset.msi.com/datasheet/mb/kr/MPG-B850I-EDGE-TI-WIFI.pdf) | 공식 영어 표제, 2×DDR5·128GB, Mini-ITX 170×170mm. M.2_1은 Ryzen 7000/9000에서 PCIe 5.0×4, 8000에서 PCIe 4.0×4. M.2_2는 PCIe 4.0×4 | Ryzen 8000 계열의 PCIe 확장 슬롯 대역폭/전원부 상세 조건을 검토해 더 정확히 표기. 한글 문서 제목은 별칭 처리 |
| 261 | NVIDIA RTX A4000 | [제품 페이지 140W](https://www.nvidia.com/en-us/products/workstations/rtx-a4000/), [공식 PDF 140W](https://www.nvidia.com/content/dam/en-zz/Solutions/gtcs21/rtx-a4000/nvidia-rtx-a4000-datasheet.pdf), [공식 PDF 160W](https://www.nvidia.com/content/dam/en-zz/Solutions/products/workstations/nvidia-rtx-a4000-datasheet.pdf) | 16GB ECC GDDR6, 6144 CUDA, PCIe 4.0×16, 단일 슬롯은 확인. **보드 전력은 제조사 내부 140W/160W 충돌** | 단일 정규 power 값 보류 및 `source_conflicts` 보존. 위키 160W 자동 변경 금지. [상세 정정](nvidia-rtx-a4000-official-power-conflict.md) |
| 269 | Phanteks T30-120 | [Phanteks 공식 사양](https://phanteks.com/product/t30-120/) | Hybrid/Performance/Advanced 1200/2000/3000RPM, 풍량 40.3/67/100.9CFM, 풍압 1.27/3.30/7.37mmH₂O, 120×120×30mm, 6년 보증. 단품·3팩 SKU 확인 | 작동 모드별 값을 하나의 전역 최댓값으로 축약하지 말 것 |

## 병합 후보 수정

- `Fractal Terra`: 데이터상 중복된 구 구성 2건을 병합 후보 목록에서 제외하여 **7개 → 5개** 대표 구성으로 축소. 옛 구성명과 새 구성명을 `approved_configuration_aliases`에 명시하고 동일한 CPU/GPU 수치임을 기록. 제조사 Spine 7단계별 전체 호환성 수치는 `official_spine_reference`에 별도 보존하여 향후 표시 정책 결정에 사용한다.
- `LIAN LI A3-mATX`: 기본형 Black/White 모델 번호를 `skus`에 추가. Wood Edition 및 Glass Edition은 이번 기본형 강철 사양 범위 밖으로 분리.
- 두 변경 후보 모두 `normalize_product_record`를 다시 호출한 결과 `ok=true`, `errors=[]`, `warnings=[]`. 다른 5건의 기존 검증 결과도 유지.
- `backend/app/plugin/identity_migration.py`의 `_preserve_facts`는 이제 SKU 옵션·조건별 구성의 내부 사실도 비교한다. 구성명을 정리할 때는 근거가 포함된 별칭을 사용하고, 사양 변화가 있다면 별도의 승인된 변경 사유가 없을 경우 거부한다.

## 남은 차단 조건

1. **후속 승인 상태:** 7건 모두 스키마를 통과했다. 처음에는 6건을 `approved`로 두고 NVIDIA를 공식 140W/160W 자료 충돌로 보류했으나, 이후 사용자 결정으로 160W를 선택하여 7건 모두 `approved` 및 `approval_scope=backup_copy_only`로 변경했다. 운영 DB 이전과 Wiki 수정은 승인·실행하지 않았다.
2. 저장/위키 공통 필드 차이 32개(사용자 선택 160W NVIDIA board_power 포함)에 출처 URL과 구체적 이유를 연결했다. NVIDIA 공식 140W·160W 자료 차이는 [이력 보고서](nvidia-rtx-a4000-official-power-conflict.md)에 별도로 기록했다. 나머지 단독 필드와 원본 출처 범위는 최종 검토 후 승인한다.
3. Wiki title에 따라 ID를 찾아주는 서버 조회, 기존 영수증 이력, 외부 이미지/작업 큐 참조 경로가 모두 정규 ID를 사용하도록 검증한다.
4. 운영 코드 PR #50 병합 및 배포 후 DB 사본 Dry-run을 거쳐야 운영 이관을 판단할 수 있다.
5. 현 시점 위키 문서 수정, 신규 Product Record 저장, 운영 DB 별칭 이전 **0건**.

## 후속 검토 — 명명/라이저 세대·출처 범위·데이터 유실 (2026-11-07)

- **LIAN LI A4-H2O**: LIAN LI 현재 제품 페이지는 X5(검정)·A5(은색) PCIe 5.0 번들을 설명한다. 공식 일본 유통사 Dirac의 동일 제품 페이지와 2022년 초기 출시 자료에서 X3/A3 PCIe 3.0, X4/A4 PCIe 4.0을 확인했다. 이에 따라 [병합 후보](canonical-merged-record-candidates.json)에 역사적 SKU 4개를 더해 **총 6개**로 기록했다. 새로운 하드웨어 리비전 ID나 별도 위키 페이지는 아직 생성하지 않았다. 변경 후 SFFWiki 정규화 검증은 오류·경고 0건.
- **Fractal Terra**: [공식 Product Sheet](https://www.fractal-design.com/app/uploads/2023/05/Terra_Product-sheet_EN.pdf)의 5페이지에서 CPU 공간 최대 구성은 확장 슬롯 2개, GPU 공간 최대 구성은 3개라고 구분한다. 따라서 현재 정규화 투영의 기본 2개 + GPU 우선 조건 3개 설명을 사실 근거 있는 구성별 표기로 분류한다.
- **MSI/NVIDIA 출처 적용 범위 보존**: 공개 위키의 기존 소스에는 한국어/유통명 기준 `applies_to.model`이 들어 있다. 이를 새 공식 모델명으로 직접 덮어쓰지 않고, 원본 출처 범위는 유지했다. MSI의 `form_factor`와 `vrm` 필드는 동일 제조사의 공식 사양/제품 소개 출처 ID로 다시 연결했다. NVIDIA 기존 출처의 유통명 적용 범위도 역사적 증거로 유지했다. 두 후보 모두 SFFWiki 정규화 검증을 다시 통과했다.
- **필드별 검토**: 저장 Record와 공개 위키 공통 차이 32개에는 필드별 공식 URL과 이유를 기록했다. NVIDIA board_power는 사용자 요청대로 공식 workstations PDF의 160W를 선택하고, 기존 140W Record와 공식 140W 출처는 이력으로 보존했다. 운영 DB 적용은 승인하지 않는다.
- **마이그레이션 코드**: 조건별 SKU 수치/색상뿐 아니라 `revisions`, `source_conflicts`, `unmapped_facts`, 기존 `aliases`, 하드웨어 리비전과 출처 `applies_to` 범위를 보호한다. 오프라인 후보 7건을 공개 투영과 비교하는 회귀 테스트를 추가했다.
- 실제 운영 DB alias/Record 이전·위키 편집·이미지 업로드 **0건**.

## 긴급 출처 정정 — 동일한 NVIDIA 공식 PDF 두 경로가 서로 다른 전력을 기재

- 이전 이 보고서에는 'NVIDIA 공식 자료 140W이므로 위키 160W가 잘못됐다'고 설명했으나, NVIDIA 공식 PDF `products/workstations` 경로의 첫 페이지는 **160 W**, `gtcs21` 경로의 첫 페이지는 **140 W**다.
- 두 파일이 모두 ©2022 MAY22임을 화면으로 재확인했다. 제조사 공식 출처만으로 어느 값이 올바른지 확정할 수 없다.
- 이 발견 직후에는 GPU 후보를 `blocked_official_source_conflict`로 보류하고 확정 board_power를 제외했다. 이후 사용자의 160W 선택 결정에 따라 `board_power=160W`, `review_status=approved`, `approval_scope=backup_copy_only`로 재변경했다. 공식 140W 출처 차이는 역사적 증거로 보존하며 Wiki rev 821의 160W는 변경하지 않는다.
- [상충 증거 정리](nvidia-rtx-a4000-official-power-conflict.md)를 우선 참조한다.

## 후속 편집 결정: SFFWiki 기준 160 W (2026-11-07)

- 공식 PDF와 제품 페이지 사이의 불일치는 유효한 조사 결과다. 다만 사용자가 `board_power=160 W`를 SFFWiki 기준값으로 명시 결정했다.
- `canonical-merged-record-candidates.json`의 queue 261은 160W가 확정 필드이며 140W 공식 출처는 원본 데이터와 역사적 증거에 남는다.
- 7개 제품 모두 `approved` / `backup_copy_only`이다. PR #50의 실제 SQLite 사본 마이그레이션은 아직 수행하지 않았다. 운영 DB와 Wiki의 수정 승인은 별도 단계다.
