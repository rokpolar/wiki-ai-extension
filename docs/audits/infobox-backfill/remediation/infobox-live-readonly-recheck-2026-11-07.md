# SFFWiki 인포박스 운영 재감사 — 읽기 전용 (2026-11-07)

- 실행 시각: **2026-11-07 23:54~23:55 KST** (UTC `14:54:56~14:55:04`)
- 실행 경로: SFFWiki MCP `audit_wiki_pages` (limit=50, offset=0/50/100/150/200/250/300; 350에서 0건 확인)
- 모드: **AUDIT_ONLY / writes=none**
- 연계 작업: 기존 345개 문서 전수조사·14개 투영 누락 대상 및 [인포박스 inventory 기능](../../../../infobox-inventory.md)
- 주의: 이 검사는 `audit_wiki_pages` 기반 **구조·품질 감사**다. PR #48에서 구현한 `infobox_inventory` CLI의 `embeddedin` 전수 열거 및 `wiki_record.read` 판정은 아직 이 운영 스냅샷에 실행되지 않았다. 두 도구의 모집단과 판정값을 혼동하지 않는다.

## 전체 재감사

| 항목 | 운영 재조회 |
|---|---:|
| 스캔 페이지 | **345** |
| 제품 | **322** |
| 테스트 페이지 | **16** |
| 기타 일반 | **7** |
| 상태 `issues` | 328 |
| 상태 `excluded` | 16 |
| 상태 `not_applicable` | 1 |
| `PROJECTION_MISSING` | **14** |
| High priority | 12 |
| Medium priority | 307 |
| `SOURCE_MISSING` | 12 |
| `SOURCE_LOCATOR_PLACEHOLDER` | 302 |

각 실행의 `scanned` 합은 50+50+50+50+50+50+45=345. offset=350은 0건이다. `SOURCE_LOCATOR_PLACEHOLDER` 등은 해당 이슈가 발생한 검사 결과의 집계이며 독립 사실 검증이나 이미지 저작권 승인으로 해석하지 않는다.

| Offset | Count | `run_id` | `findings_hash` |
|---:|---:|---|---|
| 0 | 50 | `audit-20261107T145456Z-2d95385e` | `2d95385e72c036f2e28d902d92a14b70ac34638d903829eb214d9da3f63c2b5f` |
| 50 | 50 | `audit-20261107T145458Z-2bbba325` | `2bbba325f40373a16848d5a561e0166ed0aabfbaf27c5fba44e302ce89a2f918` |
| 100 | 50 | `audit-20261107T145458Z-b29da9c6` | `b29da9c6a042d0e7639de6f3f7bf9b6187c271ac151b5e5e2d17ca197abc543e` |
| 150 | 50 | `audit-20261107T145458Z-e2bcf3b4` | `e2bcf3b4d88b7e87ce674c2297a84f4fb7588dda825842071b436c9b912f12f8` |
| 200 | 50 | `audit-20261107T145503Z-a829d9b6` | `a829d9b6bbd18f8e0f5faec47111c6e01ca3e0df8d15f4f0dab7e617e8d90604` |
| 250 | 50 | `audit-20261107T145504Z-eed13ad2` | `eed13ad233c4a9e8459e1bac21d97b3e735ef4432ce655de06e38389e4a6d3e4` |
| 300 | 45 | `audit-20261107T145503Z-fb194e30` | `fb194e30b86c9efa68677263536446275b0d641423d3ea0e864e4e9deb387108` |

## 14개 누락 대상: 운영 재검사

14개를 제목으로 재조회한 별도 `audit_wiki_pages`에서 **14/14 `PROJECTION_MISSING`**. 기준 `queue.json`의 예상 Wiki revision과 **14/14 일치**. `get_product_draft_status(wiki_title=...)` 결과 중 2건에 기존 저장 Record가 있고 나머지 12건은 `not_started`다.

| Queue index | 문서 | Wiki revision | Record 상태 | 검토 구분 | 편집 전 차단 조건 |
|---:|---|---:|---|---|---|
| 123 | ARSYLID M24 pro | 219 | not_started | ID/출처 | 제목 M24 pro vs 인포박스 M24 프로, 제조사 근거 누락 |
| 154 | Colorful RTX5070 mini | 77 | not_started | HOLD: 모델 미확정 | 제조사/SKU 구분 및 필수 GPU 정보 누락 |
| 156 | Colorful iGame RTX5050 Ultra OC 8GB | 185 | not_started | HOLD: 옵션명 | 제목과 인포박스의 W OC 차이, 공식 SKU 불명 |
| 168 | DAN C4-SFX | 153 | not_started | HOLD: 하드웨어 리비전 | V1/V2 치수 차이, 명시 범위 필요 |
| 184 | FormD T1 V2.1 | 283 | record_saved | 기존 Record 재사용 | `case:formd:t1-v2-1`, V2.1과 V2.5 범위 혼용 금지 |
| 185 | Fractal North | 228 | not_started | 조건부 SKU | Mesh/TG 패널, 전면 라디에이터 등 조건별 한계 |
| 186 | Fractal Ridge | 208 | not_started | HOLD: 라이저 Revision | PCIe 4.0 초기/수정 riser 및 모델별 SKU 범위 |
| 188 | G.Skill Z5i Mini-ITX | 204 | not_started | 공식 자료 확보 | HDD 설치 여부별 GPU 길이 제한 및 치수 축 검증 |
| 257 | LAOPENG LP-P6 | 302 | not_started | HOLD: 모델/리비전 | LP-P6 vs LP-P6 V2, 신뢰 가능한 제조사 자료 부재 |
| 258 | LAOPENG LP-P8 | 217 | not_started | HOLD: 출처 | 제조사 자료와 W/D/H 축 미확정 |
| 262 | LIAN LI DAN B4-mATX | 221 | not_started | HOLD: 규격 불일치 | CPU 쿨러 높이 Wiki 168 mm vs 공식 165/159 mm, SKU 조건 |
| 278 | NVIDIA RTX PRO 5000 48GB Blackwell | 235 | not_started | 모델/VRAM 구분 | 48 GB와 72 GB 사양 섞지 않기 |
| 337 | ZOTAC GAMING 지포스 RTX 4080 SUPER Trinity D6X 16GB Black | 274 | record_saved | 기존 Record 재사용, 우선 검토 | `gpu:zotac:geforce-rtx-4080-super-trinity-black-edition-16gb`, Record hash/revision/source 재검사 |
| 340 | 인텔 코어 Ultra7 270K Plus | 175 | not_started | HOLD: 중복 페이지 | 기존 `Intel Core Ultra 7 270K Plus`(검토 당시 rev 395)와 모델 중복, 리다이렉트/이력 승인 필요 |

기존 Record 재확인:
- FormD `case:formd:t1-v2-1` / `de12787efb0d7010d0319c7bf96522eb5a523bb531e0363f0f325b1d856a1f70`; Draft 0.
- ZOTAC `gpu:zotac:geforce-rtx-4080-super-trinity-black-edition-16gb` / `b1a8385ee2380a3f51eadf8a8bcc65ce030bc407911c13d150f60a4620e10bc3`; Draft 0.
- 비대상 제품은 이 기록만으로 새 Product ID를 확정하거나 Record를 저장하지 않는다.

## 권장 후속 순서 (아직 **승인·게시 아님**)

1. **실행 가능한 초기 비교 대상:** ZOTAC(기존 Record)과 G.Skill Z5i(공식 자료 위치 확인). 각 제품에서 현재 Wiki revision/공식 모델/SKU/출처 범위를 대조하고, 새 문서 전체를 교체하지 않는 최소 diff를 별도 초안으로 작성한다.
2. **기존 Record 및 버전 범위 검증:** FormD T1 V2.1, Fractal North, Fractal Ridge, DAN C4-SFX. 하드웨어 리비전/조건별 구성 수치를 독립적으로 확인한다.
3. **식별/출처 검토:** ARSYLID M24, Colorful 2건, LAOPENG 2건, NVIDIA RTX PRO 5000 48GB.
4. **사실 불일치 및 중복 승인:** LIAN LI B4-mATX 168/165/159 mm 차이 해소; Intel 270K Plus 문서 병합·리다이렉트 처리 여부는 개별 사용자 결정 대상이다.
5. 변경이 필요한 대상만 source-backed Record/인포박스 diff와 Wiki revision guard를 준비한다. 실제 Wiki·Draft·Record 저장/게시/이미지 업로드는 **이번 실행에서 수행하지 않는다**.

## 다음 코드 작업과 검증 경계

- 현재 기존 [PR #48](https://github.com/rokpolar/wiki-ai-extension/pull/48)의 `infobox_inventory.py`는 오래된 `main` 기준 Draft 상태였으므로 최신 `main`에 이식 후 테스트해야 한다.
- `agent_ready_candidate`와 같은 필드는 **검토를 위한 분류**이지 데이터가 공식적으로 참이라는 인증이나 공개 편집 권한이 아니다. 새로운 source-link coverage는 단지 출처 ID 참조 무결성 검사다.
- 전체 345개 `audit_wiki_pages`는 저장소의 새로운 CLI `infobox_inventory` 결과가 아니다. 새 CLI는 별도 실행 시 `embeddedin` 페이지 범위, `valid_projection`/legacy/stale 등을 자체 재검사해야 한다.
- GitHub 코드/보고서만 변경 가능. **운영 DB, 공개 Wiki, 이미지, Draft, 리다이렉트 변경 0건**.

참고: [14건 원본 작업 큐](queue.json), [운영 ID 마이그레이션 결과](production-migration-2026-11-07.md).
