# MCP 도구와 통합 계약 (V2)

SFFWiki MCP(ChatGPT, Claude, Codex, Cursor 등 OAuth 2.1 지원 MCP 클라이언트 공통)는 승인된 SFFWiki 회원 전용이며 pending 계정은 Build Studio 웹 업로드(`/build-studio/?mode=submit`)로 검수 대기열에 제출합니다.

V2는 17개 도구를 제공합니다. 등록 코드는 `backend/app/mcp_server/tools/__init__.py`의 `register_tools`, 정확한 입력·설명·annotation 계약은 `backend/tests/fixtures/mcp_*contracts.json`, 작성 지침은 `backend/app/mcp_server/instructions.py`에 있습니다.

| 도구 | 종류 | 하는 일 |
|---|---|---|
| `search_wiki` | 조회 | 제목 검색(`query`만). 목록 요청일 때만 `category`·`manufacturer`·날짜·`sort`·`cursor` 필터, `stats_only=true`면 카테고리별 문서 수와 최근 `recent_days`일 생성·수정 현황 |
| `get_wiki_page` | 조회 | 최신 리비전의 깔끔한 `wikitext`, `revision_id`, `sections`, `templates`, `has_photo`/`photo_filename`. 숨은 칸(`정규화 사양`, `SKU 사양`)은 빼고 `hidden_params_omitted`에 표시 |
| `get_wiki_template` | 조회 | 인자 없이 제품 인포박스 목록(`category`, `template_name`, `has_photo_param`), 이름을 주면 TemplateData 칸·형식 힌트(`unit`, `allowed_values`, `format_hint`)와 `photo_param`(사진 칸이 없으면 `null`) |
| `save_wiki_page` | 쓰기(게시) | 문서 작성·수정의 단일 경로(제품·일반 문서 모두 허용, 대표 사진 및 `gallery_filenames` 지원). 아래 참고 |
| `submit_review` | 쓰기 | 사용자가 준 후기나 게시글 URL에서 추출한 원문·사진(최대 20장, `extract_source_photos=true` 또는 `photo_urls`)을 `<문서>/후기/<연결 계정>`으로 게시(제품·일반 문서 모두 연결 가능) |
| `move_wiki_page` | 쓰기 | 명시적 요청이 있을 때 문서 이동. 기본 `dry_run=true` |
| `delete_wiki_page` | 쓰기 | 명시적 요청이 있을 때 문서 삭제. 기본 `dry_run=true`, 본인 후기 사진 또는 공개 커뮤니티 모델 동시 삭제 지원 |
| `find_page_images` | 외부 조회 | 최대 5개 페이지에서 대표·본문 사진 후보 탐색(최대 20장, 디시인사이드 게시글 본문 이미지 및 Referer 처리 지원). 업로드하지 않음 |
| `upload_wiki_image` | 쓰기(업로드) | 이미지 URL(`image_url`/`image_urls`), 원본 게시글 본문 사진 일괄 추출(`extract_from_source_page=true` + `source_page_url`, 최대 20장), 또는 ChatGPT 첨부(`photo`) 업로드. 문서는 바꾸지 않음 |
| `fetch_source_url` | 외부 조회 | 공개 웹 페이지를 읽기 쉬운 텍스트와 본문 이미지 목록(`images`, `image_count`)으로 추출(SSRF 방어). 디시인사이드 게시글은 갤러리 UI를 제외한 깔끔한 본문·메타데이터(`post`)·사진 목록을 반환 |
| `get_profile` | 조회 | 연결 계정(`username`, `groups`, `is_admin`, `can_write`)과 `server_version`·`build_commit`·`tool_contract_hash`·`tools`. 작성 전에 부를 필요 없음 |

## 3D 모델만 삭제

`delete_3d_model(page_title, slot="all", reason="", part_id=None, dry_run=true)`은 **위키 문서를 유지한 채** 공개 모델만 카탈로그에서 내립니다. 사용자가 모델 삭제를 명시적으로 요청한 경우에만 사용합니다.

1. 기본값 `dry_run=true`로 대상 모델, 소유자, `slots_to_remove`를 확인합니다. 한 문서를 여러 색상이나 변형이 공유하면 `part_id`로 지정하며, 문서 제목과 맞지 않으면 `page_title_mismatch`로 거부합니다.
2. 사용자가 확인하면 `dry_run=false`로 실행합니다. `deleted=true`여야 완료입니다. `studio_outcome_unknown`이면 `get_3d_model_info`로 확인한 뒤에만 다시 시도합니다.

AIO는 `slot`으로 워터블록(`primary`)과 라디에이터(`radiator`)를 따로 지정할 수 있습니다. 권한, 복원 규칙은 [Build Studio API 가이드 7.2](build-studio-api-guide.md)와 같습니다.

## 제품 문서와 공개 모델 함께 삭제

사용자가 **문서와 공개 모델 둘 다 삭제**하라고 명시한 경우에만 `delete_wiki_page`에 아래 두 인자를 함께 추가합니다. 두 인자를 모두 생략하면 기존 문서 삭제 동작을 유지합니다.

1. `get_wiki_page`로 원문 제목과 `expected_page_id`, `base_revision_id`에 넣을 값을 확인합니다.
2. `get_3d_model_info`의 `id`를 `catalog_part_id`에, `activeRevision`을 `expected_model_revision`에 넣습니다.
3. `page_title`, 두 문서 식별자, 두 모델 식별자, `reason`을 전달해 기본값 `dry_run=true`로 확인합니다. `ready=true`이면 같은 값으로 `dry_run=false`를 명시해 실행합니다.
4. `deleted`, `verified`, `catalog_removed`가 모두 참이어야 완료입니다. 모델 파일과 버전 이력, 비공개 초안, 사진, 다른 제품은 유지됩니다. 이미 배포된 GLB의 직접 URL은 계속 열릴 수 있습니다.

연결 계정에는 위키의 문서 삭제 권한과 Studio의 활성 모델 소유권 또는 Studio 관리자 권한이 필요합니다. AIO는 워터블록과 라디에이터를 함께 내리고 함께 복원하므로 둘 다 소유해야 하며, 라디에이터만 있는 모델은 거부합니다. 원문 ID를 기록하지 않은 구형 모델, 리디렉션, 공유 문서, 버전 충돌은 거부합니다. Studio API를 먼저 배포하고 MCP를 갱신한 뒤 클라이언트의 도구 메타데이터를 새로 읽으세요.

### 실패 복구

MCP는 내부 `POST /api/studio/models/{part_id}/catalog-deletion`으로 활성 버전을 내려놓고 위키 삭제를 요청합니다. 위키가 명시적으로 거부하면 같은 버전을 다시 활성화합니다. 결과가 불분명하면 자동 복구와 재삭제를 중단합니다.

- `catalog_operation`이 있으면 운영자가 `catalog_part_id` 및 해당 작업의 페이지 ID와 위키 삭제 로그를 대조합니다. 응답 자체가 유실되면 Studio DB의 `studio_catalog_deletions`에서 `state='staged'`인 작업의 ID, 모델 ID, 버전, 문서 ID 및 계정을 확인합니다.
- 위키 삭제가 확인되면 관리자 인증으로 위 엔드포인트에 `catalog_operation` 객체의 `operationId`, `wikiTitle`, `pageId`, `expectedRevision`과 `phase="commit"`을 전송합니다. 삭제되지 않았음을 확인한 경우에만 `phase="restore"`를 보냅니다. 위키 삭제를 다시 요청하지 마세요.
- 같은 종료 단계는 재전송할 수 있습니다. 미완료 작업 동안 해당 모델과 문서의 신규 게시를 차단합니다. `check`는 읽기 전용입니다.

## Build Studio

- `generate_3d_model`: 승인된 SFFWiki 회원과 관리자가 mm 단위 형상 목록을 Blender로 렌더링해 GLB와 6면 검수 시트(WebP)를 생성합니다. 응답의 `existing_model`로 신규/수정 여부를 알 수 있습니다. `publish=true`면 검증 통과 시 바로 Studio 카탈로그에 공개합니다.
- `register_3d_model`: 본인이 만든 `job_id` 또는 파일 첨부를 지원하는 MCP 호스트(ChatGPT 등)의 GLB(+ 선택 프리뷰)를 Studio에 등록합니다. 로컬 `.glb`/`.blend` 파일이 있는 데스크톱/CLI MCP 클라이언트(Claude, Codex, Cursor 등)는 `create_model_upload_session`으로 직접 업로드합니다. `submission_type`은 `new`(모델 없는 제품) / `update`(기존 모델 수정·교체) / 생략(자동 판별), `license`는 `CC-BY-4.0`·`CC0-1.0`·`SFFWIKI-COMMUNITY`입니다.
- `get_3d_model_info`: 위키 문서 제목(또는 별칭)으로 기존 3D 모델의 GLB·프리뷰 URL, 치수, 마운트 인터페이스, 필수 노드, 출처, 최근 버전 이력, 카테고리 검증 규격(`specRules`: `originCheck` 포함)과 SFFWiki 모델링 규칙(`modelingRules`: 필수 레퍼런스 시점 `requiredReferenceViews`, 실물 3D 지오메트리·UV/라벨 방향·자체 검수 기준 `craftsmanshipRules`, 표준 소켓 Euler 회전 `standardSocketPoses`, 케이스/메인보드 실부품 가조립 검증 절차 `visualFitCheck`, 표준 치수, 설명서 부재 시 폴백 배치 규칙)을 조회합니다. 모델이 없어도 `category`를 함께 넘기면 `{found: false, title, category, specRules, modelingRules}`를 반환하므로 신규 모델링 전에 먼저 호출해 규칙을 확인합니다.
- `create_model_upload_session`: 승인된 회원과 관리자에게 문서 하나와 카테고리 하나에만 쓸 수 있는 15분짜리 토큰(`sff_upl_...`)과 검증·변환·제출 URL을 발급합니다. 로컬 `.glb`/`.blend` 파일을 채팅에 올리지 않고 Build Studio API나 CLI로 직접 보낼 때 사용하며, 로컬 Blender 제작 시 필수 다각도 레퍼런스 확보·실물 3D 지오메트리/라벨 정방향·케이스/메인보드 실부품 가조립 시각 검증 원칙을 함께 안내합니다. 제출할 때는 응답의 `wikiTitle`을 그대로 써야 하며, 토큰은 공개하면 안 됩니다.
- `set_case_finishes`: 게시된 케이스와 부품(시스템 팬, CPU 쿨러, AIO, GPU, RAM, 파워 등) 모델의 공식 멀티 컬러·투톤 색상 팔레트(`finishes`, 선택 `fixed_parts`)를 GLB 재업로드나 백엔드 코드 수정 없이 즉시 설정하거나(`clear=true`로 해제) 갱신합니다. 케이스·부품 GLB의 `mate_primary.extras.finishes`에 직접 선언해 업로드하는 방식도 동일하게 지원합니다.
- AIO 쿨러는 같은 문서에 모델이 둘입니다. 워터블록은 `category="aio"`, 라디에이터와 팬은 `category="aio_rad"`로 따로 생성·등록·업로드하며 서로 덮어쓰지 않습니다. `get_3d_model_info`는 AIO에 `radiatorGlbUrl`, `radiatorActiveRevision`, `radiatorRevisionCount`를 함께 돌려주고, `category="aio_rad"`를 주면 라디에이터의 규격과 버전 이력을 보여 줍니다.

| 계정 | `publish=false` | `publish=true` |
|---|---|---|
| 승인 회원 | 검수 대기열 | 즉시 게시 (Datum v2 검증 통과 필수, FAIL 차단) |
| `pending`(DC 승인 대기) | 웹 업로드만 가능 | 거절 (`approval_pending`) |
| 관리자 | 검수 대기열 | 즉시 게시 |

- `publish=true`일 때 대상 SFFWiki 문서가 없으면, MCP가 사용자 본인의 위키 세션으로 `createonly=1` 최소 초안 문서(`'''제목'''은(는) … == 개요 ==`)를 만든 뒤 게시합니다. 이미 있는 문서는 절대 덮어쓰지 않습니다.
- MCP는 관리자(`STUDIO_ADMIN_TOKEN` 설정 시)에게는 `X-Studio-Admin-Token`, 그 밖의 회원에게는 `X-Studio-Service-Token`(`STUDIO_SERVICE_TOKEN`)과 `X-Studio-On-Behalf-Of: <퍼센트 인코딩된 위키 계정명>`을 보냅니다. Studio는 렌더 작업 소유자(`meta.json`)를 검사하고, 회원 렌더에는 `STUDIO_RENDER_RATE_LIMIT_PER_MIN`(기본 6/분, 계정·IP별)을 적용합니다. 이미 게시된 렌더 작업의 설계(`GET /render/{job_id}`의 `design`)는 기존 모델 수정 참고용으로 누구나 읽을 수 있습니다.

- 제목은 Studio와 같은 규칙으로 검사합니다. 대문, 후기 문서(`…/후기/…`), 일반 문서가 아닌 이름공간, 제어 문자와 `#[]{}<>|`는 `invalid_page_title`이며, 일반 제목의 콜론은 허용합니다.
- 렌더링에 성공했지만 등록에 실패하면 `job_id`·검수 시트·`validation`을 그대로 돌려주고 `submission_error`를 붙입니다. 다시 렌더링하지 말고 원인을 고친 뒤 `register_3d_model(job_id=...)`로 등록합니다.
- `publish=true`여도 다른 회원의 모델을 교체하는 경우 등은 `status: pending`, `published: false`로 검수 대기열에 들어갑니다. `status: approved`만 실제 게시입니다.
- 첨부한 프리뷰가 PNG·GIF이거나 큰 JPEG·WebP이면 방향을 바로잡고 줄여 256 KiB 이하 WebP로 보냅니다.
- 등록 요청은 최대 120초 기다리고 자동으로 다시 보내지 않습니다. 처리 여부를 알 수 없으면 `studio_outcome_unknown`이며, `get_3d_model_info`로 확인한 뒤에만 다시 시도합니다. 429·503의 대기 시간은 `retry_after_seconds`로 전달합니다.

`STUDIO_API_URL`이 내부 주소이면 `STUDIO_PUBLIC_API_URL`에 사용자가 접속할 공개 주소를 지정합니다. 비워 두면 `STUDIO_API_URL`이 공개 HTTPS 주소일 때만 그대로 쓰고, 아니면 내부 주소 대신 `https://sffwiki.org/build-studio/api/studio`를 안내합니다. Studio 요청은 환경 변수의 프록시와 `.netrc`를 쓰지 않습니다.

MCP의 `STUDIO_API_URL`, `STUDIO_ADMIN_TOKEN`, `STUDIO_SERVICE_TOKEN`을 Studio API와 동일하게 설정합니다. 렌더링·파일 변환 시 Compose의 `render` 프로필(`Dockerfile.renderer`)을 활성화합니다.

## 문서 작성 흐름

1. `search_wiki(query)`로 같은 제품 문서가 있는지 찾습니다. 있으면 새로 만들지 않고 고칩니다.
2. `fetch_source_url`로 조사하고 `get_wiki_template`으로 인포박스 칸을 확인합니다.
3. 대표 사진: `find_page_images(urls, product_name)` → `upload_wiki_image(page_title, image_url, source_page_url)` → 돌려받은 `filename`을 `save_wiki_page(photo_filename=...)`에 넘깁니다. 사용자가 첨부한 사진은 `upload_wiki_image(photo=...)`.
4. `save_wiki_page(page_title, wikitext, summary, photo_filename=..., gallery_filenames=...)`로 바로 게시합니다.

## 커뮤니티 게시글 URL(디시인사이드 등) 기반 작성·후기 추가 흐름

1. `fetch_source_url(url)`로 게시글 본문·메타데이터(`post`)·본문 사진(`images`, 최대 20장)을 자동 추출하고, `search_wiki`로 관련 기존 문서를 찾습니다.
2. 사용자가 URL만 주거나 의도가 모호하면 추출 결과와 사진 개수를 간단히 안내하고 두 가지 선택지를 제안합니다:
   - **새 문서 작성**: 모델이 추천 제목을 제안하며, 사용자가 다른 제목을 지정할 수 있습니다(제품·일반 문서 모두 허용).
   - **기존 문서에 후기 추가**: 모델이 연결할 기존 문서를 추천하며, 사용자가 다른 기존 문서를 지정할 수 있습니다(제품·일반 문서 모두 허용).
   사용자가 처음부터 작업 방식과 제목/대상 문서를 명시했다면 바로 진행합니다.
3. **새 문서 작성**: `upload_wiki_image(page_title, source_page_url=url, extract_from_source_page=true)`로 본문 사진을 일괄 업로드(최대 20장)하고, 반환된 `filename`과 `gallery_filenames`를 `save_wiki_page`에 넘겨 대표 사진과 `== 사진 ==` 갤러리로 게시합니다.
4. **기존 문서에 후기 추가**: 추출된 원문 텍스트를 최대한 그대로 보존해 `submit_review(product_title, review_text=..., source_url=url, extract_source_photos=true, dry_run=false)`로 게시하면 본문 사진(최대 20장, 첫 장 대표 사진 + 나머지 갤러리)과 `== 출처 ==`가 함께 등록되고 대상 문서에 `{{후기 목록}}`이 연결됩니다.

## `save_wiki_page`

| 모드 | 인자 |
|---|---|
| 전문 작성·수정 | `wikitext` (수정이면 `base_revision_id`) |
| 섹션 교체 | `section_title` + `wikitext`(그 섹션 본문). 본문에 하위 제목이 있으면 하위 섹션까지, 없으면 그 제목 바로 아래 본문만 바꿈 |
| 섹션 추가 | `append_section` + `wikitext`. `각주`·`같이 보기`·`외부 링크`·`출처`·`참고 문헌`·`후기` 앞(없으면 끝의 분류 위)에 `== 제목 ==`으로 추가 |
| 사진만 삽입 | `wikitext` 없이 `photo_filename` + `base_revision_id`. 빈 사진 칸을 채우거나, 사진 칸이 없는 틀(`잡템`·`모니터`·`노트북`·`태블릿PC`)은 인포박스 아래 `[[파일:<name>\|섬네일\|<제목>]]`. 기존 사진은 바꾸지 않음 |

서버 검사(모두 저장 전):

- 일반 이름공간(ns 0)만, 후기 하위 문서(`…/후기/…`)는 AI 편집 금지. 넘겨주기 문서는 고치지 않습니다.
- 리비전 원문을 읽지 못하면 빈 문서로 다루지 않고 `incomplete_revision`으로 멈춥니다.
- 새 제품 문서(제품 인포박스가 있는 문서): 공백·대소문자를 무시한 전체 제목이 같거나, 제조사를 뗀 모델명(4자 이상)이 같은 문서가 있으면 `duplicate_page`. 더 짧은 모델명(`Air`, `S1`)이 같거나 비슷한 제목은 `similar_pages` 경고. 제목 색인을 끝까지 읽지 못하면 막지 않고 `duplicate_check_incomplete` 경고. 제품 인포박스가 없는 일반 문서는 같은 제목만 막습니다.
- 기존 문서: `base_revision_id` 필수. 최신 리비전과 다르면 `edit_conflict`(같은 계정의 자기 충돌 포함). `update_page`가 저장 직전에 리비전을 다시 비교합니다.
- 인포박스 자동 정규화 및 `정규화 사양` 유지: 제품 인포박스가 있는 문서의 `full` 저장 시 서버가 표준 표기·칸 순서를 자동 정리하고(`infobox_auto_formatted`), 보이는 값을 파싱해 최신 `display_hash`가 일치하는 `정규화 사양`을 생성·갱신합니다(`photo_only`로 `|사진=`이 추가된 경우에도 갱신). 수정 시 기존 `product_id`·`aliases`·`sources`·`SKU 사양`을 유지합니다. 파싱하지 못한 값은 저장을 막지 않고 기대 형식 예시를 담은 `infobox_format_hint` 경고로 반환합니다. 섹션 편집(`section_title`, `append_section`)에서는 인포박스를 건드리지 않습니다. 모델이 직접 쓴 숨은 칸은 무시하고 `hidden_params_ignored` 경고를 남깁니다.
- 기존 콘텐츠 보호: 사라진 섹션·`<ref>`·분류·파일, 버전별 인포박스 삭제는 `validation_failed`. 사용자가 삭제를 요청했을 때만 `allow_section_delete=true`. `{{후기 목록}}`은 지울 수 없습니다.
- 원자료 지시문(`injected_instruction`)은 차단, TemplateData에 없는 칸은 `unknown_params` 경고, 인포박스 `|이름=`에 제조사가 빠진 같은 모델은 제목으로 자동 정규화(`infobox_name_normalized` 경고).
- `photo_filename`과 새로 넣은 파일 참조는 위키에 실제 파일이 있어야 합니다(`photo_not_found`, `file_not_found`).

결과: `{saved, published, page_title, page_id, revision_id, url, mode, created, changes: {changed_infobox_fields, sections_added, sections_changed, char_delta}, warnings, similar_pages?, hidden_params_preserved?, photo?}`. `dry_run=true`는 저장하지 않고 같은 검사 결과와 `wikitext`(숨은 칸 제외)를 돌려줍니다. 거절은 `saved=false`, `error_code`, `message`입니다.

멱등 복구: 응답이 유실되거나 `articleexists`가 나면 최신 리비전을 다시 읽어, 작성자가 연결 계정이고 내용 해시가 같으면 `saved=true, already_applied=true`로 돌려줍니다. 같은 인자로 다시 호출한 작성·수정도 같은 방식으로 한 번만 저장됩니다. 확인할 수 없으면 `outcome_unknown`이며, `get_wiki_page`로 읽은 뒤에만 다시 시도합니다.

## 사진

`find_page_images`는 페이지를 병렬로 읽고 전체 약 20초 안에 끝난 결과만 돌려줍니다(`partial=true`, `failures: [{url, reason}]`). 리사이즈 사본(`-300x200`, `?w=`)은 하나로 묶고, 모든 후보의 이미지 바이트를 업로드와 같은 기준으로 검사합니다. 제조사·프레스·Wikimedia Commons 출처(`source_type=official_or_commons`)가 앞에 오고, 리뷰·쇼핑몰 이미지(`review_or_third_party`)에는 안내 `note`가 붙습니다.

사이트가 접근을 거부하면(403 등) 서버는 거부한 사이트(리다이렉트된 경우 최종 주소)를 `Referer`로 넣어 한 번만 다시 요청합니다. Cloudflare 같은 봇 차단·CAPTCHA 화면은 HTTP 상태 코드와 관계없이(200 포함) 차단으로 처리하며, 재시도하거나 우회하지 않습니다. 그래도 막히면 `fetch_source_url`(`error_type=remote_block`), `find_page_images`, `upload_wiki_image` 결과에 `fallback: {reason, blocked_hosts, blocked_urls, retry_same_url: false, message, options}`가 붙습니다. `reason`은 `access_denied` 또는 `bot_challenge`이고, `options`는 공식 매뉴얼 PDF(`official_manual_pdf`) → 다른 공개 출처(`alternate_source`) → 사용자 직접 첨부(`user_attachment`, `upload_wiki_image(photo=...)`) 순서입니다.

`upload_wiki_image`는 `image_url`(외부 이미지 1장), `image_urls`(외부 이미지 여러 장), `photo`(채팅 첨부), `extract_from_source_page=true`(`source_page_url` 페이지의 본문 이미지 추출) 네 가지 방식 중 하나만 받습니다. ChatGPT 첨부 주소(`oaiusercontent.com`, `files.openai.com`)를 `image_url`로 주면 `use_photo_parameter`입니다. 외부 URL은 SSRF 방어와 바이트 검증(손상·자리표시자·투명 이미지는 거부, 저해상도는 허용)을 거칩니다. 파일명에는 내용 해시가 들어가 다른 이미지와 겹치지 않고, 같은 이름이 있으면 다른 이름으로 다시 올리며, 같은 내용의 파일은 다시 올리지 않고 재사용합니다. `File:` 문서에 원본 출처·이미지 URL·SHA-256을 기록하고 `imageinfo`로 다시 확인합니다. `status=verified`가 성공입니다.

## 롤백과 Stage 2

0.40의 32개 도구 모듈은 Stage 1에서 지우지 않았습니다. `register_legacy_tools`가 그대로 남아 있어 롤백은 `tools/__init__.py`의 등록 한 곳이며, 그 내부 동작 테스트는 `tests/support/legacy_mcp.py`의 테스트 전용 서버로 계속 돕니다. Stage 2에서 레거시 모듈과 함께 정리합니다.

## 운영 명령

아래 명령은 서버의 로컬 운영 환경에서 실행합니다. 파일 입력은 JSON입니다. 문서 게시나 이미지 업로드는 수행하지 않습니다.

```sh
cd backend
.venv/bin/python -m app.cli.product_operations normalize-record record.json
.venv/bin/python -m app.cli.product_operations inspect-infobox page-snapshot.json
.venv/bin/python -m app.cli.product_operations product-history \
  --owner ACCOUNT --account-id ACCOUNT_ID --wiki-id WIKI_ID --user-id USER_ID \
  --product-id PRODUCT_ID
```

틀 이전 입력은 `page_title`, `wikitext`, `revision_id`를 가진 저장된 문서 스냅샷입니다. 이력은 `--product-id` 또는 `--wiki-title`로 조회합니다. 저장된 게시 이력은 현재 위키 본문이 같다는 증거가 아닙니다.

## 계약 갱신

의도한 계약 변경 후 저장소 루트에서 backend 가상 환경으로 실행합니다.

```sh
backend/.venv/bin/python scripts/regenerate-mcp-contracts.py
backend/.venv/bin/python scripts/regenerate-mcp-contracts.py --check
```

배포 후 클라이언트의 연결 메타데이터를 새로 읽고 새 대화에서 확인합니다. 서버의 계약 해시, 실제 호스트 도구 목록, 호출 probe가 일치해야 합니다. 이전 이름은 별칭으로 다시 노출하지 않습니다.
