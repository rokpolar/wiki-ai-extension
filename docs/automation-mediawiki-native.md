# 문서 자동화와 MediaWiki 원본

기준은 운영 `0.11.0 / bbca611e1e12`다. 새 서버 계약은 `0.12.0`, 실행기 계약은 `2026-10-25.1`이다. 제품 정책·스키마와 기존 Work 계약 버전은 유지한다.

## 실행 경로

아래 세 실행기는 명시적 제품 목록·고정 모드의 자동화 계약이다. 일반 ChatGPT Web 대화의
문서 생성·수정은 [Web 공개 게시 흐름](web-document-publication.md)을 사용하며,
`prepare_document → validate_document → submit_document → get_document_submission`으로
검토용 Draft 없이 완료한다. Firefox 배치 실행의 기존 고정 모드와 Record 계약은 유지한다.

| 경로 | 실행기 | 시작·중단·복구 |
|---|---|---|
| GPT Web | `automation/run.py web` → Firefox 일반 Chat | 로컬 장부를 만들고 확장 기능에서 시작·중단한다. 전송 결과는 서버 receipt와 대조한다. 불확실한 행은 재전송하지 않고 `--reconcile`로 먼저 조회한다. |
| GPT Work | `automation/run.py work` → 제품 JSON·Work 프롬프트 | Work가 원격 MCP를 직접 호출한다. 중단하면 새 제품 배정을 멈추고 기존 preparation·제출 키로 상태를 조회한다. |
| Codex | `automation/run.py codex` → 병렬 실행기 | 기본 작업자 3개다. Ctrl+C 뒤 같은 `--run-dir --resume`으로 복구한다. 모델의 최종 설명은 완료 근거가 아니다. |

공통 제품 목록 예시:

```json
{"mode":"draft","run_key":"trial-20261025","draft_backend":"mediawiki","account":"실제 위키 계정","wiki":"https://sffwiki.org","products":[{"category":"case","manufacturer":"SilverStone","model":"SG13"}]}
```

```sh
python3 automation/run.py web --input products.json --state outputs/web.json --prepare-only
python3 automation/run.py web --state outputs/web.json
python3 automation/run.py web --state outputs/web.json --reconcile
python3 automation/run.py work --input products.json --output outputs/work-trial --mode draft
python3 automation/run.py codex --input products.json --run-dir outputs/codex-trial --mode draft
python3 automation/run.py codex --run-dir outputs/codex-trial --resume
```

Web는 `--seed` Excel도 지원한다. 경로를 바꾸기 전 전송 중인 작업을 중단하고 서버 결과를 확인한다. Web 장부의 pending 제품은 `mac-chat-runner/export_work.py --state ... --output ...`으로 이관한다. 이 파일은 원래 mode·run_key·계정·저장 방식을 유지한다. 불확실한 전송은 다른 실행기로 새 작업을 만들지 않는다. 같은 제품·run_key의 `prepare_product`는 기존 서버 preparation을 반환한다.

`prepare_product(..., publication_intent="draft"|"publish", draft_backend="mediawiki") → submit_product`가 공통 계약이다. 모드와 저장 방식은 실행 중에 바꿀 수 없다. 원격 MCP 서버는 하나이며 등록 모듈은 `wiki_read_tools`, `source_tools`, `document_tools`, `automation_tools`로 나눈다. 기존 도구 이름·입력은 호환되며 새 사전 점검 입력은 선택 사항이다.

Firefox는 final marker의 submission 참조로 읽기 전용 `/automation/submission-receipt`를 호출한다. prepare가 발급한 불투명 토큰은 해당 preparation의 제출 결과만 읽는다. 계정·제품·모드·run_key·게시 revision을 대조하며 본문·출처·다른 초안 조회나 쓰기는 허용하지 않는다. 토큰은 진단 로그에서 가린다. 이 경로는 nginx에서도 MCP 프로세스로 연결해야 한다.

## 위키 원본과 초안

- 새 초안은 `118:초안`, `119:초안토론`을 사용한다. `초안:<최종 문서 제목>`은 공개 문서다. 기존 비공개 초안은 그대로 보존하며 자동 이관하지 않는다. 기존 입력의 기본 저장 방식도 legacy다.
- 보기·편집·이력은 MediaWiki 화면, 렌더링·Diff는 parse·compare API를 사용한다. 인포박스 수동 편집은 PageForms에 연결한다.
- 검증 당시 초안 revision과 게시 대상 기준 revision을 고정한다. 편집 충돌이 있으면 기존 비교 결과로 게시하지 않는다. 신규 대상에는 createonly, 기존 대상에는 baserevid를 사용한다. 게시 요약에 원본 초안 PermanentLink를 남긴다.
- 공동 본문 편집은 revalidate_wiki_draft로 현재 revision을 다시 검증한다. 사양을 바꾸면 일치하는 출처 있는 Record를 먼저 비교해야 한다. 이전 검증·승인·게시 기록은 보존한다.
- 게시된 값의 원본은 최신 위키 인포박스와 구성·SKU 매개변수다. 정규화 사양은 표시 값 hash가 일치할 때만 사용할 수 있다. 수동 수정 후에는 오래된 정규화 값을 무효화하고 현재 표시 값을 읽는다. 해석이 모호한 복합 값은 원문과 검토 항목으로 반환한다.
- DB의 Product Record와 수집 데이터는 조사·검증 당시 스냅샷이다. 새 실행 응답의 existing_record는 현재 위키 값, research_snapshot은 이전 조사 기록이다.
- Cargo `SFFProductIndex`는 공개 제품 후보 색인이다. 필터는 Cargo와 기본 transclusion 목록을 합쳐 읽고 실제 값은 현재 위키 본문에서 가져온다. Cargo 지연이 최신 수동 사양을 덮어쓰지 않는다. 초안 이름공간은 공개 필터에서 제외한다.

## 외부 자료 수집

기존 fetch 도구는 빠른 HTML 조회를 유지하며 공통 표 추출기를 사용한다. `start_source_extraction(url, page_start=1, render=false, idempotency_key=...)`는 전용 sources 큐에 작업을 등록한다. `get_source_extraction(job_id)`는 소유한 작업의 상태와 근거를 반환한다.

HTML 표·병합 셀·다단 헤더·모델 비교표·dl·반복 항목 블록·JSON-LD·Microdata를 처리한다. 동적 HTML은 render=true로 Chromium을 사용한다. 브라우저 하위 요청도 기존 IP 고정·공개 URL 제한을 통과한다. PDF는 pdfplumber, 스캔·이미지는 Poppler와 Tesseract eng+kor를 사용한다. 별도 LLM API를 호출하지 않는다.

원문 라벨·값·단위, 표·행·열, 모델 열, PDF 페이지와 좌표를 함께 보존한다. OCR 및 여러 모델 열은 검토 대상으로 반환하며 서로 다른 모델·조건의 값을 합치지 않는다. 범주 스키마 연결은 후보 제안이고 검증된 Record가 아니다.

기본 동시 작업 1개, 원본 20MB, PDF 작업당 10쪽, 작업 제한 120초다. next_page가 있으면 같은 URL과 다음 page_start로 새 작업을 등록한다. 크기 제한으로 잘린 결과는 partial이며 근거 전체를 읽었다고 보고하지 않는다. 가입 승인 큐·기존 예약과 분리한다.

```sh
docker compose build source_worker
docker compose up -d source_worker
```

## 서버 검증과 운영 전환

서버의 별도 경로와 compose 프로젝트에서 먼저 검증한다. `tests/native-mediawiki/compose.server.yml`은 새 DB·Redis·체크포인트 볼륨과 loopback 전용 포트를 사용한다. 운영의 환경 파일·DB·이미지 업로드 볼륨을 연결하지 않는다. 검증용 계정·비밀번호는 이 환경에만 사용한다. 실제 ChatGPT 세 호스트 실행과 자동화 어댑터 계약 검사는 구분해서 보고한다.

운영 적용 순서:

1. DB·설정·위키 원문을 기존 백업 도구로 보존한다. 기존 비공개 작업 경로를 유지한다.
2. `sffwiki/config/automation.php`를 LocalSettings에서 불러온다. 118/119가 이미 다른 용도면 설치를 중단한다.
3. `python -m app.cli.install_native_wiki --target <정확한 MW_PUBLIC_URL> --phase declare`의 계획을 확인한 뒤 --apply로 색인 정의를 만든다. 자격 증명은 서버의 MW_NATIVE_USERNAME/PASSWORD 환경으로만 전달한다.
4. 위키 컨테이너에서 `php maintenance/run.php Cargo:cargoRecreateData --table SFFProductIndex`를 실행해 물리 색인을 만든다.
5. installer의 `--phase connect` 계획을 확인한 뒤 --apply로 기존 인포박스에 Cargo와 PageForms를 연결한다. 기존 틀 본문은 보존한다. 새 색인에 한정해 backfill하고 runJobs를 처리한다.
6. 변경 서버·별도 source worker와 receipt 조회 nginx 경로를 적용한다. 소량의 명시적 제품 목록으로 draft/publish·충돌·재시도·사양 수동 수정·RAM SKU·케이스 구성 필터를 검증한다.
7. 필터의 CARGO_PRODUCT_INDEX=true를 활성화한다. 문제가 있으면 false로 기본 위키 목록 조회를 유지한다. 기존 DB·초안·이력과 검증 자료를 삭제하지 않는다.

이 변경은 새 예약과 유료 모델 API를 추가하지 않는다.

## 0.12.0 감사 후속 수정

- 호스트 세션 시작 시 `get_profile(client_tools=실제 노출 목록, mode=고정 모드, draft_backend=고정 저장 방식)`을 호출한다. `expected_tool_contract_hash`로 저장된 정의와 비교할 수 있다. `tool_definition_mismatch`, `insufficient_scope`, 실행 계약 누락을 구분한다. 서버 광고 목록은 클라이언트 노출 증거로 사용하지 않는다. 수집 worker·위키 제품 조회 도구의 노출 여부도 별도로 반환한다.
- `prepare_product`, `submit_product`, `get_product_submission`의 `capability_probe=true`를 실제 호출해 같은 계정·위키·모드·저장 방식·도구 계약 hash를 확인한다. 필수 식별자/키는 빈 문자열을 쓰고 prepare의 모드는 `publication_intent`로 전달한다. probe는 제품 배정·저장·게시를 하지 않는다. Codex 실행기는 세 호출의 도구 이벤트를 검사한다. Web·Work 지침도 같은 절차를 사용한다. 호스트 허용 목록·저장된 정의 자체는 서버 코드로 강제 갱신할 수 없으므로 재연결 후 실제 세션 확인이 필요하다.
- `publication_products`는 게시 시점과 게시 직후 Record hash를 보관한다. 기존 게시 건은 일치하는 확정 attempt 또는 소유자 일치 초안 연결에서 이관하며, Record 본문과 게시 revision이 일치하는 과거 스냅샷이 있을 때만 게시 직후 hash를 복구한다. 제품/Work 조회는 삭제된 초안 본문에 의존하지 않는다. 새 Record 변경이나 새 초안은 과거 게시 이력과 구분한다.
- `published_submission_receipts`는 확정 게시의 최소 receipt를 독립 보관한다. 본문·Preview·조사 자료는 복사하지 않는다. 기존 preparation/제출이 남아 있으면 원래 응답을 우선하고, 정리 후에는 보존 receipt를 계정 또는 기존 불투명 토큰으로 조회한다. 토큰은 hash만 보관한다. 정리 시 두 게시 메타데이터 표와 기존 publications/confirmed attempt를 보존해야 한다. 이미 삭제된 preparation/제출 키·토큰을 추측해 복원하지 않는다. 따라서 과거에 모두 삭제된 receipt 참조까지 새로 만들지는 않는다.
- 문서 snapshot은 MediaWiki `info.fullurl`을 사용하고 지정 revision에는 `oldid`를 붙인다. 로컬 링크 fallback은 경로형이며 편집 URL은 쿼리를 별도 조립한다. `ops/nginx-main-routes.conf.example`의 정확한 `/index.php` 프록시를 운영에 적용해야 기존 쿼리형 링크도 고쳐진다. HTTP 200이어도 요청/최종/정식 URL의 MediaWiki 문서 제목이 다르면 자료 조회는 `target_title_mismatch`로 반환한다. 제목 변경/넘겨주기도 자동으로 같은 제품이라고 확정하지 않는다.
- 실제 T30 제조사 HTML을 줄인 고정 fixture로 반복 div, 빈 머리글 칸, 단위 전용 위젯과 Advanced/Performance/Hybrid 열을 검사한다. 후보는 원문 값·단위·행·열과 mode scope를 유지한다. 범주 매핑 제안과 매핑되지 않은 사실도 반환하며 자동으로 모드별 최댓값을 합치지 않는다. 후보가 없으면 `no_structured_specs`와 다음 수집 경로를 반환하고, HTTP 성공·구조화 상태·템플릿 매핑 상태를 구분한다. JSON-LD 경고를 readable 결과로 덮어쓰지 않는다. 복합 단위를 먼저 인식하고 HTML 주석·비본문 노드는 작성 근거 텍스트에서 제외한다.

이 수정의 로컬 회귀 검사는 운영 배포, nginx reload, 과거 DB 전체 감사 또는 세 호스트의 실제 모델 세션 검증을 대신하지 않는다. 해당 운영 수용 조건은 기존 이슈 #23에서 이어 확인한다.

2026-10-26 검증: 감사 회귀·제품 제출·공용 초안·프로필·자료 추출·Codex 실행기 관련 7개 테스트 파일에서 157개 테스트와 29개 하위 사례가 통과했다. 변경 Python 파일의 Ruff 검사와 diff 공백 검사도 통과했다. 저장소 전체 테스트는 실행하지 않았다. 다운로드한 실제 제조사 HTML에서는 사양 후보 55개, 이 중 세 모드에 속하는 후보 24개를 반환했다. 이 수치는 제품 사실의 독립 검증이나 실제 모델 세션 실행 결과가 아니다.
