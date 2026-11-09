# SFFWiki 정규화/Backfill 후속 작업 (Phase 1)

현재 상태(2026-11-09 KST): [삭제 후 전수조사·큐 대조](post-deletion-reconciliation-2026-11-09.md)를 우선한다. 제품312/테스트16, 유효 투영312, 제품 누락0이다. 기존 14개는 PUBLISHED3/WIKI_UPDATED1/DELETED10으로 종료했고, 302개 Product ID 큐의 계보·영수증 문제와 FormD 고아 Record는 별도 검토 대상으로 보존했다. Wiki·운영 DB 쓰기 및 배포는0건이다. 아래의 “최신”, 보류11개, PREPARE_ONLY 표기는 각 조사 당시의 역사적 상태다.

최신 게시 결과(2026-11-08 KST): PR #56 병합 후 사용자 승인에 따라 ZOTAC→G.Skill Z5i→Fractal North를 revision827/828/829로 게시·검증했다. 나머지11개는 보류·불변이며, 전체 유효 투영은311개다. [실제 게시 결과](backfill-publication-2026-11-08.md), [결과 JSON](backfill-publication-2026-11-08.json)을 우선한다. 아래 PREPARE_ONLY 내용은 게시 전 승인 입력의 이력이다.

Phase 2 준비 결과(2026-11-08 KST): PR #55 병합 후 338개 제품 틀 문서를 검사하고 14개 누락 대상을 검토했다. [준비 보고서](backfill-readiness-report.md)와 [인벤토리 비교](../inventory/inventory-comparison.md)를 참조한다. 이번 단계는 PREPARE_ONLY이며 운영 DB·Wiki·서비스를 변경하지 않았다.

최신 운영 상태(2026-11-07): PR #50 → remediation, PR #53 → main 병합 후 `0.18.0 / f2ffdde9…`를 실제 운영에 배포했다. 운영 SQLite에 Canonical Record 7건·마이그레이션 이력 7건·별칭 9건을 적용하고, 기존 Record/영수증 437건·비대상 테이블 52개 보존 및 실제 MCP 컨테이너 조회를 검증했다. [운영 적용 결과](production-migration-2026-11-07.md), [수치 JSON](production-migration-2026-11-07.json)을 우선한다. 아래 미실행/미승인 표기는 이전 단계의 이력이다. 공개 Wiki 편집·게시와 이미지 업로드는 0건이다.

최신 검증(2026-11-07): 실제 운영 SQLite 사본에서 7개 Canonical Record/7개 마이그레이션 이력/별칭 9개 증가를 확인했다. 기존 영수증 437개와 비대상 테이블 52개가 동일하며, NVIDIA 신규 160W·기존 140W와 출처가 보존됐다. [최종 보고서](backup-copy-validation-2026-11-07.md), [검증 결과 JSON](backup-copy-validation-2026-11-07.json), [운영 교체·복구 절차](canonical-migration-runbook.md#운영-교체와-롤백--별도-승인-후-실행)를 참고한다. 아래 감사 기록은 시간순 이력이다.

> **최신 결정(2026-11-07):** RTX A4000의 SFFWiki 전력 기준을 **160 W**로 선택했다. 기존 140 W 공식 자료/Legacy Record는 이력으로 보존한다. Canonical Product ID 병합 후보 **7/7건**이 격리 SQLite 사본 이전 전용으로 승인됐으며, 운영 DB/위키 쓰기 및 PR 병합은 미승인이다. 아래의 과거 "6건 승인·NVIDIA 보류" 기록은 당시 진행 이력이며 [최신 결정](#최신-결정-7건-사본-이전-승인-및-nvidia-160-w)을 우선한다.


- 기준 전수조사: `docs/infobox-audit-2026-11` / `345/345` 문서
- 작업 브랜치: `docs/infobox-remediation-2026-11`
- 실행일: 2026-11-07 (Asia/Seoul)
- 단계: `PRODUCTION_MIGRATED` (운영 코드: main PR #53, `f2ffdde9…`)
- SFFWiki 실제 문서 수정/게시: **0건**
- 운영 Product Record: Canonical 7건 추가, 기존 Legacy Record 변경·삭제 0건
- 이미지 업로드/리다이렉트: **0건**
- 코드·검증·운영 적용은 PR #50/#53과 후속 운영 결과 문서에 기록함. 운영 DB 교체·배포 완료, Wiki 게시는 미실행.

## 이번 실행에서 완료한 사항

1. **중복 모델 검토:** `인텔 코어 Ultra7 270K Plus` (rev 175)와 `Intel Core Ultra 7 270K Plus` (rev 395)는 공식 Intel SKU 245692 / Core Ultra 7 270K Plus를 가리키는 것으로 판단된다. 24코어·24스레드, P-코어 기본 3.7 GHz, 최대 5.5 GHz, L3 36 MB가 같다. 구문서의 '125-250W'는 별도 제품이 아니라 기본 전력 125 W와 최대 터보 전력 250 W를 하나로 표현한 것이다. 영문 문서를 기준 문서로 권장하되, 구문서는 고유 서술·사진 출처 검토 및 적절한 편집 절차 후 리다이렉트 후보로 처리한다. **실제 병합/리다이렉트는 하지 않았다.**
2. **14개 Backfill 대상 파싱 테스트:** `dry_run_infobox_migration` 14회, 해당 리비전별 검사 완료, 쓰기 없음. 주의: 자동으로 파싱한 치수의 W/D/H 축은 `확인 필요`로 기록되며 모델별 조건/버전을 확인하기 전에는 제품 사양으로 확정하지 않는다.
3. **저장된 기존 Record 재발견:** `FormD T1 V2.1` (`case:formd:t1-v2-1`)과 ZOTAC RTX 4080 SUPER Trinity Black (`gpu:zotac:geforce-rtx-4080-super-trinity-black-edition-16gb`)에는 기존 Product Record가 이미 있다. 둘 다 `record_saved`, private Draft는 0건. `normalize_product_record` 재검증에 오류는 없고 필요한 선택 항목은 누락으로 남아 있다. 같은 제품에 대한 새 Record나 중복 Product ID를 생성하지 말 것.
4. **302개 Product ID 보완 대상 대조:** 총 **302/302개**를 조회했다. **295개는 기존 게시 이력에서 고유 Product ID를 확인**했다. 그중 **294개는 게시·위키·조사 기준 리비전까지 일치**하고, 1개는 게시 이력 revision 불일치로 별도 검토가 필요하다. 나머지 7개는 Product Record/게시 이력 간 서로 다른 ID가 확인되어 수동 검토 상태다. 미조회 0건이다. 신규 ID 생성, Product Record 저장, 위키 Backfill은 수행하지 않았다.

## 중대한 조건/불일치

- **LIAN LI DAN B4-mATX:** 위키 인포박스 CPU 쿨러 높이 168 mm vs. 제조사 상세 제품 사양 165 mm(측면 팬 브래킷 장착 시 159 mm). 출시 발표 문구에서는 162 mm로 서술된다. 세 수치를 임의로 병합하거나 보편 사양으로 사용하지 말 것. [공식 제품](https://lian-li.com/product/b4-matx/) / [공식 출시 발표](https://lian-li.com/lian-li-unveils-b4-matx/)
- **DAN C4-SFX:** 위키 기존 치수 246 × 166 × 340 mm / 13.88 L는 제조사 C4-SFX V2에 해당한다. 제조사 기록의 V1은 253 × 166 × 350 mm / 14.70 L다. [DAN 공식 사양](https://www.dan-cases.com/c4sfx_spec.html)
- **Fractal Ridge:** 초기 라이저가 포함된 SKU `FD-C-RID1N-01/-02`와 수정형 `-11/-12`의 PCIe 4.0 라이저 차이를 출처와 함께 구분한다. [공식 지원 문서](https://support.fractal-design.com/support/solutions/articles/4000188965-ridge)
- **FormD T1 V2.1:** 기존 저장 Record의 근거와 현재 V2.5 공식 페이지를 구분한다. 새로운 V2.5 사양을 V2.1 Sandwich에 복사하지 않는다. [버전별 공식 매뉴얼 목록](https://formdworks.com/pages/t1-user-manuals)
- **Fractal North:** Mesh/TG 패널 및 GPU/팬/라디에이터에 따른 호환 조건을 구분한다. [제조사 소개](https://www.fractal-design.com/ko/news/introducing-north/)
- **G.SKILL Z5i:** 공식 모델 번호 `Z5i`, Part No. `GC-MKGW1-Z5I`와 GPU 330 mm / HDD 장착 시 230 mm 조건 확인. [공식 사양](https://www.gskill.com/specification/365/368/1624267006/Z5i-Mini-ITX-Case-Specification)
- **NVIDIA RTX PRO 5000 Blackwell:** 48 GB 모델의 이름·사양은 공식 자료로 대조 가능하나, 별도 72 GB 문서에 48 GB 값을 섞지 않는다. [공식 제품 페이지](https://www.nvidia.com/ko-kr/products/workstations/professional-desktop-gpus/rtx-pro-5000/)
- **ZOTAC RTX 4080 SUPER:** 기존 Record의 SKU `ZT-D40820D-10P`, 16 GB GDDR6X / 2.5슬롯 / 320 W 등은 [제조사 모델 페이지](https://www.zotac.com/kr/product/graphics_card/zotac-gaming-geforce-rtx-4080-super-trinity-black-edition-16gb-gddr6x)와 일치한다. SFFWiki 서버의 `fetch_source_url`은 HTTP 468 `remote_block`이었지만, 별도 웹 조회에서는 근거가 확보되었다. 기존 Record를 재사용한다.

## 302건 문제의 해석

- `PRODUCT_ID_MISSING`은 **위키 인포박스의 정규화 JSON 투영 내부에 ID가 없다는 사실**을 가리킨다. 서버의 다른 저장소에 Product ID가 전혀 없다는 뜻은 아니다.
- `backend/app/products/wiki_record.py`의 읽기 경로는 유효한 투영의 `identity`와 호출자 identity를 조합하므로, 투영에 없는 `product_id`를 별도 게시 이력에서 자동 복구하지 않는다. `backend/app/plugin/workflow.py`의 `get_product_draft_status`는 `document_publications`을 조회한다.
- 302개 검사에서 서로 다른 기존 Product ID를 총 295개 확인했다. 이 중 294개는 현재 위키·게시 이력·조사 기준 리비전이 일치한다. 205번 Intel Core i5-12400F는 위키 revision 393 / 마지막 게시 이력 revision 386으로 다르므로 수동 revision 정합성 검토가 필요하다. 140번 ASUS Z890-I 및 175번 Fractal Terra는 두 ID 계보의 충돌로 수동 대조 상태다. GIGABYTE 메인보드 6건의 버전 범위 경고도 유지된다. 이번 배치에서 LIAN LI A3-mATX/A4-H2O, MSI MPG B850I EDGE TI, NVIDIA RTX A4000, Phanteks T30-120의 ID 이중 계보 5건과 SSUPD MESHROOM D 버전 범위 경고를 추가로 확인했다. Intel i3-12100/12100F, i5-12400/12400F/12500/12600K/12600KF, i7-12700K/12700KF 및 i9-12900K/12900KF/12900KS에는 게시 이력과 별도의 기존 비공개 Draft가 있다. Intel i9 5개 문서가 같은 공식 지원 URL을 사용하는 문제는 모델별 근거 적합성 추가 검토 대상이다.
- 미조회 0건과 수동 검토 8건(ID 이중 계보 7건, 게시 이력 revision 불일치 1건)은 추가 대조 없이 신규 ID 발급, Record 생성, 투영 자동 갱신을 금지한다.

## 대조 완료 후 후속 체크포인트

- 14개 대상의 작업 큐: [queue.json](queue.json). 단순 파싱과 전체 사실 검증을 구분한다.
- 302개 ID 대조 큐: [product-id-queue.json](product-id-queue.json). 전체 302건 조회(그룹 1~16 전체), 기존 ID 확인 295건(그중 리비전 일치 294건, 불일치 1건), ID 이중 계보 7건, 미조회 0건.
- 302건의 Product ID 대조는 완료했다. 다음 단계는 `product-id-queue.json`의 ID 이중 계보 7건(140·175·245·246·257·261·269), 게시 revision 불일치 1건(205)을 개별 정합성 검토하는 것이다. 이후 모델/리비전/출처 검증과 14개 프로젝션 누락 대상 Backfill 계획을 확정한다. 검토 전 자동 적용 금지.
- 새 제품 Record를 생성하기 전 해당 제목의 `get_product_draft_status` 및 `find_matching_product_page` 확인. 검증된 ID를 사용할 때도 최신 문서 revision을 다시 읽고 출처 충돌을 확인한다.
- 이 단계에서는 모든 위키 쓰기를 보류한다. 게시 가능한 개별 수정안을 만들 경우 준비→검증→제출 절차와 사용자/호스트 승인 규칙을 따른다.

## 한계

외부 링크 확인 및 특정 모델 사양 대조는 일부 제품부터 수행한 상태이다. 14개 전 제품의 모든 선택 사양과 이미지 저작권은 검증되지 않았다. `normalize_product_record` 통과는 구조적 검증이며 공개 위키에 반영된 결과가 아니다.

## Product ID 그룹 2 결과 — queue 21~40

- 검사 문서: `AMD Ryzen 5 1600`부터 `AMD Ryzen 5 5500GT`까지 20개 CPU 페이지.
- 20/20: `get_product_draft_status(wiki_title=...)`가 기존 `published` 이력과 고유 Product ID를 반환했다.
- 20/20: `audit_wiki_pages`에서 확인한 현재 위키 리비전 = 마지막 게시 이력 리비전 = 전수조사 매니페스트 리비전.
- 다른 ID를 가진 게시 이력 또는 서로 중복된 Product ID: 0건. 조사 중 위키 쓰기: 0건.
- 21~30번 조회 audit run: `audit-20261106T173406Z-2a6a79af`; 31~40번: `audit-20261106T173430Z-7ed42bc2`; 양쪽 모두 `writes=none`.
- 302개 ID 대조 큐의 40개를 조회하고 기존 ID를 40개 복구했다. 잔여 262개. 다음은 `queue index 41–60`, 시작 문서 `AMD Ryzen 5 5500X3D`.
- **한계:** 게시 이력에서 ID가 존재한다는 사실은 위키 인포박스 투영이 수정되었다는 뜻이 아니다. 제품 정체성/공식 출처 재검증 및 리비전 가드 후 별도 갱신 절차가 필요하다.

## Product ID 그룹 3 결과 — queue 41~60

- 검사 범위: `AMD Ryzen 5 5500X3D`부터 `AMD Ryzen 5 8500G`까지 CPU 문서 20개.
- 20/20: 기존 게시 이력에서 고유 Product ID 복구 (`published_id_recovered`). 새로운 ID 생성·Product Record 수정은 0건.
- 20/20: 최신 위키 revision, 기존 게시 이력의 최종 revision, 전체 전수조사 manifest revision 일치. 리비전 충돌 0건.
- 60건의 누적 복구 ID는 모두 서로 다르다. 실제 위키 편집/게시·Backfill은 수행하지 않았다.
- 전반 10건의 읽기 전용 실행: `audit-20261106T173637Z-a5694a05`, 후반 10건: `audit-20261106T173704Z-28cd521d`; 모두 `writes=none`.
- 전체 큐 진행: **60/302**, 남은 **242건**. 다음은 그룹 4의 `queue index 61–80`이며 시작 문서는 `AMD Ryzen 5 8505G`이다.
- 복구된 게시 이력의 Product ID를 정규화 JSON에 실제 반영하는 작업은 미실행. 개별 사양·공식 출처의 재검증 및 최신 리비전 가드 후 진행해야 한다.

## Product ID 그룹 4 결과 — queue 61~80

- 검사 범위: `AMD Ryzen 5 8505G`부터 `AMD Ryzen 7 5700GE`까지 CPU 문서 20개.
- 20/20: `get_product_draft_status(wiki_title=...)`의 게시 이력에서 기존 Product ID 확인. 새로운 ID 생성 또는 Product Record 저장 없음.
- 20/20: `audit_wiki_pages`의 현재 위키 revision = 게시 이력의 최종 revision = 전수조사 manifest revision. 변경/충돌 0건.
- 이번 배치 20개 및 누적 80개 중 Product ID 중복 0건. 위키 수정·게시·Backfill 및 이미지 업로드 0건.
- 읽기 전용 서버 audit run: `audit-20261106T174255Z-c0fa3ba2` (61~70번), `audit-20261106T174316Z-9fc8fc0b` (71~80번). 모두 `writes=none`.
- 누적 진행 **80/302 (26.49%)**, 잔여 **222건**. 다음은 그룹 5의 `queue index 81–100`, 시작 문서 `AMD Ryzen 7 5700X`.
- 주의: 게시 기록에서 ID를 찾은 것과 정규화 JSON에 ID를 실제 Backfill한 것은 다르다. 정체성·출처·최신 리비전 재확인 전에는 위키 투영을 갱신하지 않는다.

## Product ID 그룹 5 결과 — queue 81~100

- 검사 범위: `AMD Ryzen 7 5700X`부터 `AMD Ryzen 9 3900X`까지 CPU 문서 20개.
- 20/20: `get_product_draft_status(wiki_title=...)`에서 기존 게시 이력의 유일한 Product ID 확인. 신규 ID 및 Product Record 저장 없음.
- 20/20: 현재 위키 revision (`audit_wiki_pages`) = 최신 게시 이력 revision = 전수조사 manifest revision. 리비전 변경·충돌 없음.
- 누적 100개 복구 ID의 중복 0건. 위키 수정·게시·Backfill 및 이미지 업로드 0건.
- 읽기 전용 audit run: `audit-20261106T174757Z-80d8292d` (81~90번), `audit-20261106T174822Z-a7596519` (91~100번), 모두 `writes=none`.
- 큐 진행: **100/302 (33.11%)**, 잔여 **202건**. 다음은 그룹 6 `queue index 101–120`의 `AMD Ryzen 9 3900XT`부터 시작한다.
- 참고: ID가 게시 이력에 존재한다는 결과는 제조사 사양의 독립 검증이나 JSON 투영 수정 완료를 의미하지 않는다. 실제 쓰기에는 사양·제품 정체성·최신 리비전을 재확인해야 한다.

## Product ID 그룹 6 결과 — queue 101~120

- 범위: `AMD Ryzen 9 3900XT`부터 `AMD Ryzen AI 5 440GE`까지 CPU 문서 20개.
- 20/20: `get_product_draft_status(wiki_title=...)`의 기존 `published` 이력에서 각 문서의 Product ID를 유일하게 확인. 이 배치 신규 ID 발급과 Product Record 저장은 0건.
- 20/20: 현재 위키 revision (`audit_wiki_pages`) = 최신 게시 이력 revision = 전수조사 manifest revision. 변경 또는 리비전 충돌 0건.
- 이번 20건을 포함해 누적 복구 ID 120개는 모두 서로 다르다. 위키 수정·게시, 이미지 업로드, 실제 Backfill은 수행하지 않았다.
- 읽기 전용 서버 audit run: `audit-20261107T011936Z-4f6a57dc` (101~110번), `audit-20261107T011953Z-fa63b471` (111~120번), 모두 `writes=none`.
- 누적 진행: **120/302 (39.74%)**, 잔여 **182건**. 다음은 그룹 7 `queue index 121–140`, 시작 문서 `AMD Ryzen AI 7 450G`.
- 주의: 게시 이력에 ID가 존재하는 것만 확인했으며, 독립적인 제조사 사양 검증 또는 정규화 JSON에 ID 쓰기는 미실행이다. 실제 갱신 전에 최신 revision guard와 제품 정체성·출처 검증이 필요하다.

## Product ID 그룹 7 결과 — queue 121~140

- 검사 범위: `AMD Ryzen AI 7 450G`부터 `ASUS ROG STRIX Z890-I GAMING WIFI`까지 20개 CPU/메인보드/PSU 문서.
- 정상 19/20: `get_product_draft_status`로 기존 게시 이력의 유일한 Product ID 확인. 현재 위키 revision과 최신 게시 이력 revision 및 기존 전수조사 manifest revision이 모두 일치했다.
- 예외 1건: `ASUS ROG STRIX Z890-I GAMING WIFI` (wiki revision 594)는 `get_product_draft_status(wiki_title=...)`가 `ambiguous`와 다음 ID 두 개를 반환했다.
  - `motherboard:asus:rog-strix-z890-i-gaming-wifi`: 저장된 Product Record가 있고, `record_hash=fc811fa2e882984f0c7d4cd3ec315e029f6301c1e455aa187fb1fd0521ee1cd4`, `record_saved`, 게시 이력은 없음.
  - `motherboard:asus:rogstrixz890igamingwifi`: 게시 이력 `submission_id=sub_2921c6f72d0240d3`, 위키 revision 594, `published`, 저장된 Product Record는 없음.
  - 두 ID 모두 동일 위키 제목을 가리킨다. 공식 제품의 모델 정체성·저장 Record·게시 이력 관계를 검토하여 canonical ID를 결정하기 전에는 둘을 통합하거나 신규 ID를 발급하지 않는다. 상세 구조화 증거는 [product-id-queue.json](product-id-queue.json)의 `queue_index=140` 참고.
- 읽기 전용 audit run: `audit-20261107T015452Z-192f1cb8` (121~130번), `audit-20261107T015509Z-bc8b47d6` (131~140번), 둘 다 `writes=none`.
- 누적 진행: **140/302 (46.36%)** 조회, 기존 게시 ID 정상 복구 **139**, 수동 ID 충돌 검토 **1**, 미조회 **162**. 다음은 그룹 8의 `queue index 141–160`, 시작 `ASUS TUF Gaming B850-PLUS WIFI`.
- 실제 위키 문서 수정·게시·리다이렉트·Product Record 저장 및 이미지 업로드 0건.

## Product ID 그룹 8 결과 — queue 141~160

- 검사 범위: `ASUS TUF Gaming B850-PLUS WIFI`부터 `EVGA SuperNOVA 450 GM`까지 총 20건 (메인보드 2개, PSU 18개).
- 20/20: `get_product_draft_status(wiki_title=...)`의 기존 게시 이력에서 유일한 Product ID 확인. 신규 ID 발급 및 Product Record 저장 0건.
- 20/20: `audit_wiki_pages` 최신 위키 revision = 기존 게시 이력 revision = 이전 전체 전수조사 manifest revision. 20건 간 및 앞선 정상 복구 139건과 Product ID 중복 0건.
- 읽기 전용 서버 audit run: `audit-20261107T015750Z-d7d44b76` (141~150번), `audit-20261107T015755Z-29f1addd` (151~160번). 모두 `writes=none`; 각 문서 `identity.ok`.
- 구조적 품질 이슈(이미지·출처 근거 위치·본문 인용·정보상자 값 표기 등)는 여전히 남아 있으며, 게시 이력에서 ID를 확인했다는 것과 정상화 JSON 투영에 기록했다는 것은 구분해야 한다.
- 누적 진행: **160/302 (52.98%)**, 기존 게시 ID 정상 복구 **159**, 수동 ID 충돌 검토 **1** (queue 140 ASUS Z890-I), 미조회 **142**. 다음은 그룹 9의 `queue index 161–180`, 시작 `EVGA SuperNOVA 550 GM`.
- 실제 위키 편집/게시/Backfill·Product Record 변경·이미지 업로드 0건.

## Product ID 그룹 9 결과 — queue 161~180

- 검사 범위: `EVGA SuperNOVA 550 GM`부터 `GIGABYTE X870I AORUS PRO ICE`까지 20개 문서. PSU 14건, 케이스 1건, 메인보드 5건.
- **19/20**: `get_product_draft_status(wiki_title=...)` 및 게시 이력에서 각각 고유한 기존 Product ID 확인. 현재 위키 revision = 최신 게시 이력 revision = 이전 전수조사 manifest revision. 이전 정상 확인 ID 159건과 이번 ID 19건 사이에 중복 없음.
- **20/20**: `audit_wiki_pages` 최신 위키 revision = 기존 manifest revision. 기존 문서의 수정/게시 없음.
- **예외 queue 175: Fractal Terra** (wiki revision 817)는 제목 기준 조회가 `ambiguous`; 단일 정규 ID를 선택하지 않았다.
  - `fractal-design-terra`: 기존의 출처가 포함된 케이스 Product Record (Graphite/Silver/Jade SKU 출처) 저장, `record_hash=e3cc1b5a7508e1b0e72043f02fba965119a3523122b860071969fd60691c38dc`, 해당 ID 게시 이력 없음.
  - `case:fractaldesign:terra`: 해당 위키 제목에 대한 게시 이력 `submission_id=sub_7abb2eb97fea4a49`, revision 817. 이 ID 기준으로 저장된 Record 존재 여부는 별도로 확정하지 않았다.
  - 현재 문서는 제목 `Fractal Terra`와 인포박스 이름·정규화 사양 `Fractal Design Terra`의 불일치가 있어 `NAME_MISMATCH`, `PROJECTION_IDENTITY_MISMATCH` 경고가 나타난다. 색상 SKU, 기존 저장 Record, 게시 이력, 현재 투영의 정합성을 검토할 때까지 두 ID를 자동 병합하거나 신규 발급하지 않는다.
- **GIGABYTE 메인보드 5건 (176~180)**: 기존 게시 Product ID와 리비전은 확인했지만 `VERSION_SCOPE_UNCLEAR` 경고가 5건. 본문에는 `Rev. 1`/리비전 언급이 있는데 정규화 `revisions` 배열은 비어 있다. 제조사 버전과 공통/버전별 사양 범위를 확인하기 전에는 표준화 데이터를 덮어쓰지 않는다.
- 서버 읽기 전용 audit run: `audit-20261107T015922Z-501ecaaa` (161~170번), `audit-20261107T015928Z-44c531a0` (171~180번), 예외 재확인 `audit-20261107T015935Z-b428b4aa` (Fractal Terra 및 GIGABYTE 5개). 모두 `writes=none`.
- 누적 진행: **180/302 (59.60%)** 조회, 정상 게시 ID 확인 **178**, ID 이중 계보 수동 검토 **2** (queue 140, 175), 미조회 **122**. 다음 체크포인트는 그룹 10, `queue index 181–200`, 시작 `GIGABYTE Z790I AORUS ULTRA`.
- 미확인 제조사 공식 모델·출처 정보는 독립 사실 검증 대상이며 이 조사에서 Product Record/정규화 JSON 수정, 위키 편집, 사진 업로드는 하지 않았다.

## Product ID 그룹 10 결과 — queue 181~200

- 검사 범위: `GIGABYTE Z790I AORUS ULTRA`부터 `Intel Core i3-13100`까지 메인보드 2건·Intel CPU 18건, 총 20문서.
- **20/20**: `get_product_draft_status(wiki_title=...)`에서 기존 게시 이력의 각 고유 Product ID를 확인. 앞선 정상 확인 178건과 이번 ID 20건 사이 중복 없음. 기존 게시 이력 최종 revision = `audit_wiki_pages` 현재 revision = 전체 전수조사 manifest revision. 신규 ID 생성·위키 편집 없음.
- **GIGABYTE Z790I AORUS ULTRA (queue 181, rev 607):** `VERSION_SCOPE_UNCLEAR` 경고. 본문의 `Rev. 1` 표현에 대응하는 정규화 `revisions`가 없으므로 모델/하드웨어 리비전 범위 확인 후 수정할 것. `GIGABYTE Z890I AORUS ULTRA` (queue 182, rev 606)은 이번 검사에서 정체성 경고가 발견되지 않았다.
- **Intel Core Ultra 7 270K Plus (queue 195, rev 395):** 기존 게시 Product ID는 `cpu:intel:coreultra7270kplus`로 확인. 별도 한국어 문서 `인텔 코어 Ultra7 270K Plus` (rev 175)와의 동일 모델 관계는 이미 이전 출처 검토에서 지적했다. 두 문서 병합·리다이렉트·새 ID 발급을 이번 조회 결과만으로 자동 실행하지 않는다.
- **Intel Core i3-12100 (queue 198) 및 i3-12100F (queue 199):** 각 문서에는 기존 게시 이력과 일치하는 ID·리비전(387, 388)이 있지만 현재 `get_product_draft_status` 상태는 `draft_saved`다. 각각 기존 비공개 Draft `drf_65fcab11532b40ed`, `drf_eee88dcf542d4d17` (`preview_verified`)가 발견됐다. 게시 이력 복구는 성공으로 집계하되 해당 Draft가 게시 완료되었다고 간주하거나 중복 Draft를 만들지 않는다.
- 서버 읽기 전용 audit run: `audit-20261107T020149Z-77620872` (181~190번) 및 `audit-20261107T020155Z-a416a4e9` (191~200번). 모두 `writes=none`; 모든 문서 리비전 일치. 메인보드 1개 이외 이번 구간의 identity 검사 경고는 없음.
- 누적 진행: **200/302 (66.23%)**, 기존 게시 ID 정상 확인 **198건**, 수동 ID 이중 계보 검토 **2건** (queue 140 ASUS Z890-I, queue 175 Fractal Terra), 미조회 **102건**. 다음은 그룹 11 `queue index 201–220`, 시작 `Intel Core i3-13100F`.
- 기존 정규화 사양 투영의 Product ID backfill, 저장된 Draft 변경, Product Record 생성/수정, 위키 게시/수정, 이미지 업로드는 모두 미실행. 제조사 공식 사양/버전 범위의 독립 확인은 별도 단계다.

## Product ID 그룹 11 결과 — queue 201~220

- 검사 범위: `Intel Core i3-13100F`부터 `Intel Core i5-14600KF`까지 Intel CPU 문서 20건.
- **20/20** 기존 게시 이력에서 서로 다른 Product ID 확인. 이전 조회 정상 ID 198개와 중복 0건. 현재 위키 revision은 **20/20** 모두 전수조사 manifest revision과 일치했으며 서버 audit의 identity 검사도 20건 `ok`였다.
- **19/20** 현재 위키 revision = 기존 게시 이력 최신 revision = 이전 manifest revision. **1/20**은 별도 예외.
- **예외: Intel Core i5-12400F (queue 205).** `get_product_draft_status`의 게시 영수증은 `cpu:intel:corei512400f`, `submission_id=sub_75d9285ae2d444d5`, 게시 revision **386**을 가리킨다. 현재 `get_wiki_page` 및 `get_wiki_product`는 revision **393** (manifest와 일치)을 반환한다. 기존 `draft_saved` 상태와 `preview_verified` Draft `drf_2240a6949d8b4c68`도 확인했다. 현재 위키가 게시 영수증 이후 변경된 사실은 분명하지만, **누가 무엇을 왜 변경했는지는 이번 검사에서 확인되지 않았다**. ID는 관찰됐지만 `needs_revision_reconciliation` 상태로 보류하며 게시 영수증만으로 rev 393의 정합성을 보증하지 않는다.
- 이번 그룹에서 기존 `draft_saved` 및 `preview_verified` 비공개 Draft가 함께 확인된 문서 5건: `Intel Core i5-12400` (204, `drf_cae5477e907a4a8c`), `i5-12400F` (205, `drf_2240a6949d8b4c68`), `i5-12500` (206, `drf_c6570d867aa24721`), `i5-12600K` (207, `drf_edc1cc8a4c36466e`), `i5-12600KF` (208, `drf_1222b201ceb8448d`). 모두 게시 이력도 별도로 존재한다. Draft의 존재는 해당 Draft의 공개 게시를 뜻하지 않는다.
- 읽기 전용 SFFWiki 검사: `audit-20261107T020814Z-1cbece23` (201~210번), `audit-20261107T020823Z-3ec1fc14` (211~220번). 모두 `writes=none`. 구조적 품질 경고는 지속되며 제조사 공식 사양·출처 권리 검증이나 투영 backfill은 수행되지 않았다.
- 누적 **220/302 (72.85%)** 조회, 기존 게시 Product ID 발견 **218개**(리비전 일치 **217개**, 리비전 검토 **1개**), ID 두 계보 충돌 검토 **2개** (queue 140 ASUS Z890-I, queue 175 Fractal Terra), 미조회 **82개**.
- 다음은 그룹 12 `queue index 221–240`, 시작 `Intel Core i7-12700K`. 정규화 JSON 변경·새 Product Record 생성·Draft 수정/게시·위키 편집·이미지 업로드는 **0건**.

## Product ID 그룹 12 결과 — queue 221~240

- 검사 범위: `Intel Core i7-12700K`부터 `Intel Core i9-14900F`까지 Intel Core i7/i9 CPU 문서 **20건**.
- **20/20** 기존 `get_product_draft_status(wiki_title=...)`의 게시 이력에서 각 문서의 고유 Product ID 확인; 누적 218건의 기존 ID와도 중복 없음. **20/20** 최신 위키 revision = 게시 이력의 최종 revision = 기존 전체 전수조사 manifest revision. `audit_wiki_pages`의 identity 검사도 전부 `ok`.
- 이번 배치의 기존 **비공개 `preview_verified` Draft 5건**: `Intel Core i7-12700K` (queue 221, `drf_b33f175a17fe4e2f`), `i7-12700KF` (222, `drf_8091869d6ccd47f6`), `i9-12900K` (231, `drf_bbc02b5388214a7b`), `i9-12900KF` (232, `drf_175dbf7c8b81456f`), `i9-12900KS` (233, `drf_b9c993b844d147d3`). 모두 동일 제목의 게시 이력이 존재하나 비공개 Draft 자체를 게시 완료로 해석하지 않는다.
- `SOURCE_SHARED_ACROSS_MODELS` 경고 **5건**: `Intel Core i9-13900` (234), `i9-13900F` (235), `i9-13900KS` (238), `i9-14900` (239), `i9-14900F` (240). `get_wiki_product`에서 모든 문서의 정규화 투영이 valid이며 모델별 `applies_to.model`을 가지지만, `https://www.intel.com/content/www/us/en/support/articles/000102331/processors.html`을 공통 사용하고 출처 locator가 `본문 근거`로 포괄적임을 확인. 정확한 모델별 원문 사양과 출처 범위 적용 여부는 독립 검증이 필요하다. 공통 URL 사용만으로 사양이 틀렸다고 단정하지 않는다.
- 서버 읽기 전용 audit: `audit-20261107T022028Z-cda61268` (221~230번), `audit-20261107T022037Z-36b9d9df` (231~240번), 모두 `writes=none`.
- 누적 진행: **240/302 (79.47%)** 조회, 고유 게시 ID 확인 **238건**(위키·게시 리비전 일치 **237건**, revision 수동 검토 **1건**), ID 두 계보 충돌 검토 **2건** (queue 140 ASUS Z890-I, queue 175 Fractal Terra), 미조회 **62건**. 다음은 그룹 13 `queue index 241–260`, 시작 `Intel Core i9-14900K`.
- 이번 단계는 `SOURCE_AND_IDENTITY_PREFLIGHT`이며 실제 위키 편집·공개 게시·Product Record 저장·기존 Draft 수정·이미지 업로드·투영 Backfill은 **0건**. 제품 사양과 출처 사실의 독립 검증이 완료된 것은 아님.

## Product ID 그룹 13 결과 — queue 241~260

- 검사 범위: `Intel Core i9-14900K`부터 `MSI MPG Z890I EDGE TI WIFI`까지 20건 (Intel CPU 3, 모니터 1, 케이스 2, PSU 6, GPU 1, 메인보드 7).
- **17/20**: 기존 `get_product_draft_status(wiki_title=...)` 게시 이력에서 고유 Product ID 확인. 이번 배치의 확인 ID는 기존 238개 ID 및 서로 중복되지 않음. 위키 최신 revision = 게시 이력 revision = 이전 전수조사 manifest revision.
- **3건 보류:** `LIAN LI A3-mATX` (245, rev 812), `LIAN LI A4-H2O` (246, rev 814), `MSI MPG B850I 엣지 TI WIFI` (257, rev 595). 각 제목 조회 결과는 `ambiguous`. 개별 Product ID를 직접 조회하여 기존 *saved Record*와 기존 *published receipt*가 서로 다른 ID를 사용함을 확인했다.
  - **245:** `case:lian-li:a3-matx` (Record hash `a682ad4c53d065341a3188becb0513347fc92a56f431a2ad7d0bef31bc23bf20`), `case:lianli:a3matx` (게시 `sub_1b4d4cf6e35a4d14`, rev 812).
  - **246:** `case:lian-li:a4-h2o` (Record hash `f246582632288003b5484915d9af736b7bc3dbdfc3544456809fce8cd619d68a`), `case:lianli:a4h2o` (게시 `sub_6450d9b94eb74d79`, rev 814).
  - **257:** `motherboard:msi:mpg-b850i-edge-ti-wifi` (Record hash `1f9e2edf740d246c109ed181d0db2f71417d09d8d930710622fc063bafb6488d`), `motherboard:msi:mpgb850i엣지tiwifi` (게시 `sub_2c2e576fb0eb4020`, rev 595).
- 해당 Record는 각각 제조사 출처 링크를 포함하지만, 곧바로 ID 간 병합이나 Record 자동 이전을 허용하지 않는다. 두 ID를 포함한 상세 증거와 재검토 요구사항은 `product-id-queue.json`의 각 `conflict.candidates`에 보존했다.
- 서버 `audit_wiki_pages`는 **20/20** 현재 위키 revision = 기존 조사 manifest revision이고 `identity` 검사 `ok`. 서버 인포박스 identity 정상과 별도 저장소의 ID 이중 계보는 독립 문제다.
- 읽기 전용 audit run: `audit-20261107T023009Z-d946f901` (241~250), `audit-20261107T023022Z-bd266c4a` (251~260). 둘 다 `writes=none`. 이미지 누락, 출처 위치 포괄 표기, 본문 인용 부족 및 일부 이미지 권리 검토 필요 등의 기존 품질 이슈도 존재.
- 이번 20건에 대해 새로운 Record 생성, wiki/backfill 쓰기, 병합/게시, 이미지 업로드 **0건**.

## Product ID 그룹 14 부분 결과 — queue 261~270 (10/20)

- 검사 범위: `NVIDIA RTX A4000 D6 16GB`부터 `SSUPD MESHROOM D`까지 10건 (GPU 3, PSU 5, 팬 1, 케이스 1).
- **8/10** 게시 이력에서 고유 Product ID 확인. 기존 확인 ID와 중복 없으며 현재 위키 revision = 게시 이력 revision = 조사 manifest revision.
- **2건 보류:** `NVIDIA RTX A4000 D6 16GB` (261, rev 821), `Phanteks T30-120` (269, rev 816). 제목 조회 시 각각 `ambiguous` 반환. ID별 직접 조회로 한 ID에 saved Record, 다른 ID에 해당 문서 게시 이력이 존재함을 확인했다.
  - **261:** `gpu:nvidia:rtx-a4000-16gb` (Record hash `307aa57e63a5091b5518ecff20f4da43a6abadc756c36c4f6ee649e2bd977d97`), `gpu:nvidia:rtxa4000d616gb` (게시 `sub_7c851b63476c42d3`, rev 821).
  - **269:** `fan:phanteks:t30-120` (Record hash `dd3686d8e5d5bdcd0cb3d596e68ca2baf89c8dec92a17292767c233c36805949`), `fan:phanteks:t30120` (게시 `sub_1933df8227754cdf`, rev 816).
- **SSUPD MESHROOM D** (270, rev 815): 게시 Product ID `case:ssupd:meshroomd` 및 리비전은 일치하지만, `VERSION_SCOPE_UNCLEAR` 경고가 있다. 본문의 '리비전'·'초기형' 서술에 대응하는 정규화 `revisions` 배열이 비어 있으므로 제품 하드웨어 리비전 구분을 검토해야 한다.
- 서버 읽기 전용 audit run `audit-20261107T023035Z-86a06685`, `writes=none`. **10/10** 현재 위키 revision = 조사 manifest revision. 이미지·출처·권장 사양 등의 품질 경고는 남아 있다.
- 그룹 14는 **부분 완료 10/20**, 남은 271~280번은 미조회. 신규 ID 생성, Product Record 저장, Draft 생성, 위키 쓰기는 없었다.

## 270건 시점의 중간 체크포인트 (작업 이력)

- 누적 **270/302 (89.40%)**, 기존 게시 ID 고유 확인 **263건** (게시 이력 revision까지 일치 **262건**, revision 불일치 보류 **1건**), ID 이중 계보 수동 검토 **7건** (기존 140·175 + 신규 245·246·257·261·269), 미조회 **32건**.
- 앞선 `Intel Core i5-12400F` queue 205의 위키 393 / 게시 386 불일치는 계속 보류한다.
- 다음 시작 문서: `SSUPD Meshlicious` (queue 271). 그룹 14 남은 10건 이후 그룹 15 (281~300) 및 그룹 16 (301~302) 진행 가능.
- 이 기록은 `SOURCE_AND_IDENTITY_PREFLIGHT` 점검이며, 실제 정규화 JSON 투영 Backfill이나 제조사 사양 검증 완료를 의미하지 않는다. 위키·Record·Draft 변경 **0건**.

## Product ID 그룹 14 잔여 결과 — queue 271~280 (그룹 14 최종 20/20)

- 검사 범위: `SSUPD Meshlicious`부터 `SilverStone Extreme 650Rz Gold`까지 10건(케이스 1, PSU 9). 전부 `get_product_draft_status(wiki_title=...)`에 정상 게시 영수증과 고유 Product ID가 존재하며, 게시 revision = 현재 위키 revision = 기존 manifest revision.
- 서버 audit `audit-20261107T024803Z-1f2b0901`, `writes=none`. 새 ID 충돌 또는 revision mismatch 0건.
- `SilverStone Extreme 1000Rz Platinum` (queue 277, rev 802)에 `INTERNAL_NOTE_EXPOSED` 경고가 있다. 공개 본문에 작성 메모/지시문의 잔존 가능성이 있어 편집 검토가 필요하다. 감사 근거 문장 전문은 기록에 재복제하지 않는다.
- `SilverStone Extreme 500 Bronze` (queue 278)은 동일 제조사의 비교표 출처를 다른 모델과 공유하는 `SOURCE_SHARED_ACROSS_MODELS` 대상이다. 모델 고유 제품 페이지와 출처 적용 범위를 개별 대조해야 한다.
- 앞선 261~270의 조사 결과와 합산하여 그룹 14는 **20/20 완료**, 그룹 전체에서 기존 게시 ID 정상 확인 18건, 저장 Record/게시 ID 충돌 2건(261, 269).

## Product ID 그룹 15 결과 — queue 281~300 (20/20)

- 검사 범위: `SilverStone Extreme 850R Platinum`부터 `Thermaltake Toughpower SFX Platinum 1000W`까지 20건(PSU 19, CPU 쿨러 1). **20/20** 기존 게시 이력에서 서로 다른 Product ID를 확인했고, 현재 위키 revision = 최종 게시 revision = 전체 조사 manifest revision. 새 ID 충돌/리비전 불일치 0건.
- `INTERNAL_NOTE_EXPOSED`: `SilverStone Extreme 850R Platinum` (queue 281, rev 769)에 작성 과정 메모/지시문 공개 가능성 경고(중간 심각도). 실제 본문 수정 없이 수동 편집 검토로 분류했다. 그룹 14의 queue 277과 합쳐 이번 잔여 32건에서 총 2건.
- `VERSION_SCOPE_UNCLEAR`: `SilverStone ST30SF` (queue 282, rev 768)의 초기형/V2 서술 및 `SilverStone ST45SF` (queue 283, rev 766)의 V3/리비전 서술과 정규화 `revisions` 배열이 일치하지 않을 수 있다. 모델/리비전별 사양을 독립 확인하고 기록할 것.
- `SOURCE_SHARED_ACROSS_MODELS`: queue 278, 281, 282, 283, 284, 286, 287, 288, 289, 290의 총 **10개 SilverStone 모델**에서 `https://www.silverstonetek.com/tw/page/PSU-comparison` 공통 사용이 감지되었다(271~290번 묶음 서버 재확인). 공유 출처 자체만으로 오류라고 단정하지 않고 모델별 사실의 적용 가능성을 검증한다.
- 읽기 전용 audit `audit-20261107T024815Z-c0683765` (281~290) 및 `audit-20261107T024828Z-ae735dac` (291~300), 복합 점검 `audit-20261107T024849Z-0a78fe2d` (271~290). 모두 `writes=none`. 이미지/본문 인용/소스 locator/권장 사양의 구조 품질 경고도 다수 남아 있다.
- 기존 정상 ID 복구는 실제 인포박스 투영 ID Backfill을 의미하지 않는다. 모든 검사는 `AUDIT_ONLY`다.

## Product ID 그룹 16 결과 — queue 301~302 (2/2)

- `Thermaltake Toughpower SFX Platinum 750W` (queue 301, revision 759) 및 `Thermaltake Toughpower SFX Platinum 850W` (queue 302, revision 760): 두 문서 모두 기존 게시 이력에서 고유 Product ID 확인. 현재/게시/manifest revision 일치. 신규 ID 충돌 없음.
- 읽기 전용 서버 audit `audit-20261107T024841Z-5c0d4ea3`, `writes=none`. 두 문서는 이미지 미설정·출처 위치 포괄 표기 등의 품질 개선 대상으로 남아 있다.

## Product ID 전체 대조 최종 체크포인트 — 302/302

- **조회 범위 완료: 302/302 (100%)**, 그룹 1~16 모두 `preflight_complete`, 남은 미조회 0건.
- 기존 게시 Product ID **295건** 확인, 중복 없이 모두 고유. 그중 **294건**은 현재 MediaWiki revision, 기존 게시 영수증 revision, 최초 조사 manifest revision이 일치한다.
- **미해결 정체성/이력 예외 8건:** ID 이중 계보 7건 (queue 140 ASUS ROG STRIX Z890-I; 175 Fractal Terra; 245 LIAN LI A3-mATX; 246 LIAN LI A4-H2O; 257 MSI MPG B850I 엣지 TI WIFI; 261 NVIDIA RTX A4000 D6 16GB; 269 Phanteks T30-120) 및 게시 이력 revision 불일치 1건 (queue 205 Intel Core i5-12400F: 위키 rev 393 vs 게시 rev 386).
- **별도 품질·근거 검토**: 일부 GIGABYTE 메인보드·SSUPD MESHROOM D·SilverStone ST30SF/ST45SF의 모델 리비전 구분, 여러 Intel i9 및 SilverStone PSU의 모델 간 공유 출처, 2건의 `INTERNAL_NOTE_EXPOSED` 경고. 이는 위의 8건과 중첩될 수 있으며 Product ID 충돌과 구분한다.
- 권고 작업 순서: (1) 8건 ID/게시 이력 정합성 검토 및 canonical ID 결정; (2) 버전·SKU·출처 유효성 대조; (3) 권리 확인 후 이미지·본문·인포박스 품질 보완; (4) 재조회 및 revision guard 후 별도 승인 절차로 필요한 투영 Backfill/문서 수정.
- **주의**: 이 완료 선언은 기존 345개 전체 문서의 **구조 전수조사 완료**와 별개로, 그 결과 발생한 **302개 Product ID 대조 큐의 조회 완료**를 뜻한다. 실제 위키의 정규화 투영 `product_id` 보완, 14개 누락 프로젝션 Backfill, 제조사 사양의 독립 사실 검증, 비공개 Draft 수정 및 공개 게시가 완료됐다는 의미는 아니다.
- 전 과정 SFFWiki 문서 저장/게시, Product Record 생성/변경, Draft 저장, 이미지 업로드, 리다이렉트는 모두 **0건**. GitHub 조사 큐·요약 문서만 커밋함.

## Product ID 정합성 2차 검토 — 2026-11-07

- [8개 예외 정밀 검토 보고서](identity-reconciliation-2026-11-07.md)를 추가했다. 위키/Record/Draft 수정 없이 `get_product_draft_status`, 현재 위키 투영, 저장 Record, 서버 코드 및 MediaWiki revision diff를 재확인했다.
- **7개 이중 Product ID**: 원인과 차이 필드를 대조했다. 후속 사용자 지시로 정규 ID를 확정했으며, 기존 게시 ID 유지 5건 및 공식 모델 기반 신규 ID 2건(MSI B850I, NVIDIA RTX A4000)이다. DB 이전·alias 적용·백필은 아직 미실행.
- **Intel Core i5-12400F** (queue 205): 게시 rev 386에서 현재 rev 393으로 바뀐 것은 `사진` 인포박스 필드 추가 한 줄뿐임을 MediaWiki diff로 확인했다. 따라서 기술 사양/ID 충돌이 아닌 후속 이미지 편집으로 설명된다. 역사적 게시 영수증 rev 386은 그대로 보존한다.
- **NVIDIA RTX A4000** (queue 261, 재검증 정정): NVIDIA 제품 페이지·gtcs21 공식 PDF는 **140 W**, products/workstations 공식 PDF는 **160 W**다. 두 공식 PDF(©2022 MAY22)의 수치가 서로 달라 공식 출처 충돌이 확인됐다. 기존 위키 160 W를 오기라고 단정하지 않으며 단일 사양 채택·위키 자동 수정 금지. [상세 검토](nvidia-rtx-a4000-official-power-conflict.md).
- 큐 `preflight_status`는 앞선 조사 당시의 결과를 보존하고, 이번 별도 검토는 각 대상의 `reconciliation_review` 및 상단 `reconciliation_review_summary`에 추가했다. 8건을 검토했으나 실제 정규화 수정/ID 병합은 0건.

## 정규 Product ID 선택 및 이전 준비 — 2026-11-07

- 사용자 기준: 새 ID를 허용하되 향후 데이터와 모델 이름을 일관되게 관리한다. 규칙은 `카테고리:정규화된 제조사:정규화된 공식 모델명`이다.
- 정규 ID 결정은 [canonical-product-id-plan.json](canonical-product-id-plan.json)에, 별칭/Record/게시 영수증 이전 방법과 테스트 조건은 [canonical-migration-runbook.md](canonical-migration-runbook.md)에 기록했다.
- 7건 중 5건은 기존 게시 ID 그대로 채택: `motherboard:asus:rogstrixz890igamingwifi`, `case:fractaldesign:terra`, `case:lianli:a3matx`, `case:lianli:a4h2o`, `fan:phanteks:t30120`.
- 공식 모델명 기반의 신규 정규 ID 2건: `motherboard:msi:mpgb850iedgetiwifi`, `gpu:nvidia:rtxa4000`. 서버 직접 조회에서 두 ID 모두 `not_started` 확인. 신규 Product Record는 아직 생성하지 않았다.
- 기존 제목/ID/게시 영수증은 별칭/이력으로 보존한다. 신설 ID를 지금 즉시 `save_product_record`에 입력하면 기존 제목의 `ambiguous` 상태가 해결되지 않거나 심화할 수 있다. **별칭과 이력 병합 기능을 배포한 후에만** 실제 DB 마이그레이션을 실행한다.
- Fractal Terra 색상 SKU, LIAN LI A4-H2O 라이저 옵션, Phanteks T30-120 팬 모드·패키지 등 기존의 출처/조건별 데이터를 보존해야 한다.
- **NVIDIA RTX A4000 자료 정정**: [제품 페이지 140W](https://www.nvidia.com/en-us/products/workstations/rtx-a4000/), [products/workstations PDF 160W](https://www.nvidia.com/content/dam/en-zz/Solutions/products/workstations/nvidia-rtx-a4000-datasheet.pdf), [gtcs21 PDF 140W](https://www.nvidia.com/content/dam/en-zz/Solutions/gtcs21/rtx-a4000/nvidia-rtx-a4000-datasheet.pdf). 출처 자체가 충돌하므로 확정값 및 위키 수정은 보류한다.
- 원인 확인된 `Intel Core i5-12400F`의 rev 386→393 차이는 사진 필드 추가만 해당한다. 이력은 그대로 둔다.
- 현재 진행 상태: **302/302 ID 조회 완료, 7/7 canonical 선택 완료, DB 별칭/Record 이전 0/7, Wiki 수정 0건**. 해당 문서는 구현 명세 및 마이그레이션 준비 단계이며 운영 데이터가 이미 정리됐다는 의미는 아니다.

- 7건 모두 기존 저장 Record의 `product_id`만 선택된 정규 ID로 치환한 **읽기 전용 `normalize_product_record` 검증**이 통과했다(7/7, 오류 0). 다만 사실 검증/병합이 끝난 것은 아니다. A3-mATX는 저장 Record의 권장 표시 필드 8개가 누락돼 현재 위키 사실을 보존해야 하고, NVIDIA는 선택적 `unmapped_facts` 1건을 보존해야 한다.

## 정규 ID 별칭 백엔드 구현 — PR #50 (2026-11-07)

- [PR #50](https://github.com/rokpolar/wiki-ai-extension/pull/50)에서 `product_identity_aliases` 및 `product_identity_migrations` 테이블, 이전 ID의 쓰기 차단, title/ID 상태 조회에서 alias 병합, 게시 영수증 이력 원본 보존을 구현했다.
- `backend/app/plugin/identity_migration.py`는 운영 DB를 직접 변경하지 않고, `--queue-indices`로 명시적으로 선택한 제품만 **새 SQLite 복사본**에서 단일 트랜잭션으로 검증한다. `review_status=approved`와 `approval_scope=backup_copy_only`, hash/리비전/이력/원본 무손실 검사를 통과해야 한다.
- [canonical-merged-record-candidates.json](canonical-merged-record-candidates.json)은 7개 병합 후보를 저장한다. 7/7 스키마 검증 통과, **6개는 사본 전용 검증 승인**, NVIDIA 1개는 140/160W 공식 출처 충돌로 보류했다.
- 모델/조건별 자료 보존: Fractal Terra 3색 SKU·7개 구성 후보(중복 의미의 조건 검토 필요), A4-H2O X5/A5 2종 SKU·2개 구성, Phanteks T30-120 2종 SKU·3개 모드, MSI 공식 모델명, NVIDIA 공식 자료 간 140/160 W 충돌과 기존 위키의 160 W를 별도 기록한다.
- 배포 전 검증: PR CI 통과, 운영 SQLite 백업 및 새 DB 복사본 Dry-run, 이미지 작업/다른 Product ID 참조 경로 확인, 현재 위키 revision 재조회, 공개 내용 변경 시 별도 승인 필요.
- **운영 상태**: 신규 별칭/Record 이전 0건, 위키 실제 수정/게시 0건. 이전 302/302 조사 완료 기록은 유지.

## 7개 병합 후보 제조사 검증 및 데이터 보존 검사 — 2026-11-07

- [공식 자료 검증 보고서](official-fact-verification-2026-11-07.md)를 추가했다. ASUS, Fractal Design, LIAN LI, MSI, NVIDIA, Phanteks의 제조사 원문에서 핵심 사양·SKU·조건을 재검증했다.
- Fractal Terra는 중복된 극단 구성 2개를 근거 있는 별칭으로 병합하여 7개 → 5개 대표 구성으로 정리하고, 제조사의 7단계/2가지 GPU 높이 제한 표를 `official_spine_reference`에 그대로 보존했다.
- LIAN LI A3-mATX 기본 강철형의 Black/White 모델 번호를 SKU 2개로 추가했다. Wood/Glass Edition은 별도 재질·에디션 범위 검토 대상으로 남겼다.
- 해당 두 제품의 병합 후보는 `normalize_product_record` 재검사에서 모두 오류·경고 0건으로 통과했다. 7개 전체 후보의 Record 스키마 검증 통과 상태는 유지한다.
- 마이그레이션 검사 개선: 기존에는 SKU/구성 이름만 비교했지만 현재 PR은 변경된 옵션·조건·수치를 직접 비교하며, 제조사 근거가 있는 구성명 통합만 허용한다. 기존 값이 빠졌거나 승인되지 않은 수치 변경은 차단한다.
- 후속 검토에서 6개 후보는 `approved`+`backup_copy_only`, NVIDIA 1개는 `blocked_official_source_conflict`로 구분했다. 실제 운영 DB 이관이나 위키 수정은 실행하지 않았다.

## 정규 ID 필드 전체 검토 및 역사적 노트 분리 — 2026-11-07

- [69개 정규화 필드 검토 기록](field-evidence-review-2026-11-07.md)을 추가했다. 7개 후보의 검토 대상 69개 중 확정 기재 가능 68개는 차이 31개(공식 출처 근거), 동일값 22개, 제조사 근거로 추가한 단독 필드 9개, `unknown` 6개로 구분된다. NVIDIA board_power 1개는 공식 자료 충돌로 **단일 값 미확정** 처리한다.
- NVIDIA RTX A4000의 기존 `unmapped_facts` 14개 중 13개는 기술 사실이지만 `wiki_identity_note` 1개는 과거 Wiki rev 102를 인용하는 관리 메모였다. 현행 Wiki rev 821과 혼동될 수 있어 신규 정규 Record 후보에서만 분리했고, 원본과 후보의 감사 메타데이터에 보존했다.
- 마이그레이션 코드/테스트에 근거 있는 관리 메모 분리 및 원본 Record 스냅샷 보존 규칙을 추가했다. 임의의 미정규 사실 삭제/변조는 여전히 거부한다.
- 7개 후보 모두 스키마 검증은 통과했으며 6개는 격리 DB 사본 검증 전용으로 승인, NVIDIA는 공식 자료 충돌 때문에 보류했다. 운영 DB 이전과 위키 수정은 아직 실행하지 않았다.

## 중요 사실 정정: NVIDIA RTX A4000 공식 데이터시트 상충 — 2026-11-07

- [자료 충돌 원문 비교 및 후속 차단 기록](nvidia-rtx-a4000-official-power-conflict.md)을 작성했다. 동일 NVIDIA RTX A4000의 공식 제품 페이지와 gtcs21 PDF는 140 W, products/workstations PDF는 160 W다.
- 이전 보고서의 'NVIDIA PDF 두 건 모두 140 W' 및 '위키 160 W는 오기'라는 설명은 **오류**이므로 철회한다. PDF 첫 페이지를 각각 직접 대조했다.
- NVIDIA 후보는 단일 `board_power` 값을 정규 사실에서 제외하고, `source_conflicts`에 140 W·160 W 양쪽 원본/출처를 유지한다. 상태 `blocked_official_source_conflict`.
- SKU/필드 조사 69개 중 충돌 1개를 분리했으며, 68개 항목만 확정 또는 명시적 unknown 상태다. 운영 DB 마이그레이션/위키 수정 0건.

## 부분 마이그레이션 준비 체크포인트 — 2026-11-07

- `audit-20261107T072054Z-c02cf6ce` 읽기 전용 검사: 7개 위키 rev 7/7 일치, 원본 Record hash 7/7 일치, 활성 Draft 0.
- 공식 출처 기준 비충돌 6개(140, 175, 245, 246, 257, 269)는 `approved` / `approval_scope=backup_copy_only`로 제한적 승인했다. **정규 ID 실제 적용은 0건**.
- NVIDIA RTX A4000(261)은 `blocked_official_source_conflict`: 제품 페이지/gtcs21 PDF 140W vs products/workstations PDF 160W. 정규 Record 후보는 `fields.board_power`를 확정하지 않고 `source_conflicts`에서 두 값을 보존하며 위키는 수정하지 않는다.
- 구현은 `--queue-indices 140 175 245 246 257 269` 선택으로 6건을 **새 SQLite 사본에만** 검사하도록 지원한다. 7건 전체 기본 실행은 의도적으로 거부된다.
- [안전한 사본 실행 방법](canonical-migration-runbook.md), [NVIDIA 원문 충돌 보고서](nvidia-rtx-a4000-official-power-conflict.md).

## 최신 결정: 7건 사본 이전 승인 및 NVIDIA 160 W (2026-11-07)

- 사용자 지시에 따라 NVIDIA RTX A4000(queue 261)의 Canonical Record `board_power=160 W`를 선택했다. 근거는 NVIDIA의 [products/workstations 공식 PDF](https://www.nvidia.com/content/dam/en-zz/Solutions/products/workstations/nvidia-rtx-a4000-datasheet.pdf)다.
- NVIDIA 제품 페이지와 [gtcs21 공식 PDF](https://www.nvidia.com/content/dam/en-zz/Solutions/gtcs21/rtx-a4000/nvidia-rtx-a4000-datasheet.pdf)의 **140 W**는 공식 출처 차이 이력과 원본 Record 스냅샷에 유지한다. 제조사 자료의 불일치가 해결됐다고 주장하지 않는다.
- 7개 Product ID 병합 후보(queue **140, 175, 245, 246, 257, 261, 269**) 모두 `approved` / `approval_scope=backup_copy_only`. 기존 위키 RTX A4000 표기도 160 W이므로 수정 불필요하다.
- Canonical Record는 160 W 확정 필드를 보존하고, `unmapped_facts.board_power_official_document_discrepancy`에 140 W/160 W 출처 차이를 별도 기록한다. 이전 데이터 및 게시 영수증은 변경하지 않는다.
- SQLite 사본에서는 **7개 신규 정규 Record, 7개 마이그레이션 이력, 9개 별칭 증가**가 예상되며 실제 DB 접근과 검증 전에는 실행 완료로 보고하지 않는다.
- [운영 DB 사본 점검 절차](canonical-migration-runbook.md), [제품 병합 후보](canonical-merged-record-candidates.json), [NVIDIA 결정/출처 이력](nvidia-rtx-a4000-official-power-conflict.md), [사전 점검 기록](backup-copy-preflight-2026-11-07.md) 참고.

## Phase 2 준비 결과 (2026-11-08 KST)

PR #55 병합 후 공개 GET 전수조사와 14개 후보 검토를 수행했다. [준비 보고서](backfill-readiness-report.md), [기계 판독 요약](backfill-readiness.json), [인벤토리 모집단 비교](../inventory/inventory-comparison.md)를 참조한다. READY3 / NEEDS_REVIEW6 / BLOCKED4 / NOT_APPLICABLE1이며, READY도 게시 승인이 아니다. 이번 준비 단계에서는 운영 DB, Draft, Wiki, 이미지, 배포·서비스를 변경하지 않았다.
