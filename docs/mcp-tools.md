# MCP 도구와 통합 계약

일반 MCP는 32개 도구를 제공합니다. 등록 코드는 `backend/app/mcp_server/tools/__init__.py`, 정확한 입력·설명·annotation 계약은 `backend/tests/fixtures/mcp_*contracts.json`에 있습니다.

| 변경 전 | 현재 인터페이스 |
|---|---|
| `create_wiki_page` | `prepare_document` → `validate_document` → `submit_document` |
| `update_wiki_page` | `set_representative_image(page_title, base_revision_id, filename, template_name)` |
| `get_wiki_product` | `get_wiki_page(include_product=true, category="cpu")` |
| `extract_product_for_template` | `fetch_product_source(template_name="CPU")`의 `template_mapping` |
| `review_image_candidate_rights` | `register_external_image(candidate_id=..., rights_evidence={...})` |
| `get_photo_backfill` | `list_image_jobs(view="backfill")` |
| `normalize_product_record`, `get_product_draft_status`, `dry_run_infobox_migration` | 아래 운영 CLI |

현재 조회는 원문을 유지합니다. 제품 정보는 선택적 `product` 필드, 추출 실패는 `product_error`로 반환합니다. 제품 분류를 생략하면 인포박스에서 추론합니다. 출처 추출값은 기존 최상위 필드에 남고 틀 매핑 제안은 `template_mapping`에만 들어갑니다.

`validate_document`는 제품 인포박스의 칸 순서, `|이름=값` 한 줄 형식, 빈 칸 제거를 직접 정합니다. 반환된 `wikitext`를 그대로 `candidate_hash`와 함께 `submit_document`에 넘깁니다. 결과의 `coverage`는 아직 비어 있는 적용 가능한 핵심(`core`)·권장(`recommended`) 칸을 칸 이름으로 알려 줍니다. 게시 후 감사가 보고할 칸과 같으며, 제출을 막지 않습니다. 제품에 해당할 수 없는 칸(공랭 쿨러의 라디에이터, SATA SSD의 프로토콜 등)은 목록에 나오지 않습니다. 웹 출처의 `locator`와 문단별 본문 근거 연결은 권장 사항이며 비었거나 누락돼도 경고(`source_locator_recommended`, `body_evidence_recommended`)만 남기고 게시를 막지 않습니다.

## 출처 검증

`fetch_source_url`과 `fetch_product_source`는 서버가 읽은 내용을 스냅샷으로 저장하고 `snapshot_id`를 돌려줍니다. 스냅샷에는 요청·최종·canonical URL, 수집 시각, HTTP 상태, 수집 방법, 콘텐츠 해시, 잘림 여부와, 도구가 돌려준 본문·표·추출 사양의 텍스트가 들어갑니다. 실패한 수집도 저장하므로 접근하지 못한 출처를 읽은 출처로 다루지 않습니다. 봇 차단 페이지(Incapsula, Cloudflare 등)는 HTTP 200이어도 `success=false`, `error_type=remote_block`으로 돌려줍니다. 스냅샷은 30일 동안 서버에만 보관하고 게시하지 않습니다.

`validate_document`는 웹 출처마다 `sources[].snapshot_id`의 스냅샷(없으면 같은 URL의 가장 최근 스냅샷)과 비교해 `verification.sources`에 수준과 이유를 적습니다. 검사는 결정론적이며 게시를 막지 않습니다.

| 수준 | 뜻 |
|---|---|
| `server_verified` | 서버가 읽은 페이지에 인용한 숫자가 단위까지 모두 있고(`2 TB`는 `M.2`의 2로 맞출 수 없음), 의미 있는 단어가 둘 이상이며 그 80% 이상이 페이지에 있고(한국어는 두 글자 단어도 세고 조사는 뗌), 페이지가 모델명(출처가 리비전으로 한정되면 그 리비전, `A`·`2` 같은 짧은 이름은 Rev·Version 같은 말 뒤에서만)을 언급하고, 인용이 그 출처가 근거인 인포박스 칸의 숫자를 단위와 함께 담고 있음 |
| `unverified` | 서버가 읽었지만 위 조건 중 하나가 맞지 않거나(`reasons`에 이유), 페이지가 없음(404) |
| `client_reported` | 서버가 이 URL을 읽은 적이 없거나, 차단·시간 초과로 읽지 못함. 클라이언트가 브라우저로 읽은 출처는 계속 쓸 수 있지만 서버 확인과 같은 수준으로 표시하지 않음 |
| `conflicting` | 선언한 출처 충돌에 포함된 출처 |
| `not_checked` | 사용자 제공 자료·사용자 결정·위키 문서 |

칸 비교 규칙: 칸은 `validate_document`가 돌려주는 표준 표기로 비교합니다. 단위가 있는 숫자는 단위까지 같아야 하며, 위키가 쓰는 정확한 환산(GB↔TB, MB/s↔GB/s, MHz↔GHz, mm↔cm, g↔kg)만 같은 값으로 봅니다. 속도와 크기는 다른 단위입니다(MB/s ≠ MB, MBps는 MB/s, Mbps는 비트). TBW는 인용에 TBW·Endurance·내구성이 있을 때만 TB로 쓴 값과 맞습니다. `1000 / 2000 GB`처럼 단위를 끝에 한 번 쓴 목록은 각 값에 그 단위가 붙지만, `M.2 / 4 TB`의 2처럼 글자에 붙은 숫자에는 붙지 않습니다. 단위가 없는 숫자(M.2, PCIe 4.0, DDR5, 8 코어)는 붙어 쓰인 낱말과 함께 인용에 있어야 합니다. 날짜 칸은 인용에 날짜로 쓰여 있어야 합니다(2023-05-30, May 30, 2023, 30 May 2023, 2023년 5월 30일). `infobox:<칸>@<버전>`은 그 버전의 인포박스만, `@` 없는 칸은 모든 인포박스를 각각 비교하며, 어느 인포박스에도 없는 `@<버전>`은 불일치입니다. 숫자 없이 영어 낱말인 칸(NVMe, Phison E26)은 그 낱말이 인용에 있어야 합니다. 그 밖에 숫자가 없는 칸(`예`, 한국어 이름)은 출처 언어가 달라 비교하지 않고 `rows_not_compared`에 적습니다. 인용에는 의미 있는 낱말이 둘 이상, 또는 단위가 붙은 숫자 옆에 하나 이상 있어야 합니다.

스냅샷 찾기: `snapshot_id`가 없거나 맞지 않으면 마지막 검증이 쓴 스냅샷, 그것도 없으면 요청 URL이나 최종 URL이 같은 읽기 중 가장 최근에 성공한 것(없으면 가장 최근 실패)을 씁니다. canonical URL은 여러 SKU 페이지가 공유하는 경우가 많아 쓰지 않습니다. `submit_document`는 마지막 검증이 쓴 스냅샷을 다시 써서 검증과 같은 결과를 냅니다. 요청·최종 URL에 서명·토큰(`X-Amz-Signature`, `sig`, `token` 등)이 든 읽기는 저장하지 않습니다. 봇 차단 스크립트가 있어도 페이지 본문이 있으면 정상 읽기로 봅니다.

`server_verified`는 인용이 실제로 그 페이지에 있다는 뜻이지 그 사실이 이 제품에 맞다는 뜻은 아닙니다. 형식 검증은 `verification.format`, 출처 접근과 인용 일치는 `verification.sources`의 `reasons`와 `checks`(`evidence_terms`, `missing_numbers`, `model_named`, `revision_named`, `rows`)로 따로 봅니다. `verification.claims`는 웹 출처가 모두 확인되면 `server_verified`, 일부면 `partly_verified`, 그 밖에는 `unverified`입니다. 게시되는 정규화 사양의 출처마다 `verification: {level, snapshot_id}`가 남으므로 RAG에서 출처의 확인 수준을 알 수 있습니다. 예전에 게시한 출처에는 이 값이 없습니다.

`get_category_statistics(recent_days=7)`은 카테고리마다 제품 문서 수, 최근 `recent_days`일(1~90) 동안 새로 만든 문서와 수정한 문서 수, 마지막 생성·수정 시각을 돌려줍니다. 제품 문서는 그 카테고리 인포박스 틀을 쓰는 본 이름공간 문서이며 넘겨주기와 후기 하위 문서는 빼고 셉니다. 문서 본문은 읽지 않고 틀 사용 목록과 문서 생성 기록만 읽으며, 결과는 최대 5분 동안 재사용합니다(`as_of`). 생성 기록에 없는 문서(가져오기·이동)는 `created_at_unknown`으로 따로 셉니다.

`search_wiki_pages`에 `query`와 `limit`만 주면 예전처럼 모든 문서 제목을 검색합니다. `category`, `manufacturer`, `created_from`/`created_to`, `updated_from`/`updated_to`, `sort`(`title`·`created_at`·`updated_at`), `descending`, `cursor` 중 하나라도 주면 제품 문서만 찾고 `results`(제목·카테고리·`created_at` 최초 생성·`updated_at` 마지막 수정), `total`, `next_cursor`, `complete`를 함께 돌려줍니다. 제조사는 제목 앞부분(`<제조사> <모델>`)과 대소문자·공백을 무시하고 맞춥니다. 날짜는 `YYYY-MM-DD`(끝 날짜는 그날 전체 포함) 또는 ISO 8601 UTC 시각입니다. 다음 쪽은 같은 조건에 `next_cursor`를 그대로 넘기며, 조건이 다른 cursor는 `invalid_cursor`입니다. 생성 시각을 모르는 문서는 생성일 조건에 맞지 않고 생성일 정렬에서 맨 뒤에 옵니다.

`prepare_document`는 정책과 제품 스키마를 함께 반환합니다. 작성 중에는 이를 사용하고, 독립적인 검토나 조회에만 `get_editorial_policy`와 `get_product_schema`를 호출합니다.

여러 문서를 쓸 때는 첫 문서 다음부터 `prepare_document(compact=true)`를 씁니다. 편집 정책(`policy_version`만 남김)과 Product Record의 JSON Schema를 빼고, 그 카테고리의 `fields`·`configurations`·`infobox_research`만 돌려주므로 응답이 4분의 1 이하로 줄어듭니다(case 약 8만 자 → 약 6천 자). `policy_version`이 바뀌면 `get_editorial_policy`, 전체 스키마가 필요하면 `get_product_schema(category)`를 부릅니다. `get_product_schema(category, include_json_schema=false)`도 JSON Schema만 뺍니다. `validate_document(compact=true)`는 미리보기 HTML(`rendered_html`, `diff_html`)과 전체 diff를 빼고 `diff_summary`(바뀐 줄 수)를 줍니다. 오류·질문·경고·`coverage`·`render_check`·`removed_sections`·해시와 제출할 `wikitext`는 그대로입니다.

`get_document_run`은 문서마다 마지막 `validate_document` 결과의 요약(`last_validation`: 준비 여부, 남은 오류 코드와 칸, 열린 질문 수, 경고 코드, 확인 시각)과 그때 비어 있던 적용 가능한 핵심·권장 칸(`missing`)을 함께 돌려줍니다. 검증한 적이 없으면 둘 다 `null`입니다. 요약은 준비 기록과 따로 `document_validations` 표에 저장하며 문서 본문은 저장하지 않습니다. `missing`은 비어 있는 칸일 뿐 조사 여부를 뜻하지 않습니다.

`submit_review`는 사용자가 준 후기 본문·첨부 사진·출처 URL로 `제품/후기/<연결 계정>` 문서를 새로 만듭니다(같은 사람이 다시 쓰면 `<계정> 2`). 작성자는 연결 계정으로 고정되고 그 계정으로 저장됩니다. 사용자가 올려 달라고 하면 한 번에 저장하며(`dry_run=false`가 기본값), 미리보기는 사용자가 원할 때만 `dry_run=true`로 봅니다. 본문은 사용자가 쓴 글을 그대로 두고 제목 문단을 덧붙이지 않습니다. 사진은 없어도 되며, 첫 사진은 대표 사진이 되고 두 번째부터 `== 사진 ==` 갤러리에 들어갑니다. 저장 후 AI는 후기 문서를 고치거나 옮기지 않습니다. `delete_wiki_page`는 연결한 계정이 처음 만든 후기만 지울 수 있고(위키 삭제 권한 필요), 후기의 미리 확인(dry run)은 그 문서의 사진을 `files`로 보여 줍니다. 연결 계정이 올렸고 다른 문서에서 쓰지 않는 사진만 함께 지울 수 있으며, 사용자에게 물어 동의한 사진의 `file_page_id`를 `delete_file_ids`로 넘기면 그 사진만 문서 다음에 지웁니다. 거절은 `ok=false`, `error_code`, `message`로 돌려줍니다. 출처 URL은 `== 출처 ==` 문단에 남고 출처에 대한 책임은 사용자에게 있습니다. 출처 페이지의 이미지는 올리지 않고 첨부 사진만 올립니다. 제품 문서에 `{{후기 목록}}`이 없으면 끝에 `== 후기 ==` 문단을 붙입니다.

한 모델에 출처가 명시한 하드웨어 리비전이 여럿이면 문서 하나에 리비전마다 `버전`을 붙인 인포박스를 하나씩 씁니다(같은 `이름`·`제조사`, 모든 인포박스에 그 리비전의 사양 전부). `validate_document`는 모든 리비전에 같은 사양을 공통으로 한 번만, 나머지는 그 리비전에만 저장하고, `sources[].targets`의 `infobox:<칸>@<버전>`은 그 리비전의 인포박스에만 근거를 연결합니다. 인포박스를 고치지 않은 편집은 기존 Record를 그대로 두고 새로 붙인 칸 근거는 그 칸에만 연결하지만, 인포박스를 하나라도 고치면 모든 칸을 다시 읽으므로 칸마다 근거를 다시 붙여야 합니다(빠진 칸은 `missing_source`가 붙일 대상 `infobox:<칸>@<버전>`을 알려 줍니다). `get_wiki_page(include_product=true)`는 모든 인포박스를 읽어 `infoboxes`와 `revision_views`를 돌려주고, `find_matching_product_pages`는 페이지의 `revisions`(각 `revision_id`, 페이지를 읽을 때와 같은 값)를 보여 주며 리비전 이름이 든 질의를 그 페이지에 연결합니다. 서로 다른 제품의 인포박스는 계속 `ambiguous_product_infobox` 질문입니다. 자세한 규칙은 [infoboxes.md](infoboxes.md#hardware-revisions)에 있습니다.

이미지 탐색(`acquire_representative_image`)과 URL 등록(`register_external_image`)은 같은 후보 저장소와 `candidate_id`를 사용합니다. `acquire_representative_image`는 업로드하지 않으며, 바이트 검증을 통과한 제조사 공식 제품 페이지·프레스·유통사·리뷰 이미지(`product_source`)나 사용자가 제공·승인한 URL(`user_approved`)은 `upload_image_candidate`로 바로 업로드할 수 있습니다(다른 제품으로 명시 거부된 이미지와 관리자 거부/취소 이미지는 차단). 업로드 시 `File:` 설명 페이지에 원본 출처 URL과 해시를 기록하며, `preparation_id` 또는 `acquisition_job_id`로 연결된 문서의 다음 `validate_document`에 대표 사진이 자동 반영됩니다. 사용자가 ChatGPT 대화에 직접 첨부한 사진은 `upload_user_image`로 바로 업로드하고 문서에 연결할 수 있습니다. 기존 파일은 `check_wiki_file`로 확인합니다.

권리 보완은 후보의 계정·위키·이미지 URL·제품을 바꾸지 않습니다. `rights_evidence`는 rights_holder, reuse_basis, reuse_basis_type, license_name, license_url, attribution_text만 받습니다. 선택적 elicitation이 불가능하면 같은 인자로 대화에서 받은 근거를 전달합니다. 사용자 답은 업로드 승인이나 권리 검증 결과가 아닙니다.

`list_image_jobs(view="backfill")`은 현재 작업과 구형 보완 큐를 합친 뒤 필터·페이지 처리를 수행합니다. 계정·위키가 확인되지 않은 구형 자료는 `migration_review`로 유지합니다. 목록/상세, 문서 준비/검증/제출, 실행 상태/제출 영수증, 검색/제품 일치 판정은 각각 유지합니다.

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
