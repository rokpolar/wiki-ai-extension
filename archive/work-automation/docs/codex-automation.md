# Codex에서 SFFWiki 문서 자동화

Codex가 조사·본문·Product Record를 작성하고 기존 SFFWiki MCP가 저장·Preview·검증·요청한
게시와 작업 원장을 처리한다. Work와 같은 `prepare_product` / `submit_product` 계약을 쓴다.
Firefox 실행기, 브라우저 화면 자동 조작, 별도 모델 API 키는 필요하지 않다.

## 연결

이 저장소의 `.codex/config.toml`은 `https://sffwiki.org/mcp`를 등록한다. 신뢰한 프로젝트에서
적용되며 다른 MCP 설정은 바꾸지 않는다. `.agents/skills/sffwiki-work`는 플러그인의 공용
스킬을 연결한다. 현재 채팅에 도구가 아직 나타나지 않으면 MCP 연결을 새로 고친다.

```sh
codex mcp get sffwiki
codex mcp login sffwiki --oauth-client-registration dcr --scopes wiki:read,wiki:write
```

로그인은 SFFWiki의 HTTPS 로그인 화면에서 직접 완료한다. Work 로그인 토큰을 복사하거나
위키 비밀번호를 프롬프트·설정 파일에 저장하지 않는다. 인증 메타데이터가 403 등으로
차단되면 서버/프록시 접근 설정을 확인하고, 실제 인증·도구 조회가 성공하기 전에는 연결
완료로 보고하지 않는다. 설정 등록만으로 위키 문서가 생성되지는 않는다.

프로젝트 밖에서 쓰려면 플러그인을 설치하거나 같은 서버를 사용자 설정에 등록할 수 있다.

```sh
codex mcp add sffwiki --url https://sffwiki.org/mcp
```

서버 도구가 준비되면 `prepare_product` 응답에서 작업 계약 버전을 확인한다. 현재 계약은
`2026-10-24.1`이다. 같은 계정의 Work/Firefox 실행과 같은 제품을 동시에 처리하지 않는다.

## Excel에서 지정한 분류만 선택

```sh
python3 mac-chat-runner/export_work.py \
  --seed outputs/01a16392-683c-74b1-8d19-a1128fa10e39/sffwiki_expanded_seed.xlsx \
  --category cpu --limit 3 --output /tmp/sffwiki-codex-cpu-3.json
```

`--category`는 `cpu`, `gpu`, `ssd`, `case` 등 서버 분류 이름이며 반복할 수 있다.
`--offset`과 `--limit`는 분류 선택 이후 적용한다. 옵션을 생략하면 기존 내보내기 동작을
유지한다. 출력 파일이 이미 있으면 덮어쓰지 않는다. 기존 실행을 이어받을 때는 원장
`--state`에서 pending만 내보내고, 전송 중/저장 불확실 항목은 먼저 확인한다.

확장 엑셀의 CPU 본문과 수집 사양은 조사 입력이다. 모델별 출처를 연결한 Record를 제출한다. HDD는 독립 hdd 범주를 사용하고 배포용 HDD 틀을 먼저 적용한다.

## Codex 채팅에서 처리

```text
$sffwiki-work로 /tmp/sffwiki-codex-cpu-3.json의 products만 처리해.
각 모델의 사양을 다양한 출처로 조사하고 prepare_product(publication_intent="publish") →
submit_product(mode="publish")로 신규·기존 문서를 게시해. 제품별 Draft ID와 실제 완료 상태를 알려줘.
대표사진도 최대한 찾아 추가하고, 확보하지 못하면 사유를 짧게 보고해.
```

게시까지 요청할 때는 “비공개 초안을 저장”을 “작성해서 위키에 게시”로 바꾼다.
이번 승인된 수집 실행은 게시를 기본으로 한다. 사용자가 초안만 요청하면 draft로 고정한다. 실제 위키 revision을 확인한 결과만 게시
성공으로 기록한다. 통신이 끊기면 같은 준비/제출 키로 저장 결과를 복구한다.
대표사진 확보는 기본 작성 과정에 포함한다. 기존 위키 파일·제조사 자료·재사용 가능한
사진을 조사하고 모델 일치와 사용 권한을 확인한 뒤 실제 문서에 연결한다. 적합한 사진을
얻지 못해도 문서 작성은 계속한다. 세부 절차는 [공용 대표사진 지침](work-automation.md#대표사진을-최대한-확보)을 따른다.

## CLI로 한 번 실행

Codex CLI 로그인과 MCP 로그인을 완료한 같은 Mac에서 실행한다. 사용자의 기본 모델
설정을 사용하며 실제 실행은 Codex 사용량을 소비한다.

```sh
codex --search exec \
  '$sffwiki-work로 /tmp/sffwiki-codex-cpu-3.json의 products만 공식 자료로 조사하고 대표사진도 최대한 찾아 비공개 초안으로 저장해. 제품별 Draft ID와 완료 상태, 사진 포함 여부를 보고해.'
```

장기 진행 상황은 서버의 작업/초안/게시 원장으로 확인한다. Excel의 행 offset이나 모델의
최종 설명만으로 완료 처리하지 않는다. 사용자 요청 없이 주기 실행을 만들지 않는다.

- [Codex MCP 연결 공식 문서](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)
- [Codex 비대화형 실행 공식 문서](https://learn.chatgpt.com/docs/non-interactive-mode)
- [공용 문서 작성·복구 계약](work-automation.md)

## 기존 비공개 초안의 실질적인 보강

작성·보강 요청에서 기존 초안이 발견되면 `draft_id`만 보내 재검증하고 끝내지 않는다.
새 `run_key`로 준비하여 현재 Record hash와 Draft 체크포인트를 읽고, 조사한 사양을 반영한
전체 `record`와 `body_wikitext`를 새 제출 키로 보낸다. 이때 `draft_id`는 생략한다.
서버는 같은 소유자·실행·Record/Draft 버전이 맞는 `awaiting_approval`만 내부적으로 재개하며,
기존 초안을 보존한다. 게시 완료·차단 항목이나 오래된 체크포인트는 재개하지 않는다.
전송 중 응답이 유실되면 같은 키·내용으로 복구한다.

결과는 생성, 내용 보강, 변경 없음/재검증, 차단으로 구분한다. `draft_reported`만으로 새 문서가
작성됐다고 보고하지 않는다. 이전/이후 Record·본문 hash와 Preview를 대조하여 실제 내용이
추가됐는지 확인한다. `TestCPU`, `TestSSD` 등의 명시적 테스트 제목은 제품 검색에서 제외한다.


## 병렬 실행과 수집 데이터

실행·재개·중단 규칙은 [병렬 실행기](codex-collection-runner.md)를 따른다. 새 수집은 기본 3개 작업자로 서로 다른 제품을 처리하고 게시 의도를 원장에 고정한다. 단순 재검증과 실제 본문 보강/게시를 구분한다.

서버는 위키 오류 전 조사 스냅샷을 보존한다. MCP get_collection_dataset은 명시한 제품 최대 20개의 데이터를 반환하고 get_photo_backfill은 사진 보완 대기를 읽는다. 서버에서 JSONL/엑셀 파일을 만들 때는 다음을 사용한다.

```sh
python -m app.cli.export_dataset --owner 계정명 --format jsonl --output /tmp/products.jsonl
python -m app.cli.export_dataset --owner 계정명 --format xlsx --output /tmp/products.xlsx
```

기본은 제품별 최신 스냅샷이며 --history로 이력을 포함한다. 출처·조건·미확인·충돌값을 보존한다. 엑셀은 서버용 OOXML 작성기로 생성하여 별도 데스크톱 런타임을 요구하지 않는다.


비대화형 구독 실행은 [병렬 수집 실행기](codex-collection-runner.md)를 사용한다.
새 실행은 `--mode publish` 또는 `--mode draft`를 명시하고 모델은 `gpt-6.1-sol`로 고정한다.
모드·제품·프로필·프롬프트 본문/해시/버전과 서버 policy/schema/request 해시를 유지한다.
과거 모드 미확인 Firefox 원장은 `runner.py --migrate-legacy --mode ... --account ... --wiki ...`로 명시적으로 이관한다.
기존 전송의 결과가 불확실하면 재전송하지 않으며 구독 CLI도 같은 submission의 읽기 전용 확인만 수행한다.
