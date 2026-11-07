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
| 246 | LIAN LI A4-H2O | [공식 사양](https://lian-li.com/product/a4h2o/) | 11L, 326×140×244mm, CPU 55mm, GPU 최대 322mm, 240mm 라디에이터·팬 합계 최대 55mm. X5 Black / A5 Silver 두 모델 모두 PCIe 5.0 라이저 | 과거 PCIe 4.0 라이저형과 버전/옵션 구분 여부 추가 조사. 현재 2개 구성은 독립 의미 검토 전 보존 |
| 257 | MSI MPG B850I EDGE TI WIFI | [MSI 기술 사양](https://kr.msi.com/Motherboard/MPG-B850I-EDGE-TI-WIFI/Specification), [MSI 한국 데이터시트](https://storage-asset.msi.com/datasheet/mb/kr/MPG-B850I-EDGE-TI-WIFI.pdf) | 공식 영어 표제, 2×DDR5·128GB, Mini-ITX 170×170mm. M.2_1은 Ryzen 7000/9000에서 PCIe 5.0×4, 8000에서 PCIe 4.0×4. M.2_2는 PCIe 4.0×4 | Ryzen 8000 계열의 PCIe 확장 슬롯 대역폭/전원부 상세 조건을 검토해 더 정확히 표기. 한글 문서 제목은 별칭 처리 |
| 261 | NVIDIA RTX A4000 | [NVIDIA 제품 페이지](https://www.nvidia.com/en-us/products/workstations/rtx-a4000/), [NVIDIA 데이터시트](https://www.nvidia.com/content/dam/en-zz/Solutions/gtcs21/rtx-a4000/nvidia-rtx-a4000-datasheet.pdf) | 16GB ECC GDDR6, 6,144 CUDA cores, PCIe 4.0×16, 단일 슬롯, **보드 전력 140W**. NVIDIA PDF 원문 1페이지 표 직접 확인 | 위키 rev 821의 160W 값을 140W로 수정해야 하지만, 이번에는 위키 수정하지 않음. 보드 파트너별 크기 및 선택적 `unmapped_facts` 검토 |
| 269 | Phanteks T30-120 | [Phanteks 공식 사양](https://phanteks.com/product/t30-120/) | Hybrid/Performance/Advanced 1200/2000/3000RPM, 풍량 40.3/67/100.9CFM, 풍압 1.27/3.30/7.37mmH₂O, 120×120×30mm, 6년 보증. 단품·3팩 SKU 확인 | 작동 모드별 값을 하나의 전역 최댓값으로 축약하지 말 것 |

## 병합 후보 수정

- `Fractal Terra`: 데이터상 중복된 구 구성 2건을 병합 후보 목록에서 제외하여 **7개 → 5개** 대표 구성으로 축소. 옛 구성명과 새 구성명을 `approved_configuration_aliases`에 명시하고 동일한 CPU/GPU 수치임을 기록. 제조사 Spine 7단계별 전체 호환성 수치는 `official_spine_reference`에 별도 보존하여 향후 표시 정책 결정에 사용한다.
- `LIAN LI A3-mATX`: 기본형 Black/White 모델 번호를 `skus`에 추가. Wood Edition 및 Glass Edition은 이번 기본형 강철 사양 범위 밖으로 분리.
- 두 변경 후보 모두 `normalize_product_record`를 다시 호출한 결과 `ok=true`, `errors=[]`, `warnings=[]`. 다른 5건의 기존 검증 결과도 유지.
- `backend/app/plugin/identity_migration.py`의 `_preserve_facts`는 이제 SKU 옵션·조건별 구성의 내부 사실도 비교한다. 구성명을 정리할 때는 근거가 포함된 별칭을 사용하고, 사양 변화가 있다면 별도의 승인된 변경 사유가 없을 경우 거부한다.

## 남은 차단 조건

1. **전체 후보 7건의 `review_status=pending_official_fact_review` 유지.** 스키마 검사 통과는 모든 공식 필드 검증 완료나 운영 DB 이전 승인이 아님.
2. 공개/저장 Record에서 서로 다른 사양과 SKU 조건을 독립 확인한 뒤 `approved_field_overrides`의 포괄적인 검토 문구를 구체적 공식 근거로 교체해야 한다.
3. Wiki title에 따라 ID를 찾아주는 서버 조회, 기존 영수증 이력, 외부 이미지/작업 큐 참조 경로가 모두 정규 ID를 사용하도록 검증한다.
4. 운영 코드 PR #50 병합 및 배포 후 DB 사본 Dry-run을 거쳐야 운영 이관을 판단할 수 있다.
5. 현 시점 위키 문서 수정, 신규 Product Record 저장, 운영 DB 별칭 이전 **0건**.
