# B001 조사 범위 갱신 — 2026-11-09

## 현황

- B001 대상: **35개**; SFFWiki 자동 감사 **35/35**, Wiki 구조 검사 **35/35**.
- 공식 제조사 자료의 **선택된 핵심 사양 부분 대조: 35/35** (기존 5개 + 이번 30개). 이는 제품별 5-check 전면 검증이 아니다.
- 이번 30개 제조사 대조 원본: [B001-official-selected-spec-2026-11-09.json](B001-official-selected-spec-2026-11-09.json). 공식 HTML 27개, PDF 시각 확인 2개, 공식 검색 인덱스만 확인 1개(이 제품은 직접 접근 제한).
- 위키 파일 메타데이터: 이미지 존재 **17개** (파일 확인 모두 verified), 이미지 필드 없음 **18개**. 이미지 존재 문서 중 rights_evidence **insufficient 14개 / documented 3개**; 업로드/재사용 허가가 검증됐다는 뜻은 아니며 모든 파일의 upload_permission은 not_determined이다.
- 전체 제품 품질 검증 `COMPLETED`: **0/312**. `progress.json`, `quality-audit-queue.json`, `events/` 변경하지 않음; B001은 READY.
- SFFWiki 및 운영 DB/Record/이미지/게시 데이터 수정: 0건. PR 병합 및 Wiki 수정 승인 아님.

## 주요 구조화 개선 후보와 공식 대조

| 대상 | 확인한 사실 | 후속 조치 |
|---|---|---|
| Fractal Terra (110) | 공식 색상 SKU 3개가 본문 표에는 있지만 정규화 skus=[] | 동일 모델 색상 통합 정책에 따라 구조화 검토 |
| LIAN LI A3-mATX (106) | 공식 제품표는 일반형/Wood/Glass Edition과 색상별 총 6개 모델 번호 제시. Wiki skus=[] | 에디션별 소재·부속품·옵션 범위 구분 |
| LIAN LI A4-H2O (150) | 현재 제조사 X5/A5 모델은 PCIe5 라이저. Wiki 본문에서 세대 차이를 언급하지만 skus=[] | 기존 PCIe4 판매분과 혼합하지 않고 SKU·리비전 판정 |
| CORSAIR SF750/SF850/SF1000 (141/143/142) | 현재 ATX3.1 모델 SKU CP-9020284-NA/CP-9020256-NA/CP-9020257-NA가 공식 제품표에 있음; 각 skus=[] | 동일한 모델명의 구형 제품과 구분한 후 SKU 구조화 |
| Phanteks T30-120 (153) | 단품/3팩 공식 모델 번호 PH-F120T30_BG 및 PH-F120T30_BG_3P. Wiki skus=[] | 패키지별 SKU 구조화 |
| ASRock B850I (125) | 공식 매뉴얼: M2_1은 Ryzen 8000에서 Gen4x4. Wiki 본문은 해당 조건을 설명하지만 인포박스 요약은 미표시 | 조건을 구조화 필드에서 보존 |
| ASUS ROG STRIX Z890-I (127) | M.2_2 사용 시 PCIEX16(G5) x8. Wiki 조건 표기는 정확 | 조건 유지, 오류 확정 아님 |
| SSUPD Meshlicious (159) | 공식 상세표는 14.63L(받침대 제외), Wiki도 동일. 마케팅 문구 14.67L만 보고 오류 처리 금지 | GPU/팬/라이저 패키지별 조건 검토 |
| MSI RTX 5080 INSPIRE 3X OC (65) | 공식 데이터시트 모델 코드 G5080-16I3C 및 핵심 스펙 확인. Wiki skus=[] | 모델 번호 연결 검토 |
| Intel 12세대 K/KF/KS, i7-12700K (189–192) | 공식 Intel ARK의 기본클럭은 P-core Base Frequency. Wiki의 숫자는 일치 | 일반 '기본클럭'에서 P-core 기준 명시 검토 |
| NVIDIA RTX PRO 5000 72GB (137) | 공식 HTML에서 72GB·300W 확인. 버스 폭은 72GB 전용 표에서 별도 세부 확인 필요 | 제품별 메모리 버스 출처/locator 확인 |

## 검증 불가 또는 미완료

- 본 결과는 각 문서의 **일부 핵심 사양**만 대조했다. 필드별 전수 비교·라이선스 적법성 판단·전체 SKU 옵션 조사·모든 Source URL/locator 심사는 미완료다.
- Zotac RTX4080 SUPER는 ZOTAC 공식 홈페이지 직접 요청에서 차단 응답이 발생하여 공식 검색 인덱스의 제품 규격 발췌와 기존 게시 이력을 사용했다. 독립 본문 fetch가 되었다고 표시하지 않는다.
- Wiki 자동 감사의 source_links 상태는 35개 전부 not_checked였다. 이번 제조사 페이지 일부 조회를 해당 자동 검사 PASS로 혼동하지 않는다.
- 이미지 rights_evidence 'documented'도 법적 재사용 허가 또는 Wiki 게시·수정 승인으로 해석하지 않는다.
- 사용자 결정이 필요한 hardware revision 분할/색상 SKU 통합은 후속 검토로 남긴다. 기록만으로 Wiki를 수정하지 않는다.

## 영속 자료와 재개

- [자동 Wiki 감사 원본](B001-wiki-audit-2026-11-09.json), [기존 첫 5개 대조](B001-preliminary-findings-2026-11-09.md), [추가 30개 공식 근거](B001-official-selected-spec-2026-11-09.json).
- [이미지 파일 검사 1](B001-image-check-1.json), [이미지 파일 검사 2](B001-image-check-2.json). 파일 MIME·해상도·권리 메타데이터는 실측 SFFWiki check_wiki_file 응답.
- 다음은 ChatGPT Web에서 35개 제품의 미검증 개별 필드, 출처 claim별 위치, SKU/리비전, 이미지 이용 허가를 대조하고 최신 Wiki 조회 증거와 함께 결과 JSON을 작성하는 단계다.
- 이후 Codex CLI `import-results`로 schema/revision/중복/근거 검증을 통과하고 GitHub 이벤트·큐·progress에 커밋되기 전까지 `COMPLETED`를 올리지 않는다.
