# Mac 일반 Chat 실행기

현재 Mac의 로그인된 Firefox에서 일반 Chat을 조작한다. 별도 GPT API 키나 Work/Codex 작업을 만들지 않는다. `Qwen3.5 4B → 기존 Mention DB → 기존 MCP 제품 큐` 다음 단계를 연결한다. Excel seed 실행은 105개 행을 순서대로 처리하며 항상 초안만 저장한다.

```text
Mac Python 실행기 (127.0.0.1:8765)
  → Firefox 확장 기능
  → 제품별 작업 탭 하나 열기, Chat=on / Work=off 확인
  → 웹 조사 + 기존 SFFWiki MCP 큐/초안 도구
  → 최종 응답 마커 확인
  → Mac 실행 기록 저장
  → 작업 탭 닫기 → 15초 쉬고 다음 제품
```

제품 DB와 위키 검증은 기존 서버를 사용한다. `draft_reported`는 Chat이 MCP 저장과 미리보기 성공을 보고했다는 뜻이며, 위키 게시 완료를 뜻하지 않는다. 저장과 검증의 세부 결과는 MCP 도구 응답에서 확인한다.

## 먼저 준비할 것

1. 로그인된 Firefox와 일반 Chat에서 사용 가능한 SFFWiki MCP 플러그인.
2. 새 bottom-up 코드가 배포된 기존 MCP 서버. `get_profile.tools`에 `work_get_context`, `work_save_identity`, `work_check_duplicate`, `work_review_draft`, `work_renew_lease`, `work_release_item`이 있어야 한다. 없으면 Chat은 lease를 잡기 전에 `blocked`로 종료한다.
3. 기존 CLI로 수집·추출·후보 enqueue가 끝난 제품 큐. 연결 계정과 큐 owner가 같아야 한다. 초기 수집 설정은 [Bottom-up README](../backend/app/bottom_up/README.md)를 따른다.
4. 서버의 `WORK_MODE=draft`. 이 실행 프롬프트는 서버 모드와 관계없이 게시·이미지 업로드를 금지한다. 서버 자체도 draft 모드로 유지한다.

이 실행기는 로컬 Mac의 기존 SFFWiki MCP 연결을 사용한다. 운영 서버 배포는 실행하지 않는다.

## 실행

### Excel 초기 목록 실행

`--seed`는 갤러리 큐 대신 지정한 Excel의 `Seed products` 시트만 처리한다. 원본 파일을 수정하지 않고 파일 해시와 행별 ID를 실행 기록에 저장한다. 제조사·모델 정체가 불명확하거나 운영 스키마가 지원하지 않는 범주는 검토 상태로 남긴다. 제품 버전·hardware revision은 선택 값이며, 별도 표기가 없으면 null로 두고 제조사·모델 기준으로 진행한다. 같은 모델·버전의 색상과 세부 옵션은 한 문서로 묶고 옵션별 SKU·사양 차이는 본문 표에 기록한다. 공식 자료에서 구분되는 V1/V2와 같은 제품 버전·하드웨어 revision은 별도 문서로 만든다. 버전 표기 누락만으로 보류하지 않는다. 실제 여러 버전의 사양 차이 때문에 대상과 사용할 사양을 구분할 수 없을 때만 버전 문제로 보류한다. 색상별 SKU 미지정만으로 보류하지 않는다.

```sh
python3 mac-chat-runner/runner.py --seed sffwiki_initial_seed.xlsx --state mac-chat-runner/var/seed-run.json --prepare-only
python3 mac-chat-runner/runner.py --seed sffwiki_initial_seed.xlsx --state mac-chat-runner/var/seed-run.json
```

Excel 모드는 MCP 0.4.0의 `get_single_product_workflow`, `get_product_draft_status`, `complete_product_draft` 계약과 기존 Record/Draft 도구를 사용한다. 서버를 업데이트하고 연결에서 최신 도구 정의를 읽어야 한다. 새 bottom-up `work_*` 도구는 요구하지 않는다. 게시와 이미지 업로드는 금지한다. `draft_reported`는 서버 Work 검토 게이트 통과를 의미하지 않는다. 위의 bottom-up 준비 조건은 갤러리 큐 모드에 적용된다. [단일 제품 API·복구 절차](../docs/single-product-pipeline.md)를 따른다.

현재 seed 파일은 105개 제품이다. 처음에는 한 행으로 연결·저장·미리보기를 확인한다. 계정 중복으로 쓰기 없이 종료한 요청은 실제 응답과 저장 여부를 확인한 뒤 명시적으로 복구하며, 응답이 불확실한 요청은 재전송하지 않는다.

### 갤러리 큐 실행

Python 3.11 이상이면 추가 패키지가 필요 없다. 현재 Mac에서는 기존 Python을 사용한다.

```sh
cd /path/to/wiki-ai-extension
python3 mac-chat-runner/runner.py --count 1
```

터미널에 표시된 연결 토큰을 확장 기능에 입력한다. 토큰은 현재 실행기에만 유효하다. 브라우저 로그인 토큰이나 쿠키가 아니다.

Firefox에서 처음 한 번 확장 기능을 불러온다.

1. 주소창에서 `about:debugging#/runtime/this-firefox`를 연다.
2. `임시 부가 기능 로드`를 누른다.
3. `<repo-root>/mac-chat-runner/extension/manifest.json`을 선택한다.
4. 사용할 `https://chatgpt.com/` 탭을 하나 선택하고 일반 Chat 모드인지 확인한다. 기존 대화와 작성 중인 입력은 시작 기준 탭에서 변경하지 않는다. 선택한 탭은 시작 기준으로만 사용한다. 같은 Firefox 창에 작업 탭 하나를 열고, 결과와 대화 URL을 장부에 저장한 뒤 작업 탭을 닫는다. 다음 제품은 15초 뒤 새 작업 탭에서 처리한다.
5. 확장 기능 메뉴에서 `SFFWiki Local Chat Runner`를 열고 연결 토큰을 입력한다. `작업 시작`을 누른다.

이 확장 기능은 `chatgpt.com` 페이지 조작과 `127.0.0.1` 통신 권한을 사용한다. 쿠키 접근, 모든 웹사이트 접근, 외부 코드 다운로드 권한은 요청하지 않는다. 일반 Chat의 플러그인 연결이나 도구 승인은 직접 완료한다. 실행기는 승인 버튼을 누르지 않는다.

임시 부가 기능은 Firefox 재시작 시 제거된다. 같은 `manifest.json`을 다시 불러온다. 서명된 상시 설치용 부가 기능은 이 MVP에 포함하지 않았다.

제품을 최대 세 개 처리하려면 새 실행 기록 경로를 지정한다.

```sh
python3 mac-chat-runner/runner.py --count 3 --state mac-chat-runner/var/run-02.json
```

처리한 대화의 URL은 장부에 기록되며 대화 기록은 ChatGPT 계정에 남는다. 실행기가 만든 작업 탭만 자동으로 닫는다. 승인 카드·오류·불확실한 전송으로 멈춘 탭은 확인을 위해 보존하며, 그 상태에서 추가 탭을 만들지 않는다. 확장 기능 재로드 후에도 이전 작업 탭을 확인하고, 완료 기록이 있는 탭부터 정리한다. 완료한 초안은 draft 모드의 기존 MCP 큐에서 다시 lease하지 않는다.

## 정지·복구

- 확장 기능의 `일시 정지` 또는 터미널의 `Ctrl+C`로 다음 요청을 중단한다. 이미 Chat에 전송한 메시지를 취소하거나 위키 큐 lease를 강제로 지우지는 않는다.
- 로그인 만료, 승인 카드, CAPTCHA, 표시된 사용 한도, 모드 불명확, UI 변경, 잘못된 최종 JSON이면 중단한다. 응답 최대 대기 시간은 30분이다.
- 브라우저 새로 고침·Mac 실행기 재시작·시간 초과 시 전송 여부가 불확실한 요청은 `needs_review`다. 같은 요청을 자동으로 다시 보내지 않는다. Chat 대화와 기존 MCP 큐를 먼저 확인한다.
- 기존 실행 기록 경로로 재시작하면 완료 상태는 유지되지만, 진행 중이던 요청은 `needs_review`가 되고 실행이 일시 정지된다. `--seed`에 새 실행 기록 경로를 주면 목록 전체가 다시 `pending`이 되어 이미 처리한 제품도 재전송될 수 있으므로 이어서 실행할 때 새 경로를 사용하지 않는다.
- 전송 전 오류가 확실하고 Chat 대화에 사용자 메시지가 없을 때만 해당 행의 실패 기록을 보존한 채 수동으로 재대기시킨다. 실행기에는 `needs_review`를 자동 해제하는 명령이 없다. MCP에서 보류한 제품은 근거를 확인하고 `work_resume_item`으로 명시적으로 재개한다.
- 일시 정지나 사용 한도 이후 자동 재개·한도 회피는 구현하지 않았다.

```sh
python3 mac-chat-runner/runner.py --status --state mac-chat-runner/var/seed-run.json
```

실행 기록은 결과 메타데이터 외에도 seed 실행에 필요한 제품 행 전체(제품명, 출처 URL, 비고 포함)를 저장한다. 답변 전문·lease_token·ChatGPT 쿠키는 저장하지 않는다. 파일은 사용자 전용 읽기/쓰기 권한으로 생성된다. 실행 중 연결 토큰은 확장 기능의 로컬 저장소에 있으므로 사용 후 임시 부가 기능을 제거한다.

## 실행 검토 GUI

로컬 장부를 표와 요약 카드로 확인하려면 다음 명령을 실행한 뒤 `http://127.0.0.1:8766/`을 연다. 기본값은 `var/`에서 가장 최근 장부를 고른다. 다른 장부를 볼 때는 `--state`에 파일 경로를 지정한다.

```sh
python3 mac-chat-runner/review_gui.py --state mac-chat-runner/var/seed-run.json
```

이 GUI는 읽기 전용이다. 초안 ID, 검토·미처리·추가 확인 상태, 제품별 사유와 Chat 대화 링크를 보여주며 장부를 변경하거나 작업을 재개하지 않는다. 검색과 상태 필터를 사용할 수 있고, 대화 링크와 Draft ID를 복사할 수 있다. 서버는 `127.0.0.1:8766`에서만 수신하며 `Ctrl+C`로 종료한다.

## 초안 저장 조건

확인한 제품 정체와 출처가 있는 사실만으로 초안을 저장할 수 있다. 비필수 사양이 비어 있거나 short_section 문체 경고가 있다는 이유만으로 보류하지 않는다. 일반 claims_need_source_review 안내는 info이며, 구체적인 미해결 검토와 구분한다. 실제 대조 근거를 source_review에 기록하고 complete_product_draft의 실제 완료 응답을 확인한다. 부피 크기만으로 케이스를 제외하지 않는다.

모델·revision 혼동, 서로 다른 제품인 기존 문서, 실제 검증 오류, 근거 없는 공개 사실은 계속 확인해야 한다. 이 변경은 초안 작성 조건이며 실제 게시 권한을 부여하지 않는다.

## 확인 범위

Mac Firefox의 일반 Chat 연결과 제품별 실행은 실제로 수행했다. 초기 확인에서는 `Chat=on`, `Work=off`, 메시지 전송을 확인했다. 이 실행은 일반 Chat UI를 조작하며 공식 ChatGPT 실행 API를 사용하지 않는다.

UI 자동화는 공식 ChatGPT 실행 API가 아니다. ChatGPT UI가 바뀌면 `extension/content.js`의 입력·버튼·모드·응답 선택자를 수정해야 한다. 모드를 확인하지 못하면 전송하지 않는다. Chat 모델·기능 한도는 계속 적용되며, 실제 사용량이 기대한 항목에서 차감되는지는 계정 대시보드로 확인해야 한다. [OpenAI 공식 플러그인 문서](https://learn.chatgpt.com/docs/plugins), [사용량 문서](https://learn.chatgpt.com/docs/pricing).

작업 탭은 [tabs.create](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/tabs/create)와 [tabs.remove](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/API/tabs/remove)로 관리한다. Firefox 구현은 [Mozilla content script 문서](https://developer.mozilla.org/en-US/docs/Mozilla/Add-ons/WebExtensions/Content_scripts)의 페이지 DOM/백그라운드 통신 구조를 사용한다. 비공개 ChatGPT API나 내부 런타임을 호출하지 않는다.

## 변경 사항 적용

0.2.0부터 제품별 작업 탭을 열고 닫으며, 실행 중 상태 조회는 장부 전체 대신 개수만 요청한다. 상태 조회는 시간 초과로 상태가 바뀐 경우를 제외하고 장부를 다시 쓰지 않는다. 새 확장 기능을 적용하려면 Firefox의 about:debugging에서 해당 임시 부가 기능을 다시 로드하고 로컬 Python 실행기도 재시작한다. 실행 중이던 요청의 상태를 먼저 확인한다. 서버 제품 스키마 응답의 수정은 서버 배포 후 적용된다.

작업 탭에 추가 사용자 메시지가 들어오면 대화 URL과 worker_user_intervention 사유를 보존하고 멈춘다. 같은 요청을 자동 재전송하지 않는다. 기존 seed 원장은 정지 상태를 유지한 채 서버 저장 단계부터 확인한다.

## 개발 검사

```sh
backend/.venv/bin/pytest -q mac-chat-runner/tests/test_runner.py
node --test mac-chat-runner/tests/*.test.cjs
cd backend
.venv/bin/pytest -q tests/test_bottom_up.py tests/test_collection.py
```

Python 테스트의 HTTP 검사는 loopback 임시 포트 사용 권한이 필요하다. 테스트는 동시 claim, 인증, Origin/Host 제한, 잘못된 응답, 재시작·시간 초과의 재전송 금지 등을 확인한다. 실제 모델 품질이나 운영 초안 생성을 증명하지 않는다.
