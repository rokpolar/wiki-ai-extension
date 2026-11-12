# 운영 프로필과 상태 점검

full 프로필은 API·MCP·Redis를 기동·중단·점검합니다. 가입 승인을 사용하면 registration worker와 beat도 함께 관리합니다. 비동기 소스 추출 worker는 제거했습니다.

모든 lifecycle·백업 스크립트는 `ops/common.sh`와 선택적 `/etc/sffwiki/operations.conf`를 사용합니다. `operations.conf.example`을 기준으로 경로를 지정하고 소유자 root, 모드 0600으로 보호하세요. 예시 설정의 가입 승인은 기본값 `AUTO_APPROVAL_ENABLED=false`입니다. 실제 운영 값은 비공개 설정으로 관리합니다. Compose의 `registration` 프로필도 기본 기동에서 제외됩니다.

기본 `SFFWIKI_PROFILE=full`은 위키와 API·MCP·Redis 및 필터 API·Redis를 유지합니다. `startup-prep.sh`는 두 Extension 스택의 필요한 서비스를 다시 시작한 뒤 readiness를 확인하며, 실패하면 성공으로 보고하지 않습니다. AI의 `COMPOSE_PROJECT_NAME` 기본값은 `wiki_ai_extension`, 필터의 독립된 `FILTER_COMPOSE_PROJECT_NAME` 기본값은 `wiki_filter_extension`입니다. 기존 필터 배포에서 다른 프로젝트 이름을 사용했다면 operations.conf에 그 이름을 지정하세요. `wiki-only`는 두 Extension 스택을 기동하지 않는 명시적 위키 전용 유지보수 모드입니다. 튜닝 설치기는 이 모드에서만 AI 서비스를 중지하며 restart policy를 `no`로 바꾸지 않습니다. 가입 승인 worker·beat는 `AUTO_APPROVAL_ENABLED=true`를 명시한 경우에만 기동·필수 상태 점검에 포함합니다. 애플리케이션의 실제 승인 기능 `.env` 변경도 별도 승인한 rollout에서 수행하세요.

```bash
SFFWIKI_DRY_RUN=1 bash ops/startup-prep.sh
SFFWIKI_PROFILE=wiki-only SFFWIKI_DRY_RUN=1 bash ops/install-server-tuning.sh
```

배포 경로는 `/opt/sffwiki/current` 하나로 통일합니다. 배포할 release 디렉터리에서 `sudo bash ops/install-release-path.sh`를 실행하면 이 링크만 원자적으로 교체합니다. cron·systemd·통합 백업 설정은 이 경로를 사용합니다. 저장소 밖 `lib/paths.sh`는 필요하지 않습니다. 기존 cron 주기와 timer의 실행 시각은 유지하며 새로운 스케줄은 추가하지 않습니다. 운영에 이미 맞춤화된 cron·timer가 있다면 주기는 보존하고 실행 경로만 current로 갱신하세요. `install-release-path.sh` 자체는 스케줄이나 컨테이너를 변경하지 않습니다.

설치할 소스는 실행한 스크립트가 속한 실제 release 디렉터리입니다. 런타임 설정 `AI_EXTENSION_DIR=/opt/sffwiki/current`가 이전 release를 가리키고 있어도 설치 소스를 바꾸지 않습니다. 다른 디렉터리를 명시하려면 `sudo SFFWIKI_RELEASE_SOURCE=/path/to/new-release bash ops/install-release-path.sh`를 사용하세요. 소스 디렉터리가 없으면 현재 링크를 유지하고 실패합니다.

`/livez`는 프로세스 응답만 확인합니다. API·MCP `/readyz`는 Redis ping, 읽기 전용 SQLite 필수 테이블·마이그레이션, URL 설정을 확인하고 준비되지 않으면 HTTP 503을 반환합니다. 위키·모델 호출이나 DB 생성·마이그레이션은 하지 않습니다. 신규 볼륨은 승인된 배포 과정에서 먼저 기존 schema 초기화·마이그레이션을 수행해야 합니다. Compose와 `health-check.sh`는 readyz를 사용하며 필수 컨테이너 부재·중지와 HTTP 실패를 실패 처리합니다. 필터 `/readyz` 역시 Redis·위키 설정을 확인합니다.

OpenSearch는 기본적으로 `docker exec opensearch curl`로 컨테이너 내부 9200 포트를 점검합니다. 호스트에 포트가 공개되어 있을 필요가 없습니다. `LOCAL_OPENSEARCH_URL`을 명시한 경우에만 호스트 curl로 해당 URL을 점검합니다. HTTP 성공과 함께 JSON의 `status`가 `green` 또는 `yellow`이고 `timed_out=false`여야 준비 상태로 판단합니다. `red`, 시간 초과, 잘못된 응답은 실패입니다.

필터 갱신은 loopback의 `POST /api/refresh`에만 보냅니다. 보호된 operations.conf의 `FILTER_REFRESH_TOKEN`을 필터 backend `.env`와 일치시키세요. `filter-refresh.sh`는 권한 0600 임시 curl 설정 파일로 Bearer 토큰을 전달하므로 argv·로그에 토큰을 넣지 않습니다. 일부 그룹 실패 또는 완료 수 불일치는 exit 1입니다. 기존 분당 cron과 서버 측 갱신 제한은 유지합니다.

`nginx-main-routes.conf.example`은 기존 위키 server 블록 안에 넣을 경로 예시입니다. 공개 필터 refresh를 차단하고 OAuth 로그인 본문을 16KiB로 제한합니다. 전용 MCP 호스트에는 `nginx-chatgpt-plugin.conf.example`의 OAuth 로그인 제한과 스트리밍 프록시 설정을 적용합니다.

브라우저 작업실은 별도 호스트의 루트에서 운영합니다. `WEB_PUBLIC_URL`을 공개 origin(예: `https://workspace.example.com`)으로 설정하고, `nginx-workspace.conf.example`의 호스트와 인증서 경로를 같은 값으로 교체합니다. DNS 레코드와 해당 호스트의 TLS 인증서를 준비한 뒤 `nginx -t`를 통과하면 프록시를 reload합니다. 작업실 경로 접두사는 지원하지 않습니다. 위키의 `MW_PUBLIC_URL`과 MCP의 `PLUGIN_PUBLIC_URL`은 각 서비스의 실제 주소를 유지합니다.

작업실 프록시는 `/api/auth/login` 본문을 16KiB로 제한하고 API 응답을 캐시하지 않습니다. 세션·웹 로그인 CSRF 쿠키의 경로는 `/`이며, 로그인 Origin 검사와 초안 관리 링크는 `WEB_PUBLIC_URL`을 사용합니다. 이전 호스트의 `/ai-extension` 경로 프록시와 정확한 로그인 경로 예외는 전환 시 함께 제거합니다. 프런트엔드에는 실제 위키 주소만 주입하여 작업실 호스트에서도 위키로 돌아가는 링크를 유지합니다.

전환 후 새 호스트의 `/login`, `/mcp-drafts`, `/api/auth/csrf`, 로그인 Origin 검사, 쿠키 경로와 초안 관리 링크를 확인합니다. 실제 nginx 설정 검사·서비스 reload·배포는 별도 운영 작업입니다.

같은 예시의 `location = /index.php`는 기존 `/index.php/` prefix 프록시의 자동 슬래시 redirect를 막습니다. 위키 upstream 이름은 운영 설정에 맞추고, `proxy_pass`에 URI를 덧붙이지 않아 `title`, `action`, `oldid` 쿼리를 그대로 전달합니다. 적용 후 한글·공백·괄호·이름공간과 지정 revision 링크를 확인합니다.

`PUBLIC_WIKI_URL`은 비공개 `operations.conf`에 실제 위키 주소로 명시합니다. 기본 예시 주소를 운영 점검 대상으로 사용하지 마세요. `REFURB_EXTENSION_DIR`과 `SFFWIKI_DIR`도 실제 설치 경로를 명시하는 것을 권장합니다. 이 저장소의 예시를 설치하는 것과 실제 운영 설정 변경은 별도 작업입니다.

MCP 도구 호출 흐름은 요청 기록에서 읽기 전용으로 집계합니다. `plugin` 컨테이너에서 실행합니다.

```bash
python -m app.cli.request_report --run-key RUN_KEY
python -m app.cli.request_report --since 2026-11-05T00:47 --until 2026-11-05T00:59
```

결과는 JSON입니다. 도구 순서, 소요 시간, 재시도(`retries`), 실패 코드(`failure_codes`), 게시 revision(`revisions`), 후속 조치(`follow_up`)를 담습니다. 실행 주체는 로그의 `client_id`이며 없으면 `unknown`입니다. 실제 변경 내용은 revision의 위키 diff에서 확인합니다.

문서 품질 감사도 읽기 전용입니다. 위키와 DB에 쓰지 않습니다. 절차는 [문서 품질 감사](../docs/wiki-audit.md)를 따릅니다.

```bash
python -m app.cli.audit_wiki_pages --output /tmp/audit.json --markdown /tmp/audit.md
```

### 가입 승인 전용 계정

`mediawiki-registration-approver.php`를 위키의 비공개 설정 디렉터리에 설치하고 `LocalSettings.php`에서 불러옵니다. 전용 서비스 계정에는 `registration-approver` 그룹만 부여하고, 봇 비밀번호에는 `sffwiki-approve-pending` grant만 선택합니다. 이 계정은 `pending` 그룹을 제거할 수 있으며 그룹 추가·문서 편집·업로드·관리자 작업은 할 수 없습니다.

봇 비밀번호를 root 전용 운영 `.env`의 `MW_APPROVAL_USERNAME`(`계정명@앱이름`)과 `MW_APPROVAL_PASSWORD`에 등록합니다. 실제 승인 전에는 격리 위키에서 `pending` 제거 성공, 다른 그룹 추가·제거 거부, 문서 편집 거부를 확인하고 운영 봇의 로그인·권한을 읽기 전용으로 점검합니다.

실제 승인은 `AUTO_APPROVAL_ENABLED=true`, `AUTO_APPROVAL_DRY_RUN=false`로 설정합니다. 운영 관리 설정의 `AUTO_APPROVAL_ENABLED`도 `true`로 맞추고 `docker compose --profile registration up -d --no-deps registration_worker beat`로 시작합니다. Beat의 `registration-tick` 전송과 worker의 task 완료를 확인합니다. 중단할 때는 두 서비스를 멈추고 활성화 설정을 `false`로 되돌립니다. 봇 비밀번호와 계정 비밀번호는 저장소에 넣지 않습니다.

필터 소스는 별도 비공개 저장소 `wiki-filter-extension`에서 관리합니다. 보호 설정의 `FILTER_EXTENSION_DIR`은 그 저장소에서 만든 독립 릴리스 경로로 지정하세요. 기본 개발 경로는 이 저장소의 형제 `../wiki-filter-extension`이며, 본 저장소 릴리스의 하위 디렉터리를 사용하지 않습니다. 배포할 때 기존 Compose project·Redis·환경·포트를 보존하고 API 변경만 검증한 뒤 전환합니다.
