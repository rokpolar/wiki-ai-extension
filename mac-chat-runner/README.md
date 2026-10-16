# Mac Excel 초안 실행기

지정한 Excel의 `Seed products` 행만 일반 Chat에서 순서대로 처리합니다. Mac의 로그인된 Firefox와 SFFWiki MCP 연결을 사용하며 별도 LLM API를 호출하지 않습니다.

제품 하나의 요청 → ChatGPT의 실제 MCP 저장·Preview 결과 보고 → 로컬 장부 기록 순서입니다. 게시·이미지 업로드·승인 버튼 자동 클릭은 하지 않습니다. `draft_reported`는 비공개 검토 완료 보고이며 위키 게시 성공이 아닙니다.

## 실행

```sh
python3 mac-chat-runner/runner.py --seed /path/products.xlsx --state mac-chat-runner/var/run.json --prepare-only
python3 mac-chat-runner/runner.py --seed /path/products.xlsx --state mac-chat-runner/var/run.json
python3 mac-chat-runner/runner.py --status --state mac-chat-runner/var/run.json
python3 mac-chat-runner/review_gui.py --state mac-chat-runner/var/run.json
```

`--seed`는 상태 조회 외에는 필수입니다. 원본 Excel은 수정하지 않습니다. 처음에는 한 행만 든 파일로 실제 저장·검증을 확인하세요. 재개할 때 같은 Excel·같은 장부 경로를 사용합니다.

Firefox의 `about:debugging#/runtime/this-firefox`에서 `extension/manifest.json`을 임시 로드하고, 로그인된 일반 Chat 탭을 선택한 뒤 확장 기능에 실행기의 연결 토큰을 입력합니다. 실행기가 생성한 제품별 탭만 다루며, 완료 후 15초 뒤 다음 작업을 시작합니다. 로그인·도구 승인·한도·CAPTCHA는 사용자가 직접 처리해야 합니다.

검토 GUI는 `127.0.0.1:8766`에서 로컬 장부를 읽기만 합니다. 서버 저장 여부를 별도로 검증하거나 작업을 재개하는 화면은 아닙니다.

## 복구와 보안

- 불확실한 전송·재시작·응답 유실은 `needs_review`로 남기고 자동 재전송하지 않습니다.
- 초안 ID와 Chat 대화를 확인한 뒤 명시적으로 복구합니다. 기존 장부를 삭제·자동 변환하지 않습니다.
- 새 장부 경로로 시작하면 이미 처리한 행도 다시 요청될 수 있습니다.
- 연결 토큰은 로컬 실행기 전용이며 ChatGPT 쿠키가 아닙니다. 서버는 loopback·Host·Origin·토큰을 검사합니다.
- 장부는 사용자 전용 권한으로 저장합니다. 검토 GUI는 토큰·nonce·클라이언트 식별자를 노출하지 않습니다.
- Python과 확장 기능은 `tests/protocol-cases.json`의 동일 사례로 결과 계약을 검사합니다.
- ChatGPT UI 변경 시 DOM 선택자가 깨질 수 있습니다. 검사 성공은 실제 모델 품질이나 운영 연결 검증을 뜻하지 않습니다.

서버 후보 수집·Work 큐는 계속 유지하지만, 별도의 갤러리 자동 실행 경로는 현재 서버에 없는 도구를 요구하므로 [archive](../archive/mac-gallery-runner/README.md)에 보관했습니다.

## 검사

```sh
backend/.venv/bin/python -m pytest -q mac-chat-runner/tests
node --test mac-chat-runner/tests/*.test.cjs
```

HTTP 테스트는 loopback 임시 포트 권한이 필요합니다. 자동화 로직은 `ledger.py`, 프롬프트는 `prompts.py`, 통신은 `transport.py`, 실행 옵션은 `runner.py`로 나뉩니다.
