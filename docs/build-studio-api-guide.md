# SFFWiki 3D Build Studio API 가이드

3D 모델을 스크립트, AI 코딩 에이전트, Blender에서 직접 검수하고 올리는 방법을 설명합니다. 모델 자체의 제작 규격은 [커뮤니티 에셋 제작 표준](sffwiki-3d-asset-spec.md)을 따르세요.

## 1. 어떤 API를 써야 하나

| 시스템 | 담당 | 인증 | 이런 때 사용 |
|---|---|---|---|
| **MediaWiki API** (`https://sffwiki.org/api.php`) | 위키 문서의 본문, 분류, 편집 이력 | 위키 로그인 세션 | 문서를 읽거나 편집할 때 |
| **Build Studio API** (`https://sffwiki.org/build-studio/api/studio`) | `.glb` 검수, 변환, 제출, 버전 관리 | 개인 API 토큰, 업로드 세션 토큰, 브라우저 세션 | 3D 모델을 만들고 올릴 때 |
| **SFFWiki MCP** (GPT 플러그인) | 대화형 도구. 모델 생성은 Build Studio API를 대신 호출 | 플러그인 로그인 | ChatGPT 안에서 작업할 때 |

모델과 문서는 위키 문서 제목(`wikiTitle`)으로 연결됩니다. 공식 CLI와 Blender 애드온은 Build Studio API만 사용합니다.

## 2. 인증

### 2.1 개인 API 토큰 (`sff_pat_...`)

1. SFFWiki에 로그인한 브라우저로 [Build Studio](https://sffwiki.org/build-studio/?mode=submit)를 엽니다.
2. **3D 모델 올리기** 창의 API 토큰 화면에서 이름, 스코프, 만료 기간을 정해 발급합니다.
3. 토큰 원문은 **발급 직후 한 번만** 표시됩니다. 바로 비밀번호 관리자 등에 보관하세요.

요청에는 `Authorization: Bearer <토큰>` 헤더로 보냅니다. 기본 만료는 90일, 최대 365일이며 계정당 10개까지 만들 수 있습니다(서버 기본 설정 기준).

| 스코프 | 허용 작업 |
|---|---|
| `models:read` | 모델 정보와 버전 기록 조회, 내 제출 조회 |
| `models:validate` | 저장하지 않는 검수 |
| `models:convert` | `.blend`, `.fbx`, `.obj`, `.stl`, `.ply`, `.gltf` → `.glb` 변환 |
| `models:submit` | 제출, 초안 게시와 삭제, 롤백, 내 제출 조회 |

모델 조회는 토큰 없이도 됩니다. 다만 토큰을 보냈다면 유효해야 하고 `models:read`가 있어야 합니다.

### 2.2 업로드 세션 토큰 (`sff_upl_...`)

문서 하나와 카테고리 하나에만 쓸 수 있는 단기 토큰입니다. 유효 시간은 5~60분(기본 15분)입니다. 외부 에이전트에 개인 토큰을 맡기기 싫을 때 사용하세요.

- 발급: `POST /upload-sessions`에 `{ "wikiTitle", "category", "ttlMinutes" }`. 로그인한 브라우저 세션, 서비스 계정, 관리자 토큰으로 발급할 수 있습니다(서비스 계정과 관리자는 `X-Studio-On-Behalf-Of`로 대상 계정 지정). 개인 API 토큰이나 업로드 세션 토큰으로는 발급할 수 없습니다.
- 가능: 지정된 문서와 카테고리의 검수, 변환, 제출, 초안 게시와 삭제, 모델 정보 조회
- 불가: 내 제출 목록(`mine`), 롤백, 토큰 관리 (`403 upload_session_not_allowed`)
- 다른 문서나 카테고리로 요청하면 `403 upload_session_mismatch`입니다. 응답의 `wikiTitle`을 그대로 사용하세요.

CLI와 애드온에서는 개인 토큰과 똑같이 `SFFWIKI_TOKEN`에 넣으면 됩니다.

### 2.3 비로그인 웹 제출 (검수 대기열)

로그인하지 않은 브라우저도 Build Studio 웹 화면에서 `.glb` 파일을 `POST /submissions`로 제출할 수 있습니다. 항상 검수 대기(`pending`)로 접수되고 관리자 승인 후에 공개됩니다.

- 제한: 접속 IP당 시간당 10건, 하루 20건(`429 anon_upload_rate_limited`, `Retry-After` 포함). 비로그인 제출 대기열이 100건 차면 `429 anon_queue_full`입니다. 검수에 실패하거나 중복인 제출도 횟수에 포함됩니다.
- 작성자 이름은 미인증 표시명으로만 기록되며(`verifiedAuthor: false`) 모델 소유권을 주지 않습니다.
- 변환(`/convert`), 서버 검수(`/validate`), 초안(`draft=true`), `mine`, 토큰 관리, MCP는 로그인이 필요합니다(`401 login_required`).
- `GET /me`의 `anonymousUploadAllowed`, `anonHourlyLimit`, `anonDailyLimit`, `canConvert`로 현재 설정을 확인할 수 있습니다. 서버에서 `STUDIO_ALLOW_ANON_SUBMISSIONS=false`로 끌 수 있습니다.

스크립트, CLI, 애드온은 이 경로 대신 개인 API 토큰을 사용하세요.

### 2.4 보안 주의사항

- 토큰은 내 계정으로 모델을 게시할 수 있는 비밀번호입니다. 채팅, 이슈, 커밋, 스크린샷, `.blend` 파일에 넣지 마세요.
- `--token` 인자는 셸 기록과 프로세스 목록에 남습니다. 환경 변수 `SFFWIKI_TOKEN`을 권장합니다.
- 필요한 스코프만, 짧은 만료로, 용도별로 따로 발급하세요.
- 유출이 의심되면 API 토큰 화면에서 즉시 폐기하세요. 계정이 차단되면 토큰도 거부됩니다.
- CLI와 애드온은 토큰을 출력하지 않고, 암호화되지 않은 `http://` 주소(로컬 제외)나 리디렉션된 주소로는 보내지 않습니다.

## 3. 엔드포인트 요약

모든 경로 앞에 `https://sffwiki.org/build-studio/api/studio`를 붙입니다.

| 메서드와 경로 | 기능 | 필요한 권한 |
|---|---|---|
| `GET /me` | 현재 계정, 스코프, 즉시 게시 가능 여부 | 브라우저 세션 또는 유효한 토큰. 토큰 없이 로그아웃 상태여도 200 (`authenticated: false`) |
| `GET·POST /tokens`, `DELETE /tokens/{id}` | 토큰 목록, 발급, 폐기 | 브라우저 세션만 (토큰 불가) |
| `POST /upload-sessions` | 업로드 세션 발급 | 브라우저 세션, 서비스 계정, 관리자 토큰 (개인·업로드 세션 토큰 불가) |
| `POST /validate` | 저장 없는 검수. `file`, `category`, `wikiTitle`(선택) | `models:validate` |
| `POST /convert` | GLB 변환. `file`, `category`, `mountInterface`(선택). 응답은 GLB 바이너리 | `models:convert` |
| `GET /asset-by-page?title=` | 위키 문서에 연결된 모델 찾기 | 공개 |
| `GET /resolve-parts?title=A&title=B` | 여러 문서 제목을 부품으로 변환 (3.1 참고) | 공개 |
| `GET /models/{id}` | 치수, `mountInterface`, `requiredNodes`, 현재 버전, `glbUrl`, `renderJobId`. AIO는 `radiatorGlbUrl`, `radiatorActiveRevision`, `radiatorRevisionCount`도 포함 | 공개 |
| `GET /models/{id}/revisions?slot=` | 버전 기록. `slot`은 `primary`(기본) 또는 `radiator` | 공개 |
| `POST /models/{id}/rollback` | `{ "targetRevision", "note", "assetSlot" }`로 이전 버전 복원. `assetSlot`은 `primary`(기본) 또는 `radiator` | `models:submit` + 승인된 모델 소유자, 또는 관리자 |
| `DELETE /models/{id}?slot=&note=` | 게시된 모델을 공개 카탈로그에서 내리기 (7.2 참고). `slot`은 `all`(기본), `primary`, `radiator` | `models:submit` + 승인된 모델 소유자, 또는 관리자 |
| `POST /submissions` | 제출. `draft=true`면 비공개 초안 | `models:submit`. 비로그인 브라우저는 `.glb`를 검수 대기로만 제출 가능 (2.3 참고) |
| `GET /submissions/mine` | 내 제출 목록. `status`, `limit`, `offset` | `models:read` 또는 `models:submit` |
| `POST /submissions/{id}/publish` | 초안 게시. `{ "note" }`(선택) | `models:submit` + 제출자 |
| `DELETE /submissions/{id}` | 초안 삭제 | `models:submit` + 제출자 |

`glbUrl`과 `previewUrl`은 `/models/...`처럼 도메인 없는 경로일 수 있습니다. `/build-studio`로 시작하지 않는 경로에는 `https://sffwiki.org/build-studio`를 앞에 붙이세요.

`GET /models/{id}`의 `renderJobId`는 지금 제공 중인 `glbUrl`을 만든 렌더 작업입니다. 공식 모델이나 직접 업로드한 모델이면 `null`이고, 롤백하면 되돌린 버전의 작업으로 바뀝니다. 최신 제출의 작업과 다를 수 있습니다.

### 3.1 여러 제목 조회 (`/resolve-parts`)

- `title`을 제목마다 한 번씩 반복합니다. 쉼표가 들어간 제목도 그대로 쓸 수 있습니다. 예: `/resolve-parts?title=A%2CB&title=C`
- 예전 방식인 `titles=A,B`도 동작하지만 쉼표로 나누기 때문에 쉼표가 든 제목은 찾지 못합니다. `title`이 있으면 `titles`는 무시합니다.
- 빈 제목은 건너뜁니다. 남은 제목이 없거나 전체 길이가 2,000자를 넘으면 `422`입니다.
- 응답의 `resolved`는 요청한 제목을 키로 쓰고, 찾지 못한 제목은 `unresolved`에 담깁니다.

### 3.2 렌더 작업 (`POST /render`)

관리자, 서비스 계정, `models:submit` 스코프의 개인 토큰으로 호출합니다.

- `shapes`의 `kind`가 `loft`이면 `size` 대신 `sections: [{ "y_mm": 0, "profile": [[x, z], ...] }, ...]`로 단면을 2~32개 쌓습니다. `y_mm`은 `center` 기준이며 점점 커져야 하고, 각 높이는 ±2000 mm 이내, 전체 높이 차는 2000 mm 이하입니다. 각 단면의 꼭짓점 수(3~64개), 시작 위치에 대응하는 점과 나열 방향을 맞추세요. 반복을 포함해 전체 loft 꼭짓점은 65,536개까지입니다.
- `perf_pattern`, `perf_pitch_mm`, `perf_open_ratio`로 실제 간격의 타공을 만듭니다([규격 3.2](sffwiki-3d-asset-spec.md)). 케이스는 `chassis_layout`(`direct` 또는 `sandwich`)으로 레이아웃을 적습니다.
- 접수된 작업에만 `job_id`가 있습니다. `status: "queued"`면 `GET /render/{job_id}`로 결과를 확인하세요.
- `wait: true`라도 동시에 기다릴 수 있는 요청 수를 넘으면 기다리지 않고 바로 `queued`를 돌려줍니다. 작업은 정상적으로 접수된 상태입니다.
- 대기열이 가득 차면 `429 render_queue_full`(`Retry-After` 포함), 저장 공간이 부족하면 `503 render_storage_unavailable`이며 작업은 만들어지지 않습니다.
- `validation.dimensions`는 위키나 공식 목록에 적힌 치수와 비교한 결과입니다. `match`, `mismatch`(5 mm 초과 차이), `unconfirmed`(적힌 치수 없음), `unknown`(조회 장애) 중 하나입니다. 이 값은 경고일 뿐 `eligible`을 바꾸지 않지만, 회원이 등록할 때는 치수 검증을 다시 하며 차이가 크면 거부합니다.

### 오류 응답

본문은 `{ "detail": { "code", "message", ... } }`이거나 `{ "detail": "설명" }` 형식입니다.

| 상태 | 흔한 원인 |
|---|---|
| 401 | 토큰이 틀렸거나 만료 또는 폐기됨 (`invalid_token`) |
| 403 | 스코프 부족 (`insufficient_scope`), 차단 계정, 소유자 아님 |
| 404 | 모델, 버전, 제출이 없음 |
| 409 | 이미 처리된 초안 (`not_a_draft`), 같은 파일의 중복 제출, 게시할 모델이 불확실함 (`model_target_conflict`, 관리자 승인 전용) |
| 413 | 용량 초과. 기본 제한은 GLB 50 MiB, 변환 원본 30 MiB |
| 422 | 검수 불합격 (`glb_validation_failed`), 잘못된 입력 |
| 429 | 요청 과다. `Retry-After` 헤더가 있으면 그만큼 기다린 뒤 재시도. 비로그인 제출은 `anon_upload_rate_limited`, `anon_queue_full`, 렌더는 `render_queue_full` |
| 503 | 위키나 변환 서버의 일시 장애, 렌더 저장 공간 부족 |

## 4. AI 코딩 에이전트 워크플로우

Codex, Claude Code, Cursor처럼 셸을 쓸 수 있는 에이전트라면 **검수 → 수정 반복 → 초안 → 렌더 검증 → 사람이 3D로 확인 → 게시** 순서를 따르세요. 렌더 검증은 게시 전에 반드시 거쳐야 합니다.

```bash
CLI=prototypes/build-studio/scripts/cli/sffwiki_studio_cli.py
VERIFY=prototypes/build-studio/scripts/checks/verify-studio-render.mjs
TITLE="NVIDIA GeForce RTX 5090 Founders Edition"

# 1. 검수: 종료 코드 0이면 제출 가능, 2면 모델 수정 필요, 그 밖은 요청 오류
python3 "$CLI" --json validate card.glb --category gpu --title "$TITLE"

# 2. 통과하면 미리보기 이미지와 함께 비공개 초안으로 업로드하고 id 확인
python3 "$CLI" --json push card.glb --category gpu --title "$TITLE" --draft --preview hero.webp

# 3. 필수: 실제 Studio 화면에서 렌더 검증. 종료 코드 0이 아니면 게시하지 않음
node "$VERIFY" --json --preview <id> --out-dir ./render-check

# 4. 스크린샷을 확인하고, 사람이 https://sffwiki.org/build-studio/?preview=<id> 에서 확인한 뒤 게시 또는 삭제
python3 "$CLI" publish <id> --note "초기 모델"
python3 "$CLI" discard <id>
```

`?preview=` 화면은 **제출한 계정으로 SFFWiki에 로그인한 브라우저**에서만 열립니다. 실제 케이스에 장착된 모습을 보고 그 자리에서 게시하거나 삭제할 수 있습니다.

### 4.1 렌더 검증 (`verify-studio-render.mjs`)

[`verify-studio-render.mjs`](../prototypes/build-studio/scripts/checks/verify-studio-render.mjs)는 헤드리스 Chrome으로 실제 Studio 화면을 열어 스크린샷을 저장하고 오류를 검사합니다. Node 22 이상과 Chrome(또는 Chromium)이 필요하며 추가로 설치할 패키지는 없습니다.

```bash
node "$VERIFY" --preview <id>                             # 초안. SFFWIKI_TOKEN 필요
node "$VERIFY" --case formd-t1 --case <case_id>           # 게시된 케이스
node "$VERIFY" --dist prototypes/build-studio/dist --case formd-t1   # 로컬 빌드
```

- **실패 조건**: 처리되지 않은 예외, `console.error`, HTTP 400 이상, 요청 실패, 화면에 표시된 오류 메시지, 모델을 끝까지 불러오지 못함, 캔버스 없음, WebGL 컨텍스트 손실, 빈 화면
- **종료 코드**: `0` 통과, `1` 렌더, 네트워크 또는 콘솔 오류, `64` 잘못된 인자 또는 Chrome 없음
- **초안 확인**: `SFFWIKI_TOKEN`에 `models:read`나 `models:submit` 스코프가 있어야 합니다. 토큰은 https://sffwiki.org 또는 루프백 주소에서 해당 초안을 읽는 요청에만 붙습니다. 부품은 기본 케이스에 장착된 모습으로, 케이스는 임베드 뷰어로 단독 표시해 검사합니다(`?preview=` 화면은 케이스 초안을 3D로 바꿔 보여 주지 않습니다).
- **로컬 빌드**: `--dist`는 임시 로컬 서버로 빌드를 열고, API는 `--api-base`(기본 운영 서버)에서 읽기만 합니다. `VITE_BASE`를 지정한 빌드도 열 수 있습니다. 로컬 빌드는 CORS 검사를 끄므로 외부 주소를 여는 `--url`은 별도로 실행하세요.
- Chrome을 찾지 못하면 `--chrome <경로>`나 `CHROME_BIN`으로 지정합니다. 화면 크기, 대기 시간 등 나머지 옵션은 `--help`를 참고하세요.

통과는 화면이 정상적으로 그려졌다는 뜻일 뿐입니다. 형태, 비율, 타공, 색상은 저장된 스크린샷으로 직접 확인하세요.

> **우회 금지**: 모델 등록과 수정은 공식 API나 CLI로만 하세요. 검수나 렌더 검증이 실패해도 SSH로 서버에 접속하거나 서버의 파일, 데이터베이스, 코드를 직접 고쳐서 넘기면 안 됩니다. 검수, 소유권, 버전 기록이 모두 빠집니다. 모델을 고쳐 다시 제출하고, 서버 문제라면 관리자에게 알리세요.

### 4.2 지시문 예시

에이전트에게 줄 지시문 예시입니다.

```text
docs/sffwiki-3d-asset-spec.md 규격으로 card.glb를 만들어라.
sffwiki_studio_cli.py --json validate를 실행해 종료 코드가 2면 validation.checks의 fail 항목을 고치고 다시 검수하라.
종료 코드가 1이나 64면 모델이 아니라 요청 문제이므로 error.message를 확인하고, 429면 retryAfter초를 기다려라.
0이 되면 push --draft --preview hero.webp로 올려라 (hero.webp는 모델 전체가 보이는 256 KB 이하 WebP 이미지).
이어서 verify-studio-render.mjs --json --preview <id>를 실행하고, 종료 코드가 0이 아니면 issues를 고쳐 새 초안으로 다시 올려라.
통과하면 스크린샷을 직접 확인한 뒤 previewUrl과 함께 나에게 알려라. publish는 내가 확인하기 전에 실행하지 마라.
API와 CLI만 사용하라. SSH 접속이나 서버 파일, 데이터베이스 직접 수정으로 우회하지 마라.
토큰은 SFFWIKI_TOKEN 환경 변수에 있다. 값을 출력하거나 파일에 저장하지 마라.
```

## 5. 공식 CLI

[`sffwiki_studio_cli.py`](../prototypes/build-studio/scripts/cli/sffwiki_studio_cli.py) 파일 하나만 있으면 됩니다. Python 3.11 이상이 필요하고 추가로 설치할 패키지는 없습니다.

```bash
read -rs SFFWIKI_TOKEN && export SFFWIKI_TOKEN   # 셸 기록에 남기지 않고 붙여넣기
python3 sffwiki_studio_cli.py me
```

| 명령 | 설명 |
|---|---|
| `me` | 계정과 권한 확인 |
| `info <part_id 또는 문서 제목> [--by-title]` | 모델 정보. ID로 못 찾으면 문서 제목으로 다시 찾음 |
| `pull <part_id> [--radiator] [--unpack] [-o out.glb]` | 현재 게시된 GLB 다운로드. `--unpack`은 Meshopt 압축을 풀어 저장 (`gltfpack` 필요). `--radiator`는 AIO의 라디에이터 (`<part_id>-radiator.glb`) |
| `convert <file> --category <cat> [--mount-interface <iface>] [-o out.glb]` | GLB로 변환 |
| `validate <file.glb> --category <cat> [--title <제목>]` | 검수 |
| `push <file.glb> --category <cat> --title <제목> [--draft] [--preview <이미지>] [--part-id <id>] [--update 또는 --new] [--note <메모>] [--license <라이선스>]` | 제출 |
| `publish <id> [--note <메모>]`, `discard <id>` | 초안 게시, 삭제 |
| `mine [--status draft/pending/approved/rejected] [--limit N] [--offset N]` | 내 제출 목록. `--limit`은 최대 50(기본 20) |
| `revisions <part_id>`, `rollback <part_id> --to <버전> [--note <메모>]` | 버전 기록, 복원. AIO 라디에이터는 둘 다 `--slot radiator` |
| `delete <part_id> [--slot all/primary/radiator] [--note <메모>]` | 게시된 모델을 공개 카탈로그에서 내리기. 확인 질문 없이 바로 실행 |

- **카테고리**: `case`, `mobo`, `gpu`, `cooler`, `aio`(AIO 워터블록), `aio_rad`(AIO 라디에이터와 팬), `ram`, `psu`, `fan_top`, `fan_rear`
- **라이선스**: `CC-BY-4.0`(기본), `SFFWIKI-COMMUNITY`, `CC0-1.0`
- **공통 옵션**: `--url`(`SFFWIKI_STUDIO_URL`), `--token`(`SFFWIKI_TOKEN`), `--json`, `--timeout`. 명령 앞뒤 어디에 써도 됩니다.
- **`--json`**: 결과를 stdout에 JSON으로 출력합니다. 실패하면 `{ "error": { "status", "code", "message", "detail", "retryAfter" } }`입니다.
- **종료 코드**: `0` 성공, `1` 요청 실패, `2` 검수 부적합(`validate`만), `64` 잘못된 인자
- **덮어쓰기**: `pull`과 `convert`는 `-o` 없이 실행하면 기존 파일을 덮어쓰지 않습니다. `--force`로 허용할 수 있습니다.
- **미리보기**: `push --preview hero.webp`는 카탈로그에 표시할 이미지를 함께 보냅니다. WebP(`.webp`)는 256 KB(262,144바이트), JPEG(`.jpg`, `.jpeg`)는 약 26 KB까지 됩니다. 렌더 작업이 만든 `preview.webp`는 보통 그대로 보낼 수 있습니다. 맞지 않으면 업로드하지 않고 종료 코드 `1`로 끝납니다. 생략하면 게시할 때 서버가 자동으로 만들 수 있습니다.
- `push`에 `--draft`를 빼면 권한에 따라 **즉시 게시**될 수 있습니다.

## 6. Blender 애드온

### 설치

1. [`sffwiki_studio_addon.py`](../prototypes/build-studio/scripts/blender/sffwiki_studio_addon.py)를 내려받습니다.
2. Blender의 **편집 > 환경설정 > 애드온 > 디스크에서 설치**(Install from Disk, 4.0~4.1은 Install)로 파일을 고르고 활성화합니다.
3. Blender 4.2 이상에서는 **환경설정 > 시스템 > 네트워크**의 온라인 액세스를 허용합니다.
4. 3D 뷰포트에서 `N`을 눌러 **SFFWiki Studio** 탭을 열고 API 토큰을 입력합니다.

토큰을 비워 두면 `SFFWIKI_TOKEN` 환경 변수를 사용합니다. 입력한 토큰은 `.blend`가 아니라 Blender 환경설정 파일에 **평문으로** 저장되므로 공용 PC에서는 환경 변수를 쓰세요.

### 사용

1. **모델 가져오기**: 부품 ID를 넣으면 게시된 모델을 현재 씬에 추가하고 문서 제목과 카테고리를 채웁니다. **빈 씬에서 시작하세요.** `mate_primary`가 이미 있으면 새 노드가 `mate_primary.001`로 바뀌어 검수에 실패하며, 이 경우 경고가 표시됩니다.
2. **검수**: 씬을 표준 옵션(GLB, +Y Up, extras 포함, 모디파이어 적용, 조명과 카메라 제외)으로 내보내 서버에서 검사하고 결과를 패널에 표시합니다.
3. **초안 업로드**: 기본값은 초안입니다. **3D 프리뷰 열기**로 확인한 뒤 브라우저에서 게시하세요. 초안 옵션을 끄면 확인 창을 거쳐 바로 제출합니다.

**선택한 것만 내보내기**를 켜면 메시와 함께 `mate_primary`, `socket_*`, `port_*` Empty도 선택해야 합니다.

게시된 모델은 대부분 Meshopt로 압축되어 있습니다. 이 압축을 읽지 못하는 Blender 버전에서는 가져오기가 안내 메시지와 함께 실패하므로 최신 버전을 사용하세요(5.3에서 동작 확인). 다시 내보낸 파일은 압축이 풀려 게시본보다 커지므로 업로드 용량 제한에 유의하세요.

## 7. 게시, 수정 보호, 버전 관리

`push`(초안 제외)와 `publish`의 결과는 계정과 대상 모델에 따라 달라집니다. 응답의 `status`로 확인하세요.

| 대상 | 승인된 회원 | 가입 승인 대기 회원 |
|---|---|---|
| 모델이 없는 부품 (신규) | 즉시 게시 (`approved`) | 검수 대기 (`pending`) |
| 현재 버전을 내가 올린 모델 | 즉시 게시 | 검수 대기 |
| 공식 시드 모델, 다른 회원의 모델 | 관리자 검수 대기 (`pending`) | 검수 대기 |

- 어떤 경우든 검수를 통과하지 못한 파일은 제출할 수 없습니다.
- 게시할 때마다 모델의 버전 번호가 1씩 늘어나고 이전 버전은 보존됩니다. `revisions`로 확인할 수 있습니다.
- `rollback --to 2`는 기록을 지우지 않습니다. 2번 버전의 내용을 **새 버전으로 다시 게시**합니다.
- 롤백은 현재 버전의 소유자 중 가입이 승인된 회원(승인 대기 제외)과 관리자만 할 수 있습니다. 아니면 `403 not_model_owner`입니다.
- 위키 문서의 이름을 바꿔도 모델, 버전 기록, 소유자는 새 제목으로 이어집니다. 문서를 확인할 수 없는 동안에는 즉시 게시하지 않습니다.
- 대문과 후기 문서, 일반 문서가 아닌 이름공간에는 모델을 등록할 수 없습니다.
- 초안은 카탈로그와 공개 목록에 나타나지 않으며 제출자와 관리자만 볼 수 있습니다.

### 7.1 AIO 워터블록과 라디에이터

AIO 쿨러는 문서 하나, 부품 하나에 모델이 둘입니다. 워터블록은 `aio`, 라디에이터와 팬은 `aio_rad`로 **같은 문서 제목**에 각각 제출합니다. 순서는 상관없습니다.

- 카탈로그에서는 한 부품의 `glbUrl`(워터블록)과 `radiatorGlbUrl`(라디에이터)로 함께 제공됩니다. 라디에이터를 올려도 워터블록의 모델, 미리보기, 치수, `mountInterface`(`cooler.cpu.v1`)는 바뀌지 않습니다.
- 라디에이터의 `mountInterface`는 `rad.120.v1`, `rad.140.v1`, `rad.240.v1`, `rad.280.v1`, `rad.360.v1`, `rad.420.v1` 중 하나입니다. 문서의 쿨러 치수는 워터블록 기준이므로 라디에이터 검수에서는 비교하지 않습니다.
- 버전 번호, 소유자, 롤백은 서로 독립입니다. 한쪽을 게시하거나 되돌려도 다른 쪽 버전은 그대로입니다.
- 나머지 한쪽을 새로 추가할 때는 이미 있는 쪽의 소유자만 즉시 게시됩니다. 공식 시드 모델이나 다른 회원의 AIO에 추가하면 관리자 검수를 거칩니다.
- `GET /asset-by-page`는 워터블록 모델을 찾습니다. 라디에이터만 게시된 문서는 `found: false`이며, `GET /wiki/verify?title=&category=aio_rad`의 `hasExistingModel`로 확인합니다.

### 7.2 모델 삭제

`DELETE /models/{id}`는 위키 문서를 그대로 두고 3D 모델만 공개 카탈로그에서 내립니다. 게시된 파일과 버전 기록은 감사와 복원을 위해 남으며, 이미 배포된 GLB의 직접 URL도 계속 열립니다.

- **회원**: 현재 버전을 직접 올린 커뮤니티 모델만 삭제할 수 있습니다. `slot=all`이면 있는 쪽을 모두 소유해야 하며, 아니면 `403 not_model_owner`입니다. 공식 모델 위에 올린 것이었다면 공식 모델이 다시 제공됩니다.
- **관리자**: 공식 모델을 포함해 모든 모델을 삭제할 수 있고, 다른 모델이 대신 나타나지 않습니다.
- **응답**: `{ "partId", "removedSlots", "unlistedFromCatalog", "previousRevisions", "note" }`. `unlistedFromCatalog`가 `false`면 공식 모델이 다시 제공되는 상태입니다.
- **복원**: 관리자가 이전 버전으로 롤백하거나, 승인된 회원이 새 모델을 게시하면 다시 공개됩니다. 관리자가 삭제한 제품도 마찬가지입니다.
- **오류**: 공개된 모델이 없으면 `404`, 문서와 함께 삭제하는 작업이 진행 중이거나 그사이 새 버전이 게시되면 `409`입니다.

### 7.3 케이스·부품 커스텀·투톤 색상 팔레트

케이스와 부품(시스템 팬, CPU 쿨러, AIO, 그래픽카드, RAM, 파워, 메인보드) GLB의 `mate_primary.extras`에 `finishes`(1~16개)와 선택 `fixedParts`(0~8개)를 포함하거나, 이미 게시된 모델에 `PUT /models/{id}/finishes`를 호출하면 백엔드 코드 수정이나 재배포 없이 즉시 공식 색상·투톤 팔레트가 카탈로그에 반영됩니다.

- 각 색상 항목은 `label`과 `albedoHex`(`#rrggbb`)가 필수이며, `id`(생략 시 자동 슬러그), `swatchHex`, `secondaryHex`(투톤 내부·프레임 색), `railHex`, `metalness`(0~1), `roughness`(0~1), `isTwoTone`, `secondaryMetalness`(0~1), `secondaryRoughness`(0~1, 생략 시 기본 질감 공유)을 선택적으로 지정합니다.
- GLB 내 `SFF_Case_Primary` 재질은 `albedoHex`로, `SFF_Case_Secondary` 재질은 `secondaryHex`로, `SFF_Case_Fixed_*` 재질은 색상 변경과 무관하게 유지됩니다.
- 부품은 선택적으로 `SFF_Part_Primary`(`albedoHex`), `SFF_Part_Secondary`(`secondaryHex`), `SFF_Part_Accent`(포인트 색상, `railHex`)를 색상 변경 재질명으로, `SFF_Part_Fixed_*`를 고정색 재질명으로 사용합니다.
- `finishes[0]`은 GLB에 제작된 원래 외관을 나타내므로 색상 값을 GLB의 실제 재질과 맞추세요. **부품**은 이 항목을 선택하면 다시 칠하지 않고 GLB 재질을 그대로 표시하며, 나머지 항목(`finishes[1]`부터)만 모델 색을 바꿉니다. **케이스**는 첫 항목도 `SFF_Case_Primary` / `SFF_Case_Secondary` 재질에 적용되므로, 값이 다르면 기본 외관부터 GLB와 달라집니다.
- 우선순위는 `PUT /models/{id}/finishes` 오버라이드 → GLB `mate_primary.extras.finishes` → 위키 인포박스/규칙 순입니다. `{ "clear": true }`를 보내면 API 오버라이드를 해제합니다.
- **권한**: 커뮤니티 모델 소유자 또는 관리자(`models:submit`). 소유자가 아니면 `403`입니다.

### 7.4 대상 모델이 불확실한 승인 (관리자)

문서 이동, 넘겨주기, 비슷한 제목 때문에 어느 모델에 게시할지 확실하지 않으면 `POST /submissions/{id}/approve`가 `409 model_target_conflict`를 돌려줍니다. 응답의 `reason`과 `candidates`를 확인하고, 게시할 모델 ID를 `{ "targetPartId": "..." }`로 지정해 다시 승인하세요. 후보에 없는 ID는 `422 invalid_model_target`입니다.

## 8. 서버 운영

| 경로 | 확인하는 것 |
|---|---|
| `GET /livez` | 프로세스가 응답하는지만 확인합니다. 재시작 여부는 이 경로로 판단하세요. |
| `GET /readyz` | 설정, 로컬 데이터베이스 읽기, 렌더러 상태를 확인합니다. 준비되지 않았으면 `503`이고 `checks`에 `unavailable` 항목이 표시됩니다. 외부 요청이나 데이터 변경은 하지 않습니다. |
| `GET /health` | 카탈로그와 저장된 견적 수 등 기존 요약입니다. 응답 필드는 그대로입니다. |

렌더러는 선택 구성이라 기본값에서는 꺼져 있어도 `/readyz`가 `200`입니다. 렌더러가 꼭 필요하면 `STUDIO_READYZ_REQUIRE_RENDERER=true`로 설정하세요.

| 환경 변수 | 기본값 | 설명 |
|---|---|---|
| `STUDIO_TRUSTED_PROXY_CIDRS` | 없음 | `X-Real-IP`를 믿을 프록시의 IP 또는 CIDR. 쉼표로 구분합니다. 예: `10.9.0.7,192.0.2.0/28`. 루프백과 Docker 브리지 게이트웨이는 항상 포함됩니다. 모든 주소(`/0`)나 잘못된 값이면 서버가 시작되지 않습니다. |
| `STUDIO_RENDER_MAX_QUEUED` | 16 | 끝나지 않은 렌더 작업의 최대 개수 |
| `STUDIO_RENDER_WAIT_SLOTS` | 4 | 렌더가 끝날 때까지 기다릴 수 있는 동시 요청 수 |
| `STUDIO_JOBS_MIN_FREE_MB` | 512 | 작업 볼륨의 여유 공간이 이보다 적으면 새 작업을 받지 않습니다. |
| `STUDIO_REVIEW_WORK_SLOTS` | 2 | 동시에 처리할 승인 작업(최적화, 미리보기, 업로드) 수 |
| `STUDIO_ADMIN_FAILURE_RATE_LIMIT_PER_MIN` | 10 | IP당 틀린 관리자 토큰 허용 횟수. 올바른 토큰은 제한하지 않습니다. |
| `STUDIO_CATALOG_MAX_STALE_SEC` | 21600 | 제품 목록 조회가 실패할 때 마지막 정상 목록을 대신 쓰는 최대 시간 |

- 유효한 서비스 토큰과 `X-Studio-On-Behalf-Of`가 함께 있는 요청은 MCP 서버의 IP가 아니라 해당 위키 계정별로 요청 수를 셉니다. 헤더만 있고 토큰이 틀리면 IP 기준입니다.
- 정리할 수 있는 렌더 작업은 API 컨테이너에서 `python -m app.services.job_diagnostics [최소 경과 일수]`로 확인합니다. 목록만 출력하고 아무것도 지우지 않습니다. 제출이 참조하는 작업, 끝나지 않은 작업, 최근 작업은 제외합니다.
- 승인이 도중에 실패하면 이미 저장된 파일 이름을 경고 로그로 남기고 파일은 지우지 않습니다.
