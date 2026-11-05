# Codex 병렬 수집 실행기

`mac-chat-runner/codex_collect.py`는 현재 Codex 로그인과 저장된 `sffwiki` MCP 연결을 사용한다. 별도 모델 API, API 키 또는 예약 작업을 만들지 않는다. 실제 위키 게시 권한은 SFFWiki가 확인한다.

새 실행은 `--mode draft|publish`를 명시하고 기본 3개 작업자를 사용한다. 현재 승인된 수집·게시 작업은 `--mode publish`로 실행한다. JSON allowlist는 `export_work.py`의 `products` 형식이며, XLSX seed도 직접 선택할 수 있다. 원본 파일은 수정하지 않는다.

```sh
python3 mac-chat-runner/codex_collect.py \
  --seed outputs/catalog.xlsx --category cpu --limit 20 \
  --run-dir outputs/cpu-publish-20 --mode publish --workers 3 \
  --checkpoint-context outputs/cpu-automation/repaired-evidence
```

이미 내보낸 목록을 사용할 때는 `--seed` 대신 `--input products.json`을 사용한다. `--checkpoint-context`는 이전 실행의 조사 자료 경로를 읽기 전용 참고로 전달한다. 모델은 할당받은 제품 하나만 처리한다. `--mode draft`를 명시한 실행만 비공개 초안에서 끝난다.

중단 후 재개:

```sh
python3 mac-chat-runner/codex_collect.py \
  --run-dir outputs/cpu-publish-20 --resume --workers 3
```

재개 시 최초 목록과 게시 의도가 유지된다. `--mode`를 다시 지정하면 기존 값과 일치해야 한다. 새 입력 파일로 실행을 덮어쓰지 않는다. 이미 게시된 항목은 다시 배정하지 않는다. 판단 불가능한 이전 쓰기는 저장된 Codex session ID로 읽기 전용 재개하고 같은 준비 ID·제출 키로 `get_product_submission`을 확인한다. 제출을 반복하지 않는다. session ID를 잃은 불명확한 작업은 새 세션으로 전송하지 않고 `unknown`으로 남긴다.

## 인증·중단·결과

실행 전 Codex ChatGPT 로그인 상태, MCP 설정, 실제 SFFWiki `get_profile` 읽기와 도구 가용성을 점검한다. 설정이 없거나 만료됐다면 정상 `codex login` / `codex mcp login sffwiki` 절차를 사용한다. 로그인 토큰·쿠키를 읽거나 복사하지 않는다.

사용량/크레딧 한도·인증 오류가 나타나면 새 제품 배정을 중지한다. 이미 실행 중인 최대 3개 작업자는 증거를 저장하며 끝나도록 두고, 체크포인트에서 재개한다. 제품별 식별·출처·저장 오류는 해당 제품에 기록한다. `blocked` 제품은 원인을 해결한 뒤 운영자가 그 작업을 검토해야 하며, 일반 `--resume`이 보류 작업을 자동 재시도하지 않는다.

실행 폴더에는 다음 증거가 남는다.

- `checkpoint.json`: 실행 키, 변경 불가능한 모드·목록·모델(`gpt-6.1-sol`), 고정 프롬프트 본문·버전·SHA-256, 제품별 상태·세션·서버 결과
- `products/<identity hash>/input.json`: 제품별 원본 입력
- `products/<identity hash>/attempt-N/`: 정확한 프롬프트·명령·이벤트·stderr·최종 응답·도구 제출 입력/결과
- `products/<identity hash>/research.json`, `submission-input.json`, `dataset.json`: 작업자에게 저장하도록 요구하는 조사·재전송 자료. 서버 도구 이벤트의 실제 입력은 별도로 실행기가 저장한다.
- `report.json`: 실제 revision이 확인된 게시 수, 기존 게시 복구 수, 데이터 저장 수, 생성/보강/변경 없음, 서버 검증된 사진 포함 수, 사진 대기, 구체적 중단 사유

모델의 최종 텍스트만으로 게시 성공을 집계하지 않는다. 실제 `sffwiki` 서버 `prepare_product` 응답의 canonical product_id·preparation_id를 배정 입력/run_key/mode와 비교하고, preflight `get_profile`의 account_id·wiki_id를 고정한다. `submit_product` 또는 읽기 전용 `get_product_submission`의 `receipt`에서 이 식별자들과 실제 요청 idempotency_key·mode·publication_intent·contract_version·policy_hash·schema_hash·request_hash가 전부 일치하며 `published=true`와 양의 정수 revision이 확인될 때만 성공이다. 다른 제품·계정·wiki·모드·준비·키·입력 해시의 응답은 성공으로 집계하지 않는다. revision의 bool·문자열·0·음수는 거절하며 같은 완료 이벤트는 중복 집계하지 않는다. 부족하거나 불일치한 receipt는 같은 키의 읽기 전용 조회로 한 번 확인한다. 과거 체크포인트의 완료도 재검증하며 근거가 부족하면 `unknown`으로 보류한다. 비공개 초안은 `draft_only`, 확인 불가능한 응답은 `unknown`이다. 데이터·생성/보강·사진 통계도 동일한 검증된 receipt의 결과만 사용한다. 사진 수는 서버 `photo.included=true`와 `photo.verified=true`가 함께 반환된 경우에만 집계한다. 모델이 사진을 넣었다고 말한 것만으로 포함 수를 늘리지 않는다.

제품별 로컬 잠금은 다른 실행 폴더를 사용한 동시 배정을 막는다. `outputs/codex-product-locks/<identity>.hold.json`은 실행 폴더를 바꿔도 불확실한 이전 실행의 재전송을 막는다. 원래 실행에서 서버 receipt를 검증한 뒤에만 해제하며 새 실행으로 우회하지 않는다. Codex/Work 간 원격 중복 쓰기와 게시 멱등성은 서버 제품 잠금·임대·제출 키가 보장한다. 인증·사용량·보류·불명확한 작업이 남으면 종료 코드는 2이며, 구현 테스트와 실제 게시 검증은 별도로 보고해야 한다.

테스트(외부 모델 호출 없음):

```sh
python3 -m unittest discover -s mac-chat-runner/tests -p test_codex_collect.py -v
```


로컬 명령은 30초, MCP preflight는 180초, 제품 작업은 1800초, stdout 유휴는 300초로 제한한다. stdout은 부분 행도 비차단으로 읽어 종료 여부를 확인한다. CLI는 독립 process group으로 시작하며 종료 시 TERM 10초 뒤 KILL 5초를 적용한다. 자손 프로세스가 stdout을 잡고 있거나 TERM을 무시해도 대기 기한이 있다. 시간 초과/중단은 `interruption.json`과 unknown 체크포인트에 남긴다. 인증·한도 오류 뒤에는 신규 제품을 배정하지 않는다.

`unknown`/중단 작업은 같은 세션을 읽기 전용 복구로 재개한다. 저장한 preparation_id와 idempotency_key로 `get_product_submission`을 확인하며, 미확인 쓰기를 반복하거나 새 preparation으로 대체하지 않는다. 이전 체크포인트에 검증 가능한 binding/receipt가 없으면 성공으로 추정하지 않고 검토 상태를 유지한다. 저장된 명시적 모드는 유지되며 의도가 없는 과거 실행은 명시적 이관 전에는 진행하지 않는다. 고정된 프롬프트는 업그레이드 뒤에도 유지하며 해시 불일치는 중지한다. CLI 모델은 `gpt-6.1-sol`을 명시한다.
