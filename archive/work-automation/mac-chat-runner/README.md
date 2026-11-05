# Mac Firefox seed draft/publish runner

새 실행은 [Web·Work·Codex 공통 계약](../docs/automation-mediawiki-native.md)을 사용한다. `--input products.json`으로 동일 제품 목록과 run_key를 이관할 수 있다. 기존 장부는 원래 저장 방식을 유지한다.

ChatGPT Work에서 실행하려면 [Work 자동화 안내](../docs/work-automation.md)를 따른다.
`export_work.py --state ... --output ...`으로 기존 장부의 pending 제품만 옮길 수 있다.
아래 Firefox 실행기는 일반 Chat용이며 Work 실행과 동시에 같은 제품을 처리하지 않는다.

Firefox의 로그인된 ChatGPT와 연결된 SFFWiki MCP를 사용해 제품을 하나씩 조사한다. 새 실행은 `--mode draft|publish --account 실제_계정 --wiki https://sffwiki.org`를 명시한다. mediawiki의 draft는 공개 초안: 문서만 저장하고, publish는 신규·기존 최종 문서를 게시한다. 기존 legacy 초안은 비공개로 유지한다. 로컬 장부는 전송을 기록하고 서버 receipt로 성공 여부를 확인한다.

```text
Python 실행기 (127.0.0.1:8765)
  → Firefox 확장 기능
  → 사용자가 선택한 ChatGPT 탭 하나를 계속 사용
  → 제품 조사 및 SFFWiki Record/Draft/Preview
  → 결과와 대화 URL을 실행 기록에 저장
  → 15초 대기 후 같은 탭에서 다음 제품
```

새 탭을 만들거나 자동으로 탭을 닫지 않는다. 메시지는 한 번에 하나만 전송한다. 전송 여부가 불확실하거나 승인·로그인·사용 한도·도구 오류가 나타나면 멈추고 현재 대화를 보존한다. 파일 업로드와 Work 큐 변경은 수행하지 않는다.

`draft_reported`는 실제 MCP 응답에서 Record/Draft 저장과 Preview 완료를 확인했다는 뜻이다. 위키에 게시됐다는 뜻은 아니다. 서버 형식 검증과 출처 사실의 독립 검증도 구분한다.

`published`는 신규·기존 문서 게시가 실제 위키 revision으로 확인됐다는 뜻이며, 결과에 `revision_id`가 있어야 한다. 검토 GUI에서 초안과 게시 완료를 구분한다.

## 준비

1. 로그인된 Firefox에서 SFFWiki MCP를 사용할 수 있어야 한다.
2. 로컬 MCP 연결은 `0.6.0` 서버와 `2026-10-20.1` 스키마·정책을 제공해야 한다.
3. Excel 파일의 `Seed products` 시트를 사용한다. 실행기는 원본 파일을 변경하지 않고 파일 해시와 행별 ID를 기록한다.
4. 기존 문서 자동 수정을 사용할 계정의 `get_profile.account_id`를 서버 `PLUGIN_AUTOMATION_EDIT_ACCOUNTS`에 설정한다. 게시 가능 범위는 서버 정책이 결정하며 실행의 고정 모드를 넘어서지 않는다.

제품 제목과 정체는 제조사·전체 모델을 기본으로 한다. 여러 버전은 같은 문서의 V1·V2 문단과 비교표로 구분하며, Record의 revisions에 버전별 출처·사양을 저장한다. 색상별 SKU나 버전 미기재만으로 문서를 나누거나 보류하지 않는다. 기존 위키의 잘못된 모델 설명은 공식 자료로 고친다. 같은 버전·조건의 공식 사양끼리 충돌하면 검토를 유지한다. 케이스 용적만으로 적격성을 제외하지 않는다.

비필수 사양이 없거나 문체 경고만 있다는 이유로 보류하지 않는다. 구체적인 미해결 제품 정체·출처·revision 충돌은 검토 상태로 남긴다. 각 숫자는 해당 제품 모델에 적용되는 공식 출처와 연결한다.

## 실행

먼저 실행 목록을 고정해 파일 경로, 행 수와 seed 파일 해시를 확인한다.

```sh
python3 mac-chat-runner/runner.py --seed /path/products.xlsx --state mac-chat-runner/var/seed-run.json --mode draft --account ACCOUNT_ID --wiki https://sffwiki.org --prepare-only
```

목록을 확인한 뒤 같은 state 경로로 실행한다. mode·계정·wiki·run key·policy/schema version·prompt version과 각 행의 실제 prompt 및 SHA-256을 원장에 고정한다. 재개는 원장에 저장된 prompt를 사용하며 입력 모드·계정·wiki 변경은 거부한다. 이어서 실행할 때는 새 state 파일을 만들지 않는다.

```sh
python3 mac-chat-runner/runner.py --seed /path/products.xlsx --state mac-chat-runner/var/seed-run.json
python3 mac-chat-runner/runner.py --status --state mac-chat-runner/var/seed-run.json
```

실행기가 출력한 연결 토큰을 Firefox 확장 기능에 입력한다. Firefox에서 임시 확장 기능을 처음 불러오는 경우 다음을 따른다.

1. 주소창에서 `about:debugging#/runtime/this-firefox`를 연다.
2. `임시 부가 기능 로드`를 선택한다.
3. `<repo-root>/mac-chat-runner/extension/manifest.json`을 선택한다.
4. 사용할 ChatGPT 탭으로 돌아가고 일반 Chat 모드인지 확인한다. 이 탭이 전체 실행의 유일한 작업 탭이다.
5. 확장 메뉴에서 `SFFWiki Local Chat Runner`를 열고 연결 토큰을 입력한 뒤 `작업 시작`을 누른다.

실행 중에는 선택한 탭을 닫거나 다른 탭으로 바꾸지 않는다. 이미 완료된 대화와 메시지는 같은 대화에 남는다. 확장 기능은 `chatgpt.com` 페이지 조작과 `127.0.0.1` 연결 권한만 사용하며 쿠키를 읽지 않는다. 승인 카드를 자동으로 누르지 않는다.

실행기를 재시작해도 같은 연결 토큰을 쓰려면 `--token`에 같은 값을 지정한다. 기본 동작은 매 실행마다 새 토큰을 생성한다. 토큰은 로컬 실행기 전용이며 ChatGPT 쿠키가 아니므로 안전하게 보관한다.

## 일시 정지와 복구

- 확장 기능의 `일시 정지` 또는 실행기의 `Ctrl+C`를 사용한다. Chat에 이미 보낸 메시지는 취소되지 않는다.
- 실행 기록을 다시 읽을 때 전송 중이던 작업은 `needs_review`가 되고 실행기가 일시 정지된다. 저장 성공 여부를 MCP 상태와 대화에서 확인하기 전에는 같은 프롬프트를 다시 보내지 않는다.
- 제한 시간 만료나 실행기 재시작으로 장부가 이미 보류·보고 상태를 확정했으면, 확장은 같은 작업과 클라이언트를 확인한 뒤 로컬 전송 잠금만 해제한다. 네트워크 오류로 상태를 확인하지 못하면 잠금을 유지한다. 장부의 일시 정지와 사람의 검토 요건은 그대로 적용한다.
- 전송 전 오류가 확실하고 Chat 대화에 해당 사용자 메시지가 없을 때만 행을 다시 대기시킨다. 응답 시간 초과, 브라우저 재시작, 확장 기능 재로드, 승인 카드, CAPTCHA, UI 변경 또는 계정 문제는 검토 후 재개한다.
- 실행 기록이 없거나 Excel 파일 해시가 다른 경우 자동으로 새 실행을 시작하지 않는다. 새 state 파일은 모든 제품을 다시 대기 상태로 만들 수 있다.
- 저장 단계가 확인되면 `get_product_draft_status`로 서버 체크포인트를 대조하고 다음 단계부터 재개한다. 이미 저장된 Record/Draft를 중복 생성하지 않는다.
- 확장 기능을 다시 로드한 뒤에는 이전에 선택한 탭과 실행 기록의 상태를 확인한다. 불확실한 전송 상태가 있으면 자동으로 재개하지 않는다.

모드가 없는 과거 원장은 `intent_migration_required`로 정지한다. 의도와 계정·wiki를 확인한 뒤 `--state ... --migrate-legacy --mode draft|publish --account ACCOUNT_ID --wiki https://sffwiki.org`로 명시적으로 기록한다. 전송 중이었거나 결과가 불확실한 행은 migration 뒤에도 `needs_review`이며 다시 전송하지 않는다. 검토 GUI는 고정 모드·계정·wiki와 prompt version을 표시한다.

## 검토 GUI

로컬 실행 기록을 읽기 전용으로 보려면 다음을 실행하고 `http://127.0.0.1:8766/`을 연다.

```sh
python3 mac-chat-runner/review_gui.py --state mac-chat-runner/var/seed-run.json
```

GUI는 초안 보고·게시 완료·차단·검토·미처리·추가 확인·완료를 각각 집계한다. 초안 보고에는 검토를 마친 비공개 초안만 포함하며, ‘Draft ID 있음’ 필터에는 게시 완료와 검토 중인 초안도 포함된다. 시드 정보가 없는 과거 기록도 행별 식별자로 선택하며 새로고침 후 같은 항목의 상세를 유지한다. 장부나 SFFWiki 내용을 변경하지 않고 실행도 재개하지 않는다. 서버는 `127.0.0.1:8766`에서만 수신하며 `Ctrl+C`로 종료한다. GUI 코드 갱신 후에는 서버를 다시 시작하고 화면을 새로고침한다.

## 보안 및 검사

- 장부는 사용자 전용 권한으로 저장한다. 검토 GUI는 토큰·nonce·클라이언트 식별자를 노출하지 않는다.
- Python과 확장 기능은 `tests/protocol-cases.json`의 동일 사례로 결과 계약을 검사한다.
- ChatGPT UI 변경 시 DOM 선택자가 깨질 수 있다. 검사 성공은 실제 모델 품질이나 운영 연결 검증을 뜻하지 않는다.
- 서버 후보 수집·Work 큐는 유지한다. 현재 서버에 없는 도구가 필요한 갤러리 자동 실행 경로는 [archive](../archive/mac-gallery-runner/README.md)에 보관했다.

## ChatGPT Work로 처리

일반 Chat 실행기는 그대로 사용할 수 있습니다. Work는 브라우저 확장 대신 서버의 기존 `work_items`에서 지정 Excel 행만 직접 가져갑니다. DOM·결과 마커 감지가 필요 없으며 서버의 실제 Record/Draft/Preview로 완료를 검사합니다. [Work 설정과 실행](../docs/work-seed-automation.md)을 참고하세요.

```sh
# Web 실행을 중지한 뒤, 기존 장부의 pending 행만 내보내기
python3 mac-chat-runner/work_bundle.py --seed /path/products.xlsx --account-id ACCOUNT_ID --state mac-chat-runner/var/run.json --output mac-chat-runner/var/work-export
# 새 실행에서 Excel 전체 행을 선택할 때만 --all-seed 사용
python3 mac-chat-runner/work_bundle.py --seed /path/products.xlsx --account-id ACCOUNT_ID --all-seed --output mac-chat-runner/var/work-new
```

`ACCOUNT_ID`에는 대상 연결의 `get_profile.account_id`를 넣습니다. 생성한 `seed-manifest.json`과 `WORK_PROMPT.md`를 SFFWiki 플러그인이 연결된 Work에 첨부합니다. 다른 계정에서는 등록을 거부합니다. 같은 Excel에서 추가 행을 내보냈으면 새 manifest를 첨부해 다시 import합니다. 기존 상태는 유지됩니다. 기존 Excel·Web 장부는 수정하지 않습니다. 내보내기는 한 시점의 목록이며 Web 장부와 서버 큐는 자동 동기화되지 않습니다. 같은 행을 양쪽에서 동시에 실행하지 마세요. `needs_review`와 이미 보고된 행은 내보내지 않습니다. Work도 별도의 사용량과 인증·도구 승인 정책을 따릅니다.

## 검사

```sh
backend/.venv/bin/python -m pytest -q mac-chat-runner/tests
node --test mac-chat-runner/tests/*.test.cjs
```

HTTP 테스트는 loopback 임시 포트 권한이 필요하다. 자동화 로직은 `ledger.py`, 프롬프트는 `prompts.py`, 통신은 `transport.py`, 실행 옵션은 `runner.py`에 있다.


Codex 구독 CLI 병렬 실행은 [실행기 문서](../docs/codex-collection-runner.md)를 따른다.
새 실행의 `--mode draft|publish`는 필수이며 승인된 수집·게시 요청은 `--mode publish`다.
작업 모델은 `gpt-6.1-sol`로 고정하고 체크포인트에 기록한다. 별도 유료 모델 API나 예약 작업은 만들지 않는다.
불확실한 쓰기는 읽기 전용 `get_product_submission`으로 확인하고 다른 실행 폴더에서도 제품 hold를 유지한다.
