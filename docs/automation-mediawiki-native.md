# 문서 자동화와 MediaWiki 원본

기준은 운영 `0.11.0 / bbca611e1e12`다. 새 서버 계약은 `0.12.0`, 실행기 계약은 `2026-10-25.1`이다. 제품 정책·스키마와 기존 Work 계약 버전은 유지한다.

## 실행 경로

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

`prepare_product(..., publication_intent="draft"|"publish", draft_backend="mediawiki") → submit_product`가 공통 계약이다. 모드와 저장 방식은 실행 중에 바꿀 수 없다. 원격 MCP 서버는 하나이며 등록 모듈은 `wiki_read_tools`, `source_tools`, `document_tools`, `automation_tools`로 나눈다. 기존 도구 이름·입력은 유지한다. prepare에만 선택 입력 draft_backend를 추가했다.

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
