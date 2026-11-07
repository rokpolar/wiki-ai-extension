# SFFWiki 정규 ID 병합 후보 — 69개 정규화 필드 검토

- 날짜: 2026-11-07
- 작업 브랜치: `feat/canonical-product-id-alias-migration` / Draft PR #50
- 범위: ID 이중 계보 7개 (queue 140, 175, 245, 246, 257, 261, 269)
- 원본 자료: `canonical-merged-record-candidates.json`의 `field_review`, `unchanged_common_field_review`, `candidate_only_field_review`, `unmapped_fact_review`
- 작업 방식: 기존 SFFWiki Record와 공개 문서 투영, 제조사 공식 사양을 읽고 후보 및 검증 코드를 수정함. **위키/운영 Record/SQLite 원본에 쓰기 0건**.

## 필드별 상태 요약

| 대상 (queue) | 정규화 필드 | 양쪽 값 차이·근거 | 양쪽 일치·출처 보존 | 후보에만 존재 |
|---|---:|---:|---:|---:|
| ASUS Z890-I (140) | 8 | 1 | 5 | 2 |
| Fractal Terra (175) | 8 | 4 | 3 | 1 |
| LIAN LI A3-mATX (245) | 8 | 1 | 6 | 1 |
| LIAN LI A4-H2O (246) | 8 | 4 | 3 | 1 |
| MSI MPG B850I (257) | 9 | 3 | 3 | 3 |
| NVIDIA RTX A4000 (261) | 17 | 11 | 0 | 6 |
| Phanteks T30-120 (269) | 11 | 8 | 2 | 1 |
| **계** | **69** | **32** | **22** | **15** |

- **차이 32개**: 기입 내용·조건·단위 차이에 제조사 URL과 필드별 사유를 연결했다. NVIDIA 전력은 실질적인 오류(제조사 140 W vs 현재 위키 160 W)로 별도 위키 교정이 필요하다.
- **같은 값 22개**: 저장 Record와 현재 위키의 주요 값이 일치하고, 병합 후보에도 그 값을 유지한다. 각 항목의 기존 소스 ID와 제조사 URL이 유지됐는지 기록했다. '같다'는 사실 자체만으로 외부 근거를 새로 검증했다고 주장하지 않는다.
- **후보 전용 필드 15개**: 9개는 공식 제조사 사양이 근거다. ASUS 메모리 슬롯·용량, Terra/A3/A4의 제조사 표기 용적 방식, MSI 메모리 슬롯·용량·170×170 mm 크기, Phanteks 30 mm 두께.
- **나머지 6개**: NVIDIA 후보의 boost_clock, thickness, chip_tdp, recommended_psu, release_date, price는 근거 부족에 따른 `state=unknown`. 제품값을 임의로 생성하지 않았다.
- 정규화 필드 **69/69**에 구체적인 검토 분류를 연결했다. 이는 *필드 검토 기록의 완성*을 뜻하며 별칭 마이그레이션 승인과는 다르다.

## NVIDIA 미정규 사실의 사양/이력 구분

- 원본 저장 Record의 `unmapped_facts` 14개 중 GPU 코어 분류, 대역폭, 출력 포트·인코더 등 **13개 제조사 기술 사실은 보존**한다.
- 마지막 1개인 `wiki_identity_note`는 과거 위키 revision 102를 언급하는 ID 대조 메모다. 현재 공개 문서의 revision은 821이므로 새 기술 사양 Record에 복사하지 않는다.
- 원문 메모는 후보 상단 `historical_evidence_note.original_entry`로 보존했고, 기존 Legacy Record 원본은 건드리지 않았다.
- 마이그레이터는 `approved_unmapped_fact_extractions`의 명시적인 이유와 `evidence_destination=immutable_original_record_snapshot`이 없으면 **해당 메모 제거를 거부**한다. 실제 이전 시 `product_identity_migrations.original_record_json`에 원본 14개 사실과 메모를 보존한다.
- 정규화 검증: 새 후보 13개 미정규 사실과 그 출처는 보존되며 `normalize_product_record`는 `ok=true`를 반환한다. `unmapped_facts`가 인포박스 지원 필드가 아니라는 경고는 예상된 동작이다.

## 공식 출처 및 조건별 범위

- [ASUS 기술 사양](https://rog.asus.com/kr/motherboards/rog-strix/rog-strix-z890-i-gaming-wifi/spec/): DDR5 2슬롯/최대 128 GB, Z890, Gen5 M.2 공유 레인.
- [Fractal Terra 제품시트](https://www.fractal-design.com/app/uploads/2023/05/Terra_Product-sheet_EN.pdf), [공식 CPU/GPU 호환성 표](https://support.fractal-design.com/support/solutions/articles/4000194849-terra-cpu-cooler-gpu-support): Spine 7단계 및 GPU 높이에 따른 제한. 최대 CPU 공간 구성 2슬롯, GPU 공간 최대 구성 3슬롯. 전체 수치는 별도 메타데이터에 유지.
- [LIAN LI A3-mATX](https://lian-li.com/product/a3-matx/): 기본 강철형 Black/White는 같은 모델의 SKU로 보존하며, Wood/Glass Edition의 재질은 기본형 사양에서 분리한다.
- [LIAN LI A4-H2O](https://lian-li.com/product/a4h2o/), [공식 일본 유통사 Dirac](https://dirac.co.jp/a4h2o/): PCIe 3.0(X3/A3), PCIe 4.0(X4/A4), PCIe 5.0(X5/A5) 라이저 번들 6종. 섀시 자체의 새 하드웨어 revision으로 자동 처리하지 않는다.
- [MSI B850I 기술 사양](https://kr.msi.com/Motherboard/MPG-B850I-EDGE-TI-WIFI/Specification): 2 DDR5 DIMM, 128 GB, Mini-ITX 170×170 mm, Ryzen 세대별 PCIe M.2 지원. 이전 한글 문서명 출처의 `applies_to.model`은 원본 증거로 보존한다.
- [NVIDIA RTX A4000](https://www.nvidia.com/en-us/products/workstations/rtx-a4000/): 16GB ECC GDDR6, 싱글 슬롯, 4.4×9.5인치, 140 W. 공개 위키 160 W는 독립 리비전 보호를 거쳐 정정한다.
- [Phanteks T30-120](https://phanteks.com/product/t30-120/): 120×120×30 mm, 세 작동 모드, 단품/3팩 SKU, 6년 보증.

## 마이그레이션 차단 조건 및 다음 실행

- `review_status`는 7/7건 모두 `pending_official_fact_review`이며, 코드의 `review_status=approved` 검사를 통과할 수 없다. 이 문서나 필드 분류가 자동 승인 신호가 되어서는 안 된다.
- 운영자 최종 검토: 제조사 명칭/버전·단독 필드·SKU의 전체 범위, 과거 원본 출처와 신규 출처의 양립, 복사본에서의 정상 조회, active Draft/제3 ID 여부, 최신 Wiki revision.
- 향후 운영에 적용하기 전에 PR #50의 모든 CI가 성공하고, 서버 배포 후 실제 owner/account/wiki 범위를 확인하며, 변경 전 SQLite 백업과 새 DB 복사본 Dry-run이 필요하다.
- **현재 DB 마이그레이션 0/7, Wiki 수정·이미지 업로드 0건.**
