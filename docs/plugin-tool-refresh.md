# ChatGPT에 보이는 도구와 서버 도구가 다른지 확인

GitHub `main`에 코드가 있어도 실행 중인 프로세스나 ChatGPT에 등록된 도구 목록은
이전 것일 수 있다. 배포 커밋은 서버의 `build_commit`으로 확인한다. `tools`는 서버 등록
목록이며 현재 ChatGPT에서 실제 호출할 수 있다는 증거는 아니다.

## 1. 서버가 실제로 등록한 도구

로그인한 새 대화에서 `get_profile`을 호출한다. 응답의 `tools`가 서버 프로세스에
등록된 이름이다. `build_commit`이 `unknown`이면 그 프로세스는 배포 커밋을 주입받지
않은 것이다. 컨테이너를 띄울 때 `PLUGIN_BUILD_COMMIT`에 `git rev-parse HEAD`를 넣는다.

`tool_schema_version`은 도구 이름의 해시이다. 서버와 대화의 값이 다르면 대화가
예전 도구 정의를 들고 있는 것이다.

Web 작성은 `get_profile(execution_path="web", client_tools=<실제 호스트 노출 목록>, mode=<고정 의도>)`로
사전 점검한다. 서버 광고 목록을 `client_tools`로 복사하지 않는다. 도구 인자·설명·annotation까지
포함한 `tool_contract_hash`를 비교하고 새 대화에서 `prepare_document`, `validate_document`,
`submit_document`, `get_document_submission`의 `capability_probe=true`를 각각 실제 호출한다.
네 응답의 계정·위키·모드·hash가 일치해야 한다. Web 계약은 `2026-11-01.1`이며
기존 배치의 기본 사전 점검 계약은 유지한다.

## 2. 코드, 프로세스, ChatGPT를 구분한다

| 확인 | 의미 | 필요한 조치 |
|---|---|---|
| `git rev-parse HEAD`가 원격 `main`과 같다 | 저장소에 코드가 있다 | 없음. 이것만으로 배포는 아니다 |
| 플러그인 프로세스를 그 커밋 이후에 재시작했다 | 프로세스가 새 코드를 로드했다 | `docker compose restart plugin`. 코드는 볼륨 마운트라 재시작 없이 반영되지 않는다 |
| `get_profile.tools`에 새 도구가 있다 | 이 프로세스가 그 도구를 등록했다 | 없으면 프로세스가 옛 코드이다 |
| 이미 열려 있던 ChatGPT 대화의 도구 목록 | 대화 시작 시점의 정의일 수 있다 | 플러그인 새로고침 또는 앱 업데이트 후 **새 대화**에서 `get_profile`을 다시 본다 |
| ChatGPT 앱의 커넥터 목록 | 계정에 등록된 MCP 클라이언트 | 도구 스키마를 캐시하면 커넥터를 한 번 해제했다가 다시 연결한다 |

`tools/list`와 ChatGPT 화면을 비교할 때는 새 대화의 `get_profile.tools`를 서버 기준으로
쓴다. 모델이 설명하는 도구 목록은 기준이 아니다.

## 3. 사진 write action과 권리 정보

`upload_image_candidate`, `upload_wiki_images`, 사진을 포함하는 `create_wiki_page`는
write action이다. 업로드의 일반 확인은 ChatGPT 앱 권한 정책에 따른 host 확인을 쓴다.
사진 업로드는 `ctx.elicit()` 왕복이나 `approval_unavailable`에 의존하지 않는다.

외부 후보는 `rights_status=verified`여야 한다. 추가 라이선스/권리자 정보가 필요한
경우에만 `review_image_candidate_rights`가 elicitation을 사용한다. 이 채널이 없으면
`rights_information_unavailable`을 반환한다. 이미 verified인 후보의 업로드에는 영향이 없다.

이번 배포는 도구 인자, annotation, 서버 안내문을 변경했다. 서버를 새 코드로 재시작한 뒤
**Plugin Refresh / 앱 업데이트 후 새 대화**에서 검사한다. 캐시가 남으면 연결을 해제하고
OAuth `wiki:write`를 포함하여 다시 연결한다. 확인 창은 앱/워크스페이스 정책에 따라
생략될 수 있으므로 회귀 테스트에서는 “변경 전 확인” 또는 “항상 확인”을 선택한다.

상세 정책과 테스트 절차는 [이미지 업로드 정책](image-license-policy.md)과
[변경 및 회귀 검증 기록](image-upload-change.md)을 참조한다.
