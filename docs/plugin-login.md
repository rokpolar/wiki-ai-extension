# 플러그인 로그인 유지

ChatGPT Web의 최초 OAuth 연결에서 SFFWiki 비밀번호를 확인한 뒤 MediaWiki `rememberMe` 쿠키를 보관한다. 비밀번호는 저장하지 않는다. 로그인 상태와 권한은 기존 위키 API로 확인하며, 승인 취소·다른 계정·연결 해제는 계속 거부한다.

- access·refresh token과 서버 연결 세션 수명은 `backend/app/core/config.py` 설정으로 정한다. 만료된 access token은 refresh grant로 교체한다. 수명 자체는 늘리지 않았다.
- access·refresh·브라우저 재인증은 같은 연결의 최신 위키 쿠키를 참조한다. MediaWiki가 로그인 유지 쿠키로 세션을 복원하면 반환된 쿠키를 Redis에 저장한다. CAS로 동시 응답이 최신 쿠키를 덮어쓰지 못하게 한다. 프로세스 재시작 후에도 Redis의 연결을 재사용한다.
- refresh 요청의 client·scope·resource와 현재 위키 세션을 확인한 뒤 기존 토큰을 한 번만 소비한다. 잘못된 요청이나 일시적인 검증 실패로 정상 refresh token을 먼저 지우지 않는다. 동시 교환은 한 번만 성공한다.
- 동일 브라우저에서 같은 OAuth client·callback·이미 승인한 scope로 다시 연결하면 비밀번호를 재입력하지 않는다. 서버 측 연결 ID만 `Secure`·`HttpOnly`·`SameSite=Lax`, `/oauth/` 경로 쿠키로 전달한다. 다른 client/callback, 권한 확대는 자동 승인하지 않는다. 최초 로그인 POST의 Origin·CSRF·PKCE 검사는 유지한다.
- 토큰을 해제하면 같은 연결의 공유 세션을 폐기한다. 다른 연결은 유지한다. 장기간 미사용, 위키의 로그인 유지 자격 만료, 사용자가 쿠키를 지운 경우에는 다시 로그인해야 할 수 있다.
- ChatGPT 연결 식별자는 `get_connected_profile`의 `id`이며 기존 `account_id`를 그대로 사용한다. 이름·토큰·재연결에 따라 새 ID를 만들지 않는다. 이 도구만 `openai/profile`로 지정하고 표준 `id/name` 출력 스키마를 제공한다. 기존 `get_profile`의 상세 진단 응답과 입력은 유지한다.

기존 연결의 단기 쿠키를 비밀번호 없이 장기 쿠키로 승격하지 않는다. 적용 후 기존 사용자는 한 번 다시 연결해야 한다. 기존 토큰과 저장 데이터는 일괄 삭제하지 않는다. 클라이언트 도구 정의도 한 번 갱신한다.

검증은 쿠키 복원·다중 refresh·프로세스 재생성·연결 해제·동시 갱신·SSO 재연결·다른 client/callback/scope 거절·CSRF 및 프로필 계약을 포함한다. 실제 ChatGPT에서 장시간 뒤 다시 호출하는 검증은 최초 로그인 후 별도로 확인해야 한다.

기준: [OpenAI OAuth 및 프로필 계약](https://developers.openai.com/plugins/build/auth), [MediaWiki clientlogin](https://www.mediawiki.org/wiki/API:Clientlogin).
