> 현재 승인된 수집 실행은 신규·기존 문서 자동 게시, 다양한 출처, 기본 대표사진 수집을 사용한다. 현재 계약은 2026-10-24.1이며 [Codex 수집 실행 안내](codex-collection-runner.md)를 따른다. 아래 과거 실행 기록은 당시 계약의 변경 이력이다.

# 단일 제품 자동 작성·수정 계약과 변경 기록

MCP 서버 0.9.0, Product Schema 2026-10-21.2 / Editorial Policy 2026-10-21.1.

현재 권장 흐름은 `prepare_product` → 공식 자료 조사·작성 → `submit_product(mode="publish"|"draft")`다.
계정·계약·중복 문서·기존 상태를 묶어 조회하고, 서버가 저장·Preview·검증·요청한 게시·Work 완료와
상태/임대 갱신을 처리한다. 통합 게시에서는 호스트의 실행 확인을 사용하며 추가 서버 승인을 요구하지
않는다. 아래 분리 도구 계약은 기존 클라이언트용이다. [Work 계약](../archive/work-automation/docs/work-automation.md)(보관)을 참고한다.

비공개 초안 조회·승인·게시 복구 계약은 [draft-publication.md](draft-publication.md)를 참고한다. `draft_reported`는 게시 성공이 아니다.
배포 후 `get_profile.server_version`, `build_commit`, `tool_contract_hash`로 실제 프로세스를 확인한다.

## 현재 자동화 계약

- 지원 범주는 case, motherboard, cpu_cooler, fan, psu, gpu, cpu, ram, ssd, accessory이다. 새 범주는 기존 위키의 CPU, DRAM, SSD, 잡템 틀에 매핑한다. 별도 웹 입력 폼을 만들 필요는 없다.
- 같은 모델의 여러 하드웨어 버전은 제조사·전체 모델명의 한 문서에 작성한다. 공통 사실만 루트 fields에 쓰며, `revisions:[{name, hardware_revision, variant, fields, configurations}]`에 버전별 사실을 넣는다. sources는 공용 목록이지만 applies_to와 참조 source_ids는 각 버전에 맞아야 한다. 본문은 각 name을 버전 문단 제목으로 사용한다.
- 같은 버전·조건의 공식 수치가 충돌하면 `source_conflicts:[{field,source_ids,details}]`에 기록한다. 정규화·저장·게시 검증에서 차단한다. 여러 버전의 서로 다른 수치는 충돌이 아니라 버전별 사실이다.
- `PLUGIN_AUTOMATION_EDIT_ACCOUNTS`에 운영자가 허용한 실제 account_id만 기존 제품 문서를 전체 재작성·자동 게시한다. 제목으로 대응되는 제품의 기존 본문에 모델·사양 오류가 있으면 공식 자료로 교체한다. 신규 페이지에는 적용하지 않는다.
- `get_single_product_workflow.automation_policy`가 실제 계정의 모드를 반환한다. 허용된 기존 문서는 Record → edit Draft → Preview/complete → publish 순으로 실행한다. 게시 직전에 내용·Record hash, 현재 revision, 공식 사양 충돌과 권한을 다시 확인하며 실제 revision이 있어야 published이다.
- Mac 장부는 published 결과에 실제 양수 `revision_id`를 요구한다. 과거 장부는 그대로 읽고, 기존 검토 항목을 자동으로 다시 대기시키지는 않는다.

## 확인된 원인과 수정

- 검색: 최대 8개의 후보에서 조기 중단했고, 토큰 포함률 1을 이름 동등성으로 사용했다. 직접 제목 조회, 본문 네임스페이스 제목 색인(페이지네이션, 5분 캐시, 최대 10,000개), 검색 API 페이지네이션(질의당 최대 200개)을 결합했다. 본문 조회 후보는 최대 100개이며 제한/실패를 숨기지 않는다. 정확한 전체 이름 후보가 부분 이름 후보보다 먼저 선택된다. 인포박스는 첫 제품 틀의 AST를 읽는다.
- Record: category 누락은 예외였고 숫자/출처/목록 객체 및 configuration의 형식 검사에 누락이 있었다. 공통 정의에서 JSON Schema와 예제를 만들고 같은 스키마로 실행 검증한다. 유한 숫자, boolean/integer, 달력 날짜, 단위, 출처의 모델/revision, 중복 source_id, 순환 계산을 검사한다.
- 저장: 무조건 upsert와 매번 새 Draft ID 생성이 원인이었다. 원문 이력, 비교 hash, SQLite 트랜잭션, 재시도 키 및 동일 전체 입력의 Draft 지문을 추가했다. 다른 알려진 모델/revision으로 같은 Record ID를 바꾸는 요청도 거절한다.
- 검토: 모든 초안에 붙던 일반 출처 안내는 `info`로 옮겼다. 문체 warning은 비차단이며 항목별 해명을 요구하지 않는다. 선택적 검토 기록만 `client_reviewed`로 남기고, 없으면 `unverified`다. 서버가 사실을 확인한 것은 아니다.
- 출처: 메뉴 전체 텍스트, 미지원 표 라벨 및 다운로드 URL이 누락됐다. 공통 본문/표/링크 추출과 응답 메타데이터를 추가했다. SSRF/TLS 방어와 403/429 등의 실패 상태를 유지한다.
- runner: 작업 중 추가 사용자 메시지를 인식하지 못했다. 이제 즉시 보류하고 대화 URL을 보존한다. 자동 재전송이나 새 작업 탭 생성으로 복구하지 않는다.

관찰된 A4-H2O/Terra의 **운영 검색 누락 원인**, SG13의 **실제 category 입력 payload**는 확보하지 못했다. 해당 모델과 표기 차이/후보 제한을 재현하는 회귀 테스트는 추가했지만 운영 원인을 확정했다고 주장하지 않는다.

## 변경 위치

| 구현 위치 | 주요 변경 |
|---|---|
| `backend/app/products/search.py`, `match.py`, `normalize.py` | 제목 색인·검색 페이지네이션, 부분 실패 후보 보존, 식별 토큰과 전체 이름 대조 |
| `backend/app/products/contract.py`, `schema.py`, `record.py`, `values.py` | 공통 JSON Schema·예제, 경로별 오류, 목록/configuration/SKU 검증, 조건 보존 |
| `backend/app/products/derivation.py` | 출처 연결 계산과 산술 검증 |
| `backend/app/plugin/store.py`, `migrate_pipeline.py` | 추가 테이블·이력, CAS, 재시도 멱등성, DB 복사본 마이그레이션 |
| `backend/app/plugin/tools.py`, `workflow.py`, `diagnostics.py`, `main.py` | 계정 정체, 복구/완료 도구, 서버·계약 버전 |
| `backend/app/sources/readable.py`, `product.py`, `backend/app/plugin/sources.py` | 본문·표·다운로드 링크·오류 메타데이터, 잘못된 링크 분리 |
| `backend/app/content/patches.py`, `backend/app/plugin/drafts.py` | revision/hash 기반 본문 patch, 구조화 diff |
| `backend/app/policy/validate.py`, `editorial.py` | 공통 내용 손실 검사와 비차단 문체 경고; SFF 판정 제거 |
| `archive/work-automation/mac-chat-runner/SEED_PROMPT.md`, `runner.py`, `extension/content.js`, `extension/background.js` | 단일 제품 계약 지시문과 사용자 개입 시 URL 보존·정지 |

## 최초 파이프라인 구현 검사 결과 (Editorial Policy 2026-10-12.1)

Python 3.11.16 격리 환경에서 실행했다. 재현 가능한 기존 정규화 결함은 테스트를 먼저 추가하여 **18개 실패**를 확인한 뒤 수정했다. 마지막 검색 제한·잘못된 HTML 링크 보강도 실패 테스트를 먼저 확인했다.

| 검사 | 결과 |
|---|---|
| 전체 backend `pytest -q` | **503 passed** |
| runner Python `pytest -q tests/test_runner.py` | **22 passed** |
| runner JavaScript `node --test archive/work-automation/mac-chat-runner/tests/*.test.cjs` | **25 passed** |
| `ruff check backend`, `ruff format --check backend` | 통과 |
| `git diff --check` | 통과 |
| 기존 36개 MCP 도구의 이름·인자·타입·필수 여부 비교 | 기존 계약 유지, 새 도구 3개 추가 |
| 범주별 JSON 예제 | JSON Schema와 실제 normalizer 모두 통과 |
| 복사본 마이그레이션 | 원본 파일·Record 원문·Draft ID/본문 보존, 중복 Draft 병합 없음, 다른 소유자/모호한 제목 자동 연결 없음 |
| seed 원장/Excel | 원장 정지 상태, Excel SHA-256 일치 |

backend에는 Starlette/AnyIO의 기존 deprecation 경고 1건이 있다. runner의 로컬 HTTP 인증 테스트는 샌드박스가 loopback 바인딩을 차단하여, 승인된 실행 환경에서 127.0.0.1 임시 포트로 실행했다.

새 회귀 파일은 `backend/tests/test_record_contract.py`, `test_product_search_contract.py`, `test_pipeline_storage.py`, `test_profile_identity.py`, `test_source_readable.py`, `test_patch_workflow.py`다. 기존 정책/스키마 테스트와 runner의 중단·탭 생명주기 테스트도 함께 검사했다. 운영 MediaWiki나 제조사 서버를 수정하는 테스트는 실행하지 않았다.

## API 변경과 기본 순서

기존 도구 이름·기본 입력 및 응답 키를 유지한다. 아래 인자는 추가 사항이다.

| 도구 | 계약 |
|---|---|
| `get_profile` | 실제 `user_id`, `wiki_id`, `account_id`, `tool_contract_hash` 추가. 연결 별칭이 서버에 전달되지 않으면 `connection_alias=null`. 토큰/쿠키를 반환하지 않음 |
| `find_matching_product_page` | 선택적 `aliases`. `search_complete`, `match_status`, `match_reason`, `search_errors`, `limited`, `candidate_count`. 제목이 대응되고 계정에 자동 수정 권한이 있으면 `auto_edit_allowed=true`; 기존 본문 오류는 `body_identity_conflict`로 알림 |
| `get_product_schema` | 기존 categories/fields 유지. 각 범주에 유효한 `json_schema`, 실행 validator와 일치하는 `example` 추가 |
| `normalize_product_record` | `normalized_record` 추가. errors에 `path`, `expected`, 필요시 `actual`. unsupported 사실은 원래 구조로 보존 |
| `check_product_record` | 원문 `record`, `record_hash`, 이력, `current_wiki_revision_id`. `proposed_record`를 주면 검증과 diff 반환 |
| `save_product_record` | `expected_record_hash`, `idempotency_key`, `expected_wiki_revision_id`. 새 Record는 hash 불필요. 동일 내용은 no-op. 변경은 비교한 hash가 필요 |
| `save_wiki_draft` | `product_id`, `record_hash`, `idempotency_key`, `patches`. linked Draft의 틀/제품 이름도 Record와 대조. 성공에 `saved=true`, 재사용에 `already=true` |
| `get_product_draft_status` | `product_id` 또는 `wiki_title`로 소유자 범위에서 Record/Draft/완료 상태와 다음 단계 조회 |
| `get_single_product_workflow` | 범주별 계정·정책·스키마·복구 단계·허용 쓰기 도구 계약을 한 번에 조회 |
| `complete_product_draft` | 현재 Record/Draft hash를 확인하고 Preview 실행·완료 결과 기록과 활성 Work 상태 갱신. 위키는 수정하지 않음 |

1. `get_single_product_workflow(category)`를 읽는다. 서버 Work ID와 seed ID를 구분한다.
2. 검색 후보 본문과 공식 모델 자료를 읽고 정체를 확인한 뒤 다시 검색한다. incomplete는 no-match가 아니다.
3. `get_product_draft_status(product_id)`로 저장된 단계를 확인한다. Record가 이미 있으면 비교하고 재사용한다.
4. 스키마의 최상위 identity, fields/items/axes, sources를 사용해 `save_product_record`한다. saved/record_hash를 확인한다.
5. `save_wiki_draft`에 실제 product_id/record_hash를 연결한다. 자동 수정이 허용된 기존 문서는 최신 base_revision_id와 전체 수정본을 사용한다. 일반 편집은 문단 patch로 기존 내용을 보존한다.
6. `complete_product_draft`에 실제 draft/content hash를 전달한다. source_review는 선택이다. 이 응답의 outcome이 실제 완료 보고 기준이다.
7. 허용된 계정의 기존 문서 edit는 `publish_wiki_draft`를 호출하고 실제 revision을 확인한다. 신규 문서는 비공개 초안으로 남긴다.

```json
{
  "product_id": "cpu_cooler:thermalright:axp90-x53",
  "category": "cpu_cooler",
  "manufacturer": "Thermalright",
  "model": "AXP90-X53",
  "variant": null,
  "hardware_revision": null,
  "model_number": null,
  "aliases": [],
  "fields": {
    "heatsink_height": {"value": 38, "unit": "mm", "source_ids": ["s1"]},
    "fan_thickness": {"value": 15, "unit": "mm", "source_ids": ["s1"]},
    "total_height": {
      "value": 53, "unit": "mm", "source_ids": ["s1"], "value_origin": "calculated",
      "derivation": {"operation": "sum", "inputs": ["/fields/heatsink_height", "/fields/fan_thickness"]}
    }
  },
  "configurations": [],
  "skus": [],
  "sources": [{"source_id": "s1", "url": "https://www.thermalright.com/product/axp90-x53/", "checked_at": "2026-10-12", "locator": "Specifications: heatsink height and fan thickness", "applies_to": {"model": "AXP90-X53", "hardware_revision": null}, "kind": "official", "read_method": "browser", "read_status": "client_reported"}]
}
```

위 예제는 구조와 계산을 설명한다. 이번 코드 수정에서 해당 URL을 다시 읽어 사양을 확인한 것은 아니므로 실제 실행에서 원문과 조건을 대조해야 한다. 53 mm는 계산값이며 제조사 명시값과 구분한다.

목록 필드는 `{"items":[{"value":"AM4"},{"value":"AM5"}],"source_ids":["s1"]}`를 사용한다. SKU는 출처가 있는 `skus:[{sku,color 또는 option,source_ids}]` 목록이며 model_number와 다르다. 치수는 `axes:{W,D,H}`와 mm 단위다. 각 범주의 실제 enum/타입은 반환된 스키마가 기준이다.

## 오류·검토·안전한 재시도

- Record 변경을 hash 없이 보내면 `saved=false`, `record_comparison_required`. 이전 hash이면 `record_version_conflict`. 같은 재시도 키의 다른 입력은 `idempotency_conflict`다. 새 키는 단계별로 사용하고, 응답 유실 시 기존 키/입력을 유지한다.
- 위키 인포박스가 바뀐 Record는 `record_stale`로 거절한다. `get_wiki_page`와 `check_product_record(proposed_record)`로 현재 원문·diff를 대조한 뒤 **Record hash와 실제 expected_wiki_revision_id 둘 다** 지정해야 연결을 갱신할 수 있다. 새 revision에 자동으로 묶지 않는다.
- `saved=true`인 오류 Draft도 비공개로 존재할 수 있다. `validation.ok`, errors와 stale을 따로 확인한다. 저장 성공은 게시 가능성이나 출처 사실 검증을 의미하지 않는다.
- source_review와 reviews는 선택적인 감사 기록이다. SFF 적합성 판정과 필수 검토 설명, 검토 항목별 해명, 재작성 비율 검사를 제거했다. 설명이 없으면 claim_verification=unverified이고 server_source_verified=False다. 핵심 사양의 출처 연결·모델/버전 충돌은 계속 검사한다.
- 근거는 현재 Record/Draft hash와 정책/스키마 버전에 묶인다. 실제 검증 오류나 stale 충돌이 남으면 review다. 환경/저장소 문제는 blocked이며 성공을 추정하지 않는다.
- 기존 문서에 새 사실이 없는 경우 `complete_product_draft(no_changes=true, product_id, record_hash, wiki_revision_id)`를 사용할 수 있다. Draft 인자는 비운다. 연결된 현재 위키 revision과 구조화 사실을 대조하고, 검토 설명 없이도 완료하며 사실 검증 상태는 unverified로 남긴다. 이 경로는 Draft나 위키 수정을 생성하지 않는다.
- `fetch_product_source`를 제품 사양/표/다운로드에 우선 사용하고 `fetch_source_url`은 일반 본문 읽기에 사용한다. 실패한 MCP 읽기는 다른 정상 읽기 경로의 성공으로 덮어쓰지 않는다. read_method/read_status로 구분한다. 매뉴얼 링크를 반환하지만 PDF 본문 parser는 포함하지 않는다.

## 문단 patch와 보존

`get_wiki_page.sections`의 section_id와 body_hash는 읽은 revision에 종속된다.

```json
{"page_title":"정확한 기존 제목","mode":"edit","base_revision_id":42,"patches":[{"section_id":"조회 결과의 ID","expected_body_hash":"조회 결과의 hash","new_body_wikitext":"출처를 보존한 수정 본문"}]}
```

patches와 full_wikitext를 함께 보내지 않는다. patch는 문단 제목/하위 문단을 만들지 않고 선택한 본문만 교체한다. 대상 밖 원문은 그대로 유지한다. 중복 제목·중복 patch·hash/revision 충돌은 거절한다. 대상 안의 기존 인용·분류·파일을 제거하면 validation 오류가 남는다. Preview는 기존 문자열 diff와 구조화된 diff_changes, 잘림 여부를 반환한다.

## 마이그레이션과 배포 확인

SQLite에는 별도의 Record 이력, 재시도 지문, Draft 제품 연결, 완료 결과 테이블을 추가한다. 기존 Record 원문과 Draft ID는 수정하지 않는다. 제목/소유자가 유일하게 대응하는 오래된 Draft에 제품 연결만 추가하며 record_hash는 null로 두어 검증되지 않은 연결을 승인하지 않는다. 중복 Draft를 병합하지 않는다. 오래된 오류 Record도 원문을 읽을 수 있고 legacy_needs_review로 표시한다.

배포 전에 Python 3.11 환경에서 **운영 DB의 복사본**을 검증한다.

```sh
cd backend
python -m app.plugin.migrate_pipeline /path/to/backup.sqlite /path/to/upgraded-copy.sqlite
```

원본은 읽기 전용으로 열고 SQLite backup API로 복사한다. 출력 경로가 이미 있으면 거절한다. Record/Draft 행 수, 이력, PRAGMA integrity_check를 보고한다. 출력 DB를 운영에 적용하는 단계는 별도 운영 검토 사항이다. 배포 후 프로필의 버전/커밋/계약 hash와 새 도구를 확인하고 클라이언트 계약을 새로 읽는다.

AXP90-X53의 중단된 기존 실행은 원장이 needs_review로 보존되어 있다. 이 변경 작업에는 운영 연결의 Record 직접 조회 도구가 제공되지 않아 saved:true 보고를 서버 조회로 재확인하지 못했다. 배포 후 `get_product_draft_status(product_id="cpu_cooler:thermalright:axp90-x53")` 및 `check_product_record`로 확인한 뒤 미완료 단계만 실행한다. 전체 seed는 자동 재개하지 않는다.

## 작성 입력에서 발견 경로 제거 (Editorial Policy 2026-10-12.2)

본문 작성 프롬프트에서 플랫폼 역할 지정, 갤러리명 출처 표기 요구, 커뮤니티 조사 우선순위와 게시글 mentions 기록 지시를 삭제했다. 모델에게 특정 문단을 금지하는 지시를 추가하지 않았다. 해당 문단의 예시를 포함하던 no_platform_sections 규칙도 삭제했다.

- AI 작성 입력의 갤러리명/ID와 주제와 무관한 게시글 제목을 제거했다. 원문 URL은 사실의 각주 근거로 유지한다.
- `read_dcinside_post`는 gallery_name을 반환하지 않는다. `list_product_candidates`는 candidate_key와 needs_review만 반환하며 언급/빌드 횟수·점수·post_status는 작성 클라이언트에 제공하지 않는다. 도구 이름과 입력 인자는 유지한다.
- 후보를 작업 큐에 넣을 때 수집 점수를 detail에 복사하지 않는다. 기존 큐 행도 읽을 때 발견 경로 메타데이터를 작성 입력에서 분리한다. 내부 후보 수집 원장은 변경하지 않는다.
- seed 프롬프트는 제품 ID·범주·제조사·제품명·모델·공식 URL·기존 제목만 전달한다. note, 우선순위, 조사/큐 상태 등의 운영 메모는 로컬 원장에 남으며 작성 입력에 포함하지 않는다.

기존 공개 문서나 비공개 Draft 본문은 이 코드 변경으로 자동 수정하지 않는다. 배포 후 서버 안내문·정책/도구 정의를 다시 읽고, 로컬 runner를 재시작해야 새 작성 입력이 적용된다. 이 후속 변경에서는 Ruff와 diff 검사를 수행했으며 테스트 스위트는 재실행하지 않았다.

메모리 제품군은 [배열·SKU 계약](ram-family-specs.md)을 따른다. `fields.speed_mts`와
`fields.capacity_gb`는 숫자 배열을 가진 사실 객체이며, `skus`에 실제 용량·속도·타이밍을
함께 저장한다. 인포박스 요약은 `/`로 표시하고 `SKU 사양` 메타데이터는 검증된 조합만
전달한다. 기존 단일 `speed`·`capacity` 입력도 유지한다.
