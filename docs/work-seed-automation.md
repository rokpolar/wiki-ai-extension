# Excel seed를 ChatGPT Work로 자동 처리

일반 Chat/Firefox 실행기를 유지하면서 Work가 SFFWiki MCP를 직접 호출하는 경로를 추가했다. Excel은 허용 목록이고, 저장 위치는 기존 `work_items`·`product_records`·`drafts`·완료 기록이다. 서버는 LLM을 호출하지 않는다.

Work는 여러 단계와 도구를 사용하는 작업에 맞는 실행 방식이다. 이 구현에서 기대하는 안정성 개선은 브라우저 DOM·전송 버튼·마지막 응답 문구 감지를 제거하는 데 있다. 실제 Work 품질·사용량·운영 연결 안정성은 첫 실제 실행으로 확인해야 한다. [OpenAI 공식 Work 안내](https://learn.chatgpt.com/docs/get-started-with-work)

## 준비

1. 이 변경을 기존 API/MCP 서비스에 배포하고 `get_profile`에서 서버 버전 `0.15.0` 이상과 아래 도구가 보이는지 확인한다. 연결의 도구 목록이 오래됐다면 다시 연결한다. 로컬 구현 완료는 운영 배포 완료와 다르다.
2. Web 실행을 종료하고 원본 Excel과 사용할 Web 장부를 보존한다. 대상 SFFWiki 연결의 `get_profile.account_id`를 확인한다. 내보내기는 이 계정 ID를 프롬프트와 요약에 고정한다.
3. 기존 실행을 이어가려면 pending 행만 내보낸다.

```sh
python3 mac-chat-runner/work_bundle.py \
  --seed /path/sffwiki_initial_seed.xlsx \
  --account-id ACCOUNT_ID \
  --state mac-chat-runner/var/run.json \
  --output mac-chat-runner/var/work-export
```

완전히 새 목록을 시작할 때는 `--state` 대신 `--all-seed`를 명시한다. 출력 폴더는 새 경로여야 한다. 서버와 내보내기는 같은 의존성 없는 계약 검사를 사용한다. 한글 식별자와 버전 소수점을 보존하고 기호만 다른 중복 모델·수식·잘못된 원본 hash/행·URL을 파일 생성 전에 거부한다. 저장소의 `backend` 폴더도 함께 있어야 하며 외부 Python 패키지는 필요하지 않다. 전송 중인 claimed/submitted가 남아 있으면 내보내지 않는다. reported와 needs_review는 보류하고 pending만 선택한다. 연결 토큰·nonce·절대 원본 경로는 manifest에 넣지 않는다.

원본 XLSX와 Web 장부는 수정하지 않는다. 내보낸 목록은 스냅샷이고 서버의 Work 결과는 Web 장부에 자동 반영되지 않는다. Work로 옮긴 행을 Web에서 동시에 또는 그대로 다시 실행하지 않는다. 서버의 기존 제품 체크포인트는 양쪽에서 계속 공유한다.

## 첫 Work 실행

생성한 `seed-manifest.json`, `WORK_PROMPT.md`를 Work에 첨부하고 프롬프트의 실행을 요청한다. SFFWiki 연결은 동일한 실제 위키 계정이어야 한다. 모델은 사용자가 선택한 Work 기본 설정을 사용한다.

```text
Excel manifest → work_import_seed(manifest, expected_account_id) (같은 계정·batch에서 멱등)
→ work_start_seed_run(batch_id, max_items=3)
→ 제품별 최신 단일 제품 workflow와 기존 저장 상태 확인
→ Record → Draft → complete_product_draft
→ work_complete_seed_item (저장 상태 재검사)
→ work_list_seed_items
```

등록은 사용자 제공 manifest의 형식·고유 행과 기존 payload 일치를 검사한다. 서버가 원본 Excel bytes를 검증한 것으로 표시하지 않는다. 공식 모델·사양·버전 확인은 Work의 자료 조사 단계다. 색상·옵션 SKU는 한 문서로 묶고 실제 하드웨어 버전 차이는 별도 제품으로 유지한다.

`batch_id`는 Excel hash에 고정되며 큐는 실제 위키 계정별로 분리된다. 다른 구성의 행을 나중에 내보냈으면 새 manifest를 첨부하고 기존 배치에도 다시 import한다. 빠진 행만 추가하며 이전 진행 상태는 보존한다. import 응답의 imported/reused는 이번 파일 기준이고 total/counts는 전체 배치 기준이다. 다른 계정으로 가져가려면 대상 계정을 확인하고 새 bundle을 만든다. `expected_account_id`가 현재 연결과 다르면 서버는 등록을 거부한다.

`new_draft_candidate`는 새 문서 초안, `update_review`는 기존 문서 수정 초안 또는 변경 없음 완료만 허용한다. `wiki_match_title`이 있으면 저장된 문서 제목도 같아야 한다. 모델과 분리된 hardware_revision도 합쳐 비교한다. 버전이 없는 seed로 특정 버전을 임의 선택하지 않는다. 작업 종류·정체·문서가 다르면 review로 남긴다.

최초에는 1개 제품을 담은 Excel 또는 `max_items=1`로 실행해 실제 Draft ID와 Preview를 확인한다. 서버에서 저장을 확인한 뒤 최대 3개 단위로 늘린다. seed 도구는 게시·이미지 업로드를 수행하지 않는다. `WORK_MODE=publish`의 일반 예약 게시 사전승인은 seed 제품 초안에 적용하지 않는다. `get_single_product_workflow`는 seed 제품의 체크포인트·`allowed_write_tools`에 `publish_wiki_draft`를 넣지 않는다(계정의 기존 문서 자동 수정 정책이 켜져 있어도 같다). 계정 정책의 승인 경로나 `submit_product(mode=publish)`를 모델이 직접 호출하는 것은 seed 도구가 막지 못하므로 프롬프트가 금지한다. 별도 게시 요청에는 실제 게시 확인이 필요하다. 연결에 함께 있는 게시·업로드 도구 자체를 숨기는 권한 격리는 아니므로 Work 프롬프트도 이 도구들을 호출하지 않도록 유지한다.

## 반복 자동화

첫 실행이 검증된 뒤 같은 `WORK_PROMPT.md`와 batch_id를 Work 예약 작업에 사용한다. 이미 등록한 서버 큐는 로컬 컴퓨터나 Firefox가 꺼져 있어도 접근 가능하다. 웹 Work에는 로컬 폴더가 없으므로 manifest를 첨부하거나 최초 등록을 먼저 완료해야 한다.

예약을 만들 때 주기·사용량 범위와 완료 후 중지 조건을 명시한다. 이번 구현은 실제 예약을 생성하지 않는다. 예약 기능은 계정·워크스페이스 설정에 따라 사용할 수 있다. 모든 pending/진행 항목이 없어지면 남은 검토 수를 확인하고 예약을 일시중지한다. [OpenAI 공식 예약 작업 안내](https://learn.chatgpt.com/docs/automations)

## 서버 계약과 복구

| 도구 | 동작 |
|---|---|
| `work_import_seed` | 고정 expected_account_id 검사 후 사용자 manifest를 기존 원장에 추가. 재등록으로 상태를 초기화하지 않음 |
| `work_start_seed_run` | 지정 batch의 discovered만 최대 3개 claim. 각 항목에 별도 lease_token 반환 |
| `work_renew_seed_item` | 같은 계정·유효 token의 lease 연장. 기본 30분, 설정 범위 1~60분 |
| `work_complete_seed_item` | 실제 저장·완료·현재 Preview/위키 비교와 hash·제품 정체를 검사. 채팅 문구만으로 성공 불가 |
| `work_list_seed_items` | 계정별 전체 상태 수와 페이지 단위 요약 조회. 만료 researching을 blocked로 표시. token·Preview 본문 미노출 |
| `work_retry_seed_item` | 체크포인트 검토와 실제 사용자 확인 응답 후 단일 blocked 항목 재개. 확인 왕복 불가 시 재개하지 않음 |

```text
discovered → researching → validated (비공개 초안 검토 완료)
                         → done (현재 위키와 비교해 새 정보 없음)
                         → blocked (review/환경 오류/lease 만료)
blocked → 사용자 체크포인트 검토·명시적 retry → discovered
```

동시 Work 실행은 `BEGIN IMMEDIATE`로 서로 다른 행을 claim한다. 같은 계정의 다른 실행도 token 없이 갱신할 수 없다. lease 만료는 불확실한 저장을 자동 반복하지 않고 blocked로 보낸다. 한 제품이 실패해도 다른 pending 행은 처리 가능하다. 완료된 validated/done은 다시 claim하지 않는다. `finished=true`는 처리 대기/진행 행이 없다는 뜻이며 blocked까지 성공했다는 뜻은 아니다.

목록은 읽기 전용으로 만료 상태를 표시하고 다음 start가 만료 전이를 저장한다. 만료 token으로 complete/review를 기록할 수 없다. start 응답에도 최신 counts/finished가 있다. 재시도는 만료 항목도 검토할 수 있지만 `WORK_MAX_ATTEMPTS`에 도달하면 차단한다. 재개 시 현재 seed 정체와 일치하는 저장 ID만 detail.resume으로 반환하고, 체크포인트가 없으면 resume_from_saved_checkpoint=false다. history의 ID를 재개 지시로 사용하지 않는다.

초안 완료는 최신 Product Record/Draft hash·Preview와 저장된 `complete_product_draft` 결과를 확인한다. 출처 내용의 진위 자체는 여전히 client_reviewed이며 서버 사실 검증으로 표현하지 않는다. 중간 저장 후 끊기면 product_id·draft_id로 기존 체크포인트부터 재개한다. 성공 응답 유실 시 같은 complete 요청은 멱등이며, claim 응답이 유실되면 만료 후 검토가 필요하다.

완료 직전에 위키 revision을 다시 조회하고 로컬 트랜잭션에서는 Record/Draft hash와 완료 기록을 재검사한다. 위키와 SQLite를 한 트랜잭션으로 묶을 수는 없다. validated/done은 결과의 wiki_observed_at에 관측한 wiki_revision_id를 검증했다는 뜻이다. 이후 외부 편집까지 고정하지 않으며, 게시 전에는 기존 게시 경로가 다시 revision을 검사한다. 큐 결과에는 체크포인트 요약만 저장하고 전체 Preview는 기존 Draft 조회에서 확인한다.

기존 갤러리 `work_start_run`/`work_update_item`/`work_list_items`와 `prepare_product`의 제품 배정은 seed 행을 소비·변경·노출하지 않는다(`workflow='gallery'`만 대상). 이 경로와 `export_work.py`·`prepare_product`/`submit_product` 기반 Work 실행은 서로 다른 원장 행을 쓰며, 같은 제품을 양쪽에서 동시에 처리하지 않는다. 추가 DB 열은 기존 행을 gallery로 유지하는 데이터 보존 마이그레이션이다. 운영 배포는 기존 백업·API/MCP 함께 갱신·get_profile 검증 절차를 따른다.
