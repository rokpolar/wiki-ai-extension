# NVIDIA RTX A4000 — 공식 소비전력 출처 충돌

- 확인일: 2026-11-07
- 적용 대상: queue 261, 현재 위키 문서 `NVIDIA RTX A4000 D6 16GB`, revision 821.
- 마이그레이션 정규 ID: `gpu:nvidia:rtxa4000` (계획만 승인, 운영 미적용).
- 상태: **UNRESOLVED_OFFICIAL_SOURCE_CONFLICT**. 위키 자동 수정 및 canonical Record의 단일 board_power 값 확정 금지.

## 직접 검증한 NVIDIA 원문

| 자료 | `Total Board Power` / 전력 | 링크 |
|---|---:|---|
| NVIDIA RTX A4000 공식 제품 페이지 | **140 W** | https://www.nvidia.com/en-us/products/workstations/rtx-a4000/ |
| NVIDIA 공식 PDF, `gtcs21/rtx-a4000/` 경로, ©2022 MAY22 | **140 W** | https://www.nvidia.com/content/dam/en-zz/Solutions/gtcs21/rtx-a4000/nvidia-rtx-a4000-datasheet.pdf |
| NVIDIA 공식 PDF, `products/workstations/` 경로, ©2022 MAY22 | **160 W** | https://www.nvidia.com/content/dam/en-zz/Solutions/products/workstations/nvidia-rtx-a4000-datasheet.pdf |

두 PDF 모두 NVIDIA가 제공하고 모두 ©2022 MAY22 표기가 있으나, **같은 제목과 GPU의 보드 전력 수치가 서로 다르다**. 서로 다른 하드웨어 revision/정오표의 적용 범위를 입증할 정보는 확인하지 못했다. 위키의 160 W가 반드시 오기라는 판단은 성립하지 않는다.

검증 방법: NVIDIA PDF 2종 각각 첫 페이지의 SPECIFICATIONS 표를 열고 **화면 이미지로 140 W / 160 W 차이를 직접 재확인**했다. PDF 텍스트 추출뿐 아니라 표를 육안 대조했다.

## 현재 SFFWiki 및 저장 Record의 계보

- 저장 Legacy Record `gpu:nvidia:rtx-a4000-16gb`: `board_power=140 W`, 원본 출처 배열에 공식 제품 페이지 **140 W**와 공식 PDF **160 W** 경로가 함께 연결되어 있음. 과거에 공식 PDF를 140 W라고 읽고 Record를 작성한 출처 결함이 존재한다.
- 현재 공개 위키 revision 821 및 해당 게시 영수증 ID `gpu:nvidia:rtxa4000d616gb`: `board_power=160 W`, 공식 PDF 160 W 경로.
- 과거의 감사 문서에는 '공식 PDF 모두 140 W'라는 잘못된 재검증 결론이 반복 저장되었다. 2026-11-07 검증으로 이 주장을 철회·정정한다.
- 어떤 수치를 모델 전체의 단일 정규값으로 선택할지 **미확정**. 공식 자료가 충돌하므로 사양 검증 완료/위키 오기 수정 완료라고 기록해서는 안 된다.

## 새 후보의 처리 및 마이그레이션 정책

1. `canonical-merged-record-candidates.json`에서 NVIDIA `fields.board_power`의 단일 확정값을 제거한다.
2. 스키마가 지원하는 `source_conflicts`에 `severity=optional`, `field=fields.board_power` 및 **두 값의 원본 근거와 source_ids를 포함한 alternatives**를 기록한다.
3. `normalize_product_record` 결과에서 해당 전력은 인포박스 렌더링 대상에서 제외되고, `optional_spec_conflict` 경고로 명시된다. 기존 Wiki 160 W를 변경하는 작업은 하지 않는다.
4. `identity_migration._preserve_facts`는 저장 Record의 140 W / 위키 투영의 160 W를 **모두 alternatives에서 확인한 경우에만** 이전 데이터 손실로 판단하지 않도록 구현한다. 근거 없이 지우거나 한쪽만 남기는 것은 거부한다.
5. NVIDIA 후보의 `review_status=blocked_official_source_conflict`를 유지한다. 제조사 공식 해명/구체적인 리비전 적용 근거가 나오거나 명시적 충돌 보존 이관 정책이 승인될 때까지 **GPU 이관·위키 자동 수정 금지**.
6. 나머지 6개 제품의 단독 승인과 SQLite 사본 마이그레이션은 GPU 충돌 해결을 필요 조건으로 묶지 않고, 안전한 선택적 부분 실행을 별도 검증한다.

이 보고서는 READ_ONLY 조사 결과이며 Product Record, 공개 Wiki, 운영 DB의 쓰기/게시/이미지 업로드 **0건**이다.
