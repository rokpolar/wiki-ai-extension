# 격리 MediaWiki 검증

운영 위키와 연결되지 않은 Docker 네트워크에서만 실행한다. 위키 데이터베이스 이름은 `nativecheck`, API 주소는 `http://wiki/`, Redis 주소는 `redis://redis:6379/0`이어야 한다. 가입 자동 승인은 비활성화한다.

`check.py`는 실제 문서 준비·검증·제출, 비공개 초안의 웹 수정·승인·게시, OAuth·PKCE와 MCP 프로필을 확인한다. 예전 제품 제출과 HTTP 영수증 복구 경로는 검사하지 않는다.

1. `compose.server.yml`의 격리 위키·Redis를 준비한다. 후보 이미지와 위키·Redis만 전용 내부 네트워크에 연결한다.
2. SQLite Backup API로 만든 백업 사본을 `/data/plugin/plugin.sqlite3`에 둔다. 같은 디렉터리에 `.validation-snapshot` 표식을 만든다. 운영 볼륨을 직접 마운트하지 않는다.
3. 격리 위키의 일반 합성 계정을 준비한다. `username`, `password`, 실행마다 고유한 `suffix`가 있는 JSON을 `/run/native-fixture.json`에 읽기 전용으로 마운트한다. 파일 권한은 600으로 유지하고 내용을 출력하지 않는다.
4. 후보 코드로 API(8000)와 MCP(8001)를 실행한다. `WEB_PUBLIC_URL=http://workspace.validation.test`, `PLUGIN_PUBLIC_URL=http://127.0.0.1:8001`을 사용한다.
5. 검사 프로세스에 `PLUGIN_BUILD_COMMIT`, `EXPECTED_BUILD_COMMIT`(전체 커밋), `EXPECTED_TOOL_CONTRACT_HASH`, `EXPECTED_TOOL_COUNT`, `EXPECTED_TABLE_COUNT`를 명시하고 `PYTHONPATH=/app python /workspace/tests/native-mediawiki/check.py`를 실행한다. 마운트 위치에 맞춰 스크립트 경로를 조정한다.

서버가 반환한 도구 목록을 호스트의 inventory로 전달하지 않는다. 이 검사는 실제 MCP 호출·계약 일치를 입증한다. 연결 호스트의 metadata Refresh와 inventory 사전 점검은 별도로 확인한다.

`check_forms.py`의 설치용 페이지는 `native_fixtures.py`가 생성한다. 이 코드는 테스트 위키용이며 운영 설치 CLI가 아니다. `check_filter.py`는 별도 필터 서비스 검증에 사용한다. 비공개 사이트 저장소 `sffwiki` checkout의 `filter/` 폴더를 검사 컨테이너의 `/filter-source`에 읽기 전용으로 마운트하고 `FILTER_EXTENSION_SOURCE_DIR=/filter-source`를 지정한다. 이 값은 본 저장소 하위 경로가 아니라 별도 저장소의 `filter/` 폴더다. 위키·Redis 주소는 위 격리 조건을 유지한다.
