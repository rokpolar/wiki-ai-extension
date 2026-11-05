> 현재 승인된 수집 실행은 신규·기존 문서 자동 게시, 다양한 출처, 기본 대표사진 수집을 사용한다. 현재 계약은 2026-10-24.1이며 [Codex 수집 실행 안내](codex-collection-runner.md)를 따른다. 아래 과거 실행 기록은 당시 계약의 변경 이력이다.

# ChatGPT Work 문서 자동화

서버 `0.9.2`, Work 계약 `2026-10-22.1`, Product Schema `2026-10-22.2`.
Work는 조사·작성을 맡고 서버는 저장·Preview·검증·게시·큐 상태를 처리한다.
서버는 모델을 호출하거나 ChatGPT 화면을 조작하지 않는다.

## 두 번의 관리 호출

1. `prepare_product(category, manufacturer, model, run_key)`로 계정·계약·중복 문서·
   현재 위키 본문/revision·저장된 체크포인트를 한 번에 받는다. 지정한 제품만 배정한다.
   정책은 run_key당 한 번, 스키마는 카테고리당 한 번 반환한다.
2. 카테고리 스키마의 `infobox_research.targets`를 따라 사양을 조사하고 본문을 쓴 뒤 `submit_product(preparation_id, mode,
   idempotency_key, record, body_wikitext)`로 제출한다.
   서버가 Record 저장 → Draft 연결 → Preview·검증 → 요청한 게시 → Work 완료를 수행한다.
   저장 후 sourced/drafted/validated 갱신과 저장 전 임대 확인·갱신도 서버가 담당한다.

“작성해서 올려”는 `mode="publish"`, “초안만”이나 게시 지시가 없으면 `mode="draft"`다.
통합 제출에서는 호스트의 도구 실행 확인 외에 서버 사전승인·반복 승인을 추가하지 않는다.
실제 위키 권한과 제목·Record/Draft hash·출처·공식 사양 충돌·리비전 검사는 유지한다.
기존 publish_wiki_draft의 개별 문서 승인과 자동 수정 계정 정책은 호환용으로 남는다.

SFF 적합성 판정은 제거했다. 케이스 부피·산정 방식과 SFF 용도·사용 사례가 없어도 처리한다.
기재한 핵심 사양의 출처와 모델/버전 적용 범위는 검사한다. source_review·reviews는 선택적인
감사 기록이며 별도 검토 설명이나 항목별 해명은 요구하지 않는다. 과거 sff_fit 입력은 무시한다.
설명이 없으면 claim_verification=unverified로 남기고 서버가 사실을 검증했다고 표시하지 않는다.

다른 지원 도구로 공식 페이지를 읽었다면 서버 fetch 실패만으로 차단하지 않는다.
성공한 조회를 client_reported로 남기거나 실패한 출처 행에
`alternate_read={method: browser|mcp, tool: 실제 도구명, evidence: 관찰 근거}`를 넣는다.
서버가 실패 기록을 보존하고 client_reported로 정규화한다.

## 인포박스를 최대한 채우는 조사

정책 `2026-10-22.1`부터 필수 필드뿐 아니라 적용 가능한 모든 인포박스 사양을 조사한다.
준비 응답의 `schema.categories[category].infobox_research.targets`에는 실제 표시 칸과
그 값을 저장할 Record 경로가 함께 나온다. GPU 크기·메모리, 케이스 배치별 호환 공간,
SSD 읽기/쓰기 속도, RAM SKU별 사양처럼 여러 입력을 합치는 칸도 포함한다.

제조사 모델별 사양표 → 매뉴얼·데이터시트 → 지원·보증 문서·출시 발표를 우선 확인한다.
남은 빈 항목은 전체 모델명과 항목명으로 추가 검색하고, 공식 자료에 없는 사실은 해당
모델·버전이 명확한 신뢰할 수 있는 유통사 사양표나 전문 리뷰로 보완한다. 실제 출처 종류와
`source_ids`, 모델·버전 적용 범위를 보존한다. 출시가를 현재 판매가로 대체하지 않으며
지역별 가격·보증과 SKU·배치별 조건을 구분한다. 제출 전에 남은 빈칸을 한 번 대조한다.

조사 목록은 작성 모델의 수집 지침이며 서버가 외부 사이트를 자동 순회하거나 사실을
독립 검증했다는 뜻이 아니다. 같은 실패 조회를 반복하지 않고, 확인되지 않은 값은
`unknown`/빈칸으로 남긴다. 선택 사양 누락만으로 제출을 막거나 별도 해명·추가 승인을
요구하지 않는다. 이름·제조사는 제품 식별값이고 `SKU 사양`은 생성 데이터이므로 별도의
사양 검색 대상에서 제외한다.

## 대표사진을 최대한 확보

사용자가 사진 제외를 요청하지 않으면 각 문서에 대표사진 1장을 최대한 확보해 넣는다.
기존 위키의 검증된 동일 모델 사진을 먼저 확인하고, 제조사 모델 페이지·미디어/프레스 자료와
재사용 가능한 제3자 사진까지 조사한다. 첫 후보의 접근 실패나 권리 미확인만으로 바로
포기하지 않고 다른 적절한 출처를 확인한다. 모델·버전·세부 변형이 맞는 실제 이미지만 쓴다.

[이미지 권리 정책](image-license-policy.md)에 따라 기존 파일은 `check_wiki_file`로 확인하고,
외부 후보는 `register_external_image`와 권리 검증을 거쳐 `upload_image_candidate`로 처리한다.
공식 사이트에 있다는 이유만으로 허가를 추정하지 않는다. 확인된 파일명을 문서 계약의 지원
사진 입력에 연결하고 Preview 및 게시된 문서에서 실제 포함 여부를 확인한다. 이미 적절한
사진이 있는 문서는 교체 요청 없이 바꾸지 않는다. 제품마다 사진 요청이나 포괄적 추가
승인을 반복하지 않으며 실제 호스트 쓰기 권한은 따른다.

적합한 사진이나 사용 근거를 확보하지 못하면 문서는 계속 저장하고, 결과 보고에 사진
미확보 사유를 짧게 남긴다. 이미지 업로드만 성공한 상태를 문서에 사진 추가 완료로 보고하지 않는다.

소켓은 `{items:["AM4","AM5"],source_ids:["s1"]}`, 보증 지역은 null을 허용한다.
TestCPU쿨러 같은 테스트 문서는 중복 후보에서 제외한다. 짧은 문단과 선택 사양 누락은
비차단 경고다. 문단 제목/순서, 인포박스 길이, 작성자 메모 탐지, 관련 문서의 별도 관계
근거, 지정한 버전 문단 누락도 경고만 남긴다. 재작성 비율 검사는 없다. 기존 각주·분류·파일의
실제 삭제는 허용된 전체 재작성 정책 외에는 차단한다. 핵심 출처 누락·모델 식별 실패·공식 동일 조건 사양 충돌·리비전 충돌과
실제 인증/권한/저장/통신 실패에 집중해 차단한다.

## 설치와 첫 실행

API/MCP를 같은 배포본으로 갱신하기 전에 DB를 백업하고 사본으로 마이그레이션을 검증한다.
기존 ID·상태·문서·승인·게시 이력을 보존하고 준비·제출·계약 전달 기록 테이블만 추가한다.
[배포 경계](../README.md#배포-경계)를 따른다. 로컬 수정만으로 운영 서버가 바뀌지는 않는다.

`chatgpt-plugin/`의 두 manifest는 버전 `0.4.2`이고 Codex/Work 공용 `skills/sffwiki-work/`를 포함한다.
실제 플러그인 설치 경로로 갱신한 뒤 ChatGPT 웹 Work에서 SFFWiki를 선택하고 도구 정의를
Refresh한다. 원격 MCP는 `https://sffwiki.org/mcp`다. 로컬 폴더가 자동 설치되지는 않는다.
prepare_product 응답의 workflow.work_contract_version을 확인한다. 별도 사전 조회는 필요 없다.
Codex 연결과 분류별 Excel 실행은 [Codex 자동화 안내](codex-automation.md)를 따른다.

```text
SFFWiki 스킬로 Noctua NH-L12S(cpu_cooler)를 공식 자료로 작성해서 올려줘.
prepare_product로 준비하고 조사·작성 후 submit_product(mode="publish")로 마무리해.
대표사진도 최대한 찾아 추가하고 실제 완료 결과와 Draft ID, 게시된 revision을 알려줘.
예약은 추가하지 마.
```

초안만 원하면 “작성해서 올려줘”를 “초안만 작성해줘”로 바꾼다. 기존 큐를 처리할 때만
work_start_run(max_items=1, run_key=...)으로 하나를 고른 뒤 item_id/run_id를 prepare_product에
전달한다. 명시적 제품 목록은 제품별 prepare_product만으로 처리할 수 있다.

## Excel 또는 기존 Firefox 작업에서 옮기기

원본 Excel·실행 기록은 변경하지 않는다. 기존 Firefox 실행기는 먼저 멈춘다.
중단된 작업의 저장 여부를 확인하고, 전송 중 작업이 없는 기존 장부에서 `pending`만
내보낸다. reported/needs_review/claimed/submitted를 새로 대기시키지 않는다.

```sh
python3 mac-chat-runner/export_work.py \
  --state mac-chat-runner/var/기존-실행-기록.json \
  --output /tmp/work-products.json
```

처음 시작하는 새 목록만 Excel 전체에서 내보낸다.

```sh
python3 mac-chat-runner/export_work.py \
  --seed sffwiki_initial_seed.xlsx --output /tmp/work-products.json
```

두 입력을 함께 지정하면 Excel 해시와 기존 장부를 대조한다. 출력 파일이 이미 있으면
덮어쓰지 않는다. 내보낸 JSON을 Work에 첨부하여 해당 products만 등록하도록 하거나,
동일한 서버 DB를 사용하는 CLI로 등록한다. `--owner`는 연결 별칭이나 account_id가
아닌 `get_profile.username`의 실제 위키 사용자명이다.

```sh
cd backend
python -m app.cli.work_queue import-products --file /tmp/work-products.json --owner 위키사용자명
# 위 명령의 목록·개수를 확인한 뒤 동일 입력에 --apply 추가
python -m app.cli.work_queue import-products --file /tmp/work-products.json --owner 위키사용자명 --apply
```

Compose 배포는 JSON을 plugin 컨테이너에 복사하고 그 컨테이너 안에서 같은 명령을
실행한다. 로컬의 별도 빈 DB에 등록해도 원격 Work에는 보이지 않는다.
재등록은 같은 정규화 제품 키의 기존 ID·상태·시도 횟수를 유지한다. 다른 계정에 이미
등록된 제품은 충돌로 반환하며 일부만 등록하지 않는다. 같은 제품의 별칭이나 기존
canonical Record ID가 달라 자동 연결할 수 없으면 운영자가 먼저 정리한다.

## 중단과 재시도

- 같은 run_key와 제품으로 준비를 재시도하면 같은 preparation_id와 최신 큐 체크포인트를
  받는다. 원래 준비한 위키 revision은 유지한다. 계약 응답 유실 때만 include_contract=true를 쓴다.
- 제출 응답이 끊기면 동일 preparation_id/idempotency_key/입력으로 재시도한다.
  부분 저장과 실제 게시 원장을 재사용한다. 다른 내용에 같은 키를 쓰면 idempotency_conflict다.
  submission_in_progress는 성공이 아니며 같은 요청의 결과를 기다린다.
- 게시 결과가 불확실하면 같은 제출/Draft를 복구한다. 새 키/새 Draft로 우회하지 않는다.
  실제 저장된 양수 revision만 published로 보고한다. 게시 직후 완료 응답이 유실되어도
  확인된 게시 원장을 대조해 Work를 완료할 수 있다.
- 임대가 만료되거나 다른 run으로 재배정되면 이전 실행은 새 저장/게시를 하지 못한다.
  준비 응답의 checkpoint.lease_active를 확인한다. 실제 리비전 충돌을 해소하려면 현재
  item_id/run_id와 새 run_key로 준비해 최신 위키를 비교한다.
- 초안으로 마치면 awaiting_approval로 정착한다. 이름은 기존 큐와의 호환 상태이며
  통합 제출의 추가 승인 요구가 아니다. 나중에 게시 요청이 오면 새 실행에서 준비한 뒤
  mode=publish, draft_id와 새 제출 키를 사용하고 record/body는 생략한다. 구형 초안은
  통합 제출 내부에서 원문/hash를 유지한 새 정책 버전으로 한 번 재검증한다.
- published/done/blocked 항목을 자동으로 대기시키지 않는다. blocked 복구는 기존 운영자
  work_queue requeue 절차를 쓰며, 불확실한 게시부터 확인한다.
- 기존 도구를 쓸 때도 성공한 Record/Draft/검증 저장은 상태를 자동 갱신한다.
  work_update_item의 state는 enum이며 실패 시 allowed_next_states를 반환한다.
  새로운 통합 흐름에서는 이 도구를 호출할 필요가 없다.

## 예약

사용자가 예약을 요청한 경우에만 웹 Work의 예약 기능으로 요일·시각·시간대를 지정한다.
이 저장소는 예약 작업을 생성하거나 서버 cron으로 Work를 호출하지 않는다.
예약 지침에는 명시적 처리 범위, 최대 개수, draft/publish 모드를 기록한다. 제품마다
준비 → 공식 조사·작성 → 통합 제출을 사용하고, 완료/대기/차단 항목을 재작성하지 않는다.
새 완료 결과·실패·필요한 사용자 조치가 있을 때만 알리고, 처리할 항목이 없으면 조용히 끝낸다.

플러그인 설치는 [OpenAI 플러그인 안내](https://learn.chatgpt.com/docs/plugins),
패키징은 [공식 패키징 문서](https://developers.openai.com/plugins/build/plugins),
예약은 [예약 작업 안내](https://learn.chatgpt.com/docs/automations?surface=web)를 따른다.
