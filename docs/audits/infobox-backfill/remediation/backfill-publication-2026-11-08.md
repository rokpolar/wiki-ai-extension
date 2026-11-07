# 승인된 3개 인포박스 Backfill 게시 결과 — 2026-11-08 KST

결과: PASS. PR #56을 main에 병합한 뒤 ZOTAC 1건을 게시·검증했다. 성공을 확인한 후 G.Skill Z5i, Fractal North 순으로 게시·검증했다. 나머지 11개는 보류했고 본문·revision과 비대상 Record/작업 항목의 불변성을 확인했다.

## 승인 및 코드 기준

- 사용자 승인: PR #56 최종 검토·main 병합 및 READY_FOR_REVIEW 3건의 실제 Backfill. ZOTAC 먼저 게시·검증, 이후 G.Skill/North 진행, 나머지11개 보류.
- [PR #56](https://github.com/rokpolar/wiki-ai-extension/pull/56) 병합 커밋: `26ae75a74279202bbae1372af175507b3fb42f7f`.
- 검토한 PR HEAD: `7da06fd945f91c010efdb7f4db49031ae6c0c46c`.
- [PR CI](https://github.com/rokpolar/wiki-ai-extension/actions/runs/42390055254): 6/6 SUCCESS. 로컬 백엔드 재검증: 1,590 passed / 1 skipped. 건너뛴1건은 선택적 PDF 의존성이 없는 검사다.
- 운영 앱의 게시 기능 변경 없이 기존 검증·저장·승인·게시 경로를 사용했다. 서버 배포와 재시작은 수행하지 않았다.

[기계 판독 결과](backfill-publication-2026-11-08.json), [게시 후 전체 인벤토리](../inventory/after-backfill-2026-11-08.json)를 함께 참조한다. `backfill-readiness.*`, `proposals/*.json`, `inventory/latest-inventory.json`은 게시 전 승인 입력으로 보존한다. 그 파일의 PREPARE_ONLY/미게시 상태 및 revision은 당시의 기록이다.

## 실제 게시 및 검증

| 순서 | 문서 | revision | Canonical Product ID | 결과 |
|---|---|---|---|---|
| 1 | [ZOTAC RTX 4080 SUPER Trinity Black](https://sffwiki.org/index.php?oldid=827) | 274 → 827 | `gpu:zotac:geforce-rtx-4080-super-trinity-black-edition-16gb` | PASS |
| 2 | [G.Skill Z5i Mini-ITX](https://sffwiki.org/index.php?oldid=828) | 204 → 828 | `case:gskill:z5i` | PASS |
| 3 | [Fractal North](https://sffwiki.org/index.php?oldid=829) | 228 → 829 | `case:fractal-design:north` | PASS |

각 문서에서 다음 사항을 확인했다.

- 게시 직전 실제 Wiki revision·전체 본문/인포박스 해시·기존 Record 해시가 승인 입력과 일치했다. 계정/wiki binding, 실제 편집 권한, ID·별칭·Draft·게시 충돌 검사도 통과했다.
- 승인된 인포박스 한 개만 바꿨으며, 저장된 Draft와 게시된 전체 텍스트가 승인 후보의 SHA-256과 일치했다. 인포박스 밖 문자열과 기존 `사진` 값은 동일했다.
- 서버 정규화·Draft 검증·게시 readiness·실제 미리보기가 성공했다. 긴 표시 값에 대한 비차단 경고는 기록했고 오류는 없었다.
- 로그인 없는 공개 API로 namespace0, 실제 게시 revision, 승인 기준 부모 revision, 전체 본문 해시, Canonical ID, parser 출력/이미지 목록을 별도 조회했다. parsewarnings 및 parser error는0이다.
- 기존 G.Skill/North 이미지2개는 공개 imageinfo의 SHA-1·최종 수정 시각도 확인했다. 두 파일 모두 Backfill 시작 전 수정된 파일로 유지됐다.
- 저장 Record의 Wiki revision 연결과 실제 게시 영수증을 확인했다. 실제 앱의 제목 조회와 Product ID 조회가 같은 고유 ID 및 `published` 상태를 반환했다.

ZOTAC은 기존 ID를 재사용했고 원본 해시 `b1a8385ee2380a3f51eadf8a8bcc65ce030bc407911c13d150f60a4620e10bc3`의 Record snapshot을 이력에서 확인했다. 기존 출처·SKU·aliases·unmapped facts를 유지한 승인 후보를 저장했다. 보드320W와 글로벌 Pacific 판매일 표기를 확인했고, 사진은 없는 상태로 유지했다.

G.Skill은 W190/D307.5/H417.5mm, HDD 유무에 따른 GPU330/230mm, CPU70mm 및 후면 라디에이터 조건을 구조와 표시에서 확인했다. 기존 사진 파일명은 그대로다.

North는 Mesh 브래킷 유무145/170mm, TG170mm와 전면 팬/라디에이터의 GPU355/300mm 조건을 분리했다. 4개 SKU를 보존했으며 기존 본문과 `7557.jpg`를 유지했다.

## SQLite 및 이력 정합성

| 항목 | 실행 전 | 실행 후 | 검증 |
|---|---:|---:|---|
| Product Record | 36 | 38 | ZOTAC1개 갱신, G.Skill/North2개 추가 |
| Record history | 47 | 53 | 기존47개 행 그대로, 새 저장·게시 연결 snapshot6개 추가 |
| Draft 기반 게시 영수증 `publications` | 5 | 8 | 기존5개 행 동일, 실제 게시 영수증3개 추가 |
| 대화형 게시 원장 `document_publications` | 437 | 437 | 기존437개 행 내용 동일 |
| 대화형 제출 원장 `document_submissions` | 437 | 437 | 기존437개 행 내용 동일 |
| Product ID 별칭 | 9 | 9 | 기존 행 동일 |
| ID 마이그레이션 원장 | 7 | 7 | 기존 행 동일 |
| Draft / Draft-Record 연결 | 12 / 12 | 15 / 15 | 기존 행 동일, 게시 완료3개 추가 |
| Work item | 14 | 14 | 비대상 행 동일, 이3개 제품의 Work item은 없음 |
| 이미지 작업 메타데이터 | 92 | 95 | 기존92개 동일, 게시 대상3개 추적 행 추가 |
| SQLite integrity_check | — | `ok` | PASS |

두 게시 원장은 별도 테이블이므로 `437→440`으로 표시하지 않는다. 이번 게시의 새 영수증3개는 Draft 기반 `publications`에 기록됐다. 기존 영수증·게시 원장·Record history·별칭·마이그레이션 원장은 행 내용까지 대조했다. 비대상 Product Record35개와 비대상 Work item도 동일했다.

이미지 작업의 새3개 행은 정상 게시 경로가 만드는 `direct_intent` 추적 기록이다. 이 작업에서 이미지 업로드·파일 교체는 수행하지 않았으며, 기존 이미지 작업92개와 Wiki 파일 참조는 그대로다.

## 인증 및 안전 사본

유효한 기존 MediaWiki 로그인으로 앱의 정상 SSO를 거쳤다. 실제 계정 정체·Wiki 편집 권한·기존 owner/account/wiki binding을 확인하고, 앱의 공유 Record/Draft 검증 서비스와 로그인·Origin·CSRF·승인 검사를 거치는 웹 게시 API를 사용했다. 각 제품의 정확한 Draft/내용 해시에 사용자의 게시 승인을 적용했다. OAuth scope 및 다른 연결의 토큰은 변경하지 않았다.

첫 Record 저장 전에 SQLite Backup API로 일관된 사본을 만들었다. 원본을 `mode=ro`로 열었고, 사본 생성은 약0.118초였다. 사본을 서버의 root 전용 백업 위치에 보존한 후 `integrity_check=ok`를 확인했다. 원본 SQLite 파일 교체, 서비스 중단 및 DB 복구 실행은 하지 않았다. 인증정보·계정 값·원본 DB 파일·전체 DB dump는 GitHub에 포함하지 않았다.

## 전체 인벤토리 재검사 및 보류 범위

| 항목 | 게시 전 | 게시 후 |
|---|---:|---:|
| 제품 틀 문서 | 338 | 338 |
| 제품 / 테스트 | 322 / 16 | 322 / 16 |
| 유효 투영 | 308 | 311 |
| 제품 투영 누락 | 14 | 11 |
| 테스트 투영 누락 | 16 | 16 |
| stale/invalid, 다중 틀, 조회 오류 | 각0 | 각0 |

전체 공개 GET 재조사에서 승인된3개만 revision이 바뀌었다. 나머지335개 제품 틀 문서의 revision은 같았다. 다음11개는 전부 HELD이며, 게시 전후 revision·전체 본문 해시가 같다.

| 보류 문서 | revision | 결과 |
|---|---:|---|
| ARSYLID M24 pro | 219 | HELD / 변경0 |
| Colorful RTX5070 mini | 77 | HELD / 변경0 |
| Colorful iGame RTX5050 Ultra OC 8GB | 185 | HELD / 변경0 |
| DAN C4-SFX | 153 | HELD / 변경0 |
| FormD T1 V2.1 | 283 | HELD / 변경0 |
| Fractal Ridge | 208 | HELD / 변경0 |
| LAOPENG LP-P6 | 302 | HELD / 변경0 |
| LAOPENG LP-P8 | 217 | HELD / 변경0 |
| LIAN LI DAN B4-mATX | 221 | HELD / 변경0 |
| NVIDIA RTX PRO 5000 48GB Blackwell | 235 | HELD / 변경0 |
| 인텔 코어 Ultra7 270K Plus | 175 | HELD / 변경0 |

이11개의 기존 사실 충돌·SKU/revision 식별·중복 문서 판단은 [준비 보고서](backfill-readiness-report.md)에 남겨 뒀다. 후속 사실 확인과 별도 게시 승인이 필요하다.

## 운영 결과

- PASS: 승인한3건 게시, 실제 revision·투영·Record·영수증·제목/ID 조회, 본문·사진 보존, 나머지11개 불변성, SQLite 무결성.
- NOT EXECUTED: 운영 배포·서비스 재시작·이미지 업로드/교체·리다이렉트/문서 통합·PostgreSQL 전환·DB 복구.
- 작업 후 API/MCP는 healthy, source worker는 running이며 세 컨테이너의 restart count는0이다. 시작 시각은 모두 실행 전인 2026-11-07 13:02 UTC다.
- 복구가 필요하면 최신 revision을 다시 확인하고 해당 인포박스의 보정안을 새 게시 이력으로 적용한다. 기존 영수증과 과거 Record snapshot은 보존한다. 안전 사본의 실제 복원은 이번 검증 범위에서 실행하지 않았다.
