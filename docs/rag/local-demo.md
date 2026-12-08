# 로컬 SFFWiki RAG 실행

저장소 루트에서 실행한다. 대표 질문 20개 평가와 같은 색인을 만들려면 공개 위키 판본 1,238개의 목록을 사용한다. 내려받은 원문과 SQLite 색인은 Git에서 제외된 outputs/rag에 저장된다.

```sh
export PYTHONPATH=backend:.
.venv/bin/python -m sffwiki_rag.corpus docs/rag/eval20/revisions.json outputs/rag/eval20-snapshot.json
.venv/bin/python -m sffwiki_rag.index outputs/rag/index.sqlite --snapshot outputs/rag/eval20-snapshot.json
.venv/bin/python -m uvicorn sffwiki_rag.main:app --host 127.0.0.1 --port 8765 --env-file outputs/rag/provider.env
```

현재 로컬 설정 파일은 OpenAI 모델과 키 파일 경로를 지정한다. 새 설치에서 환경 변수를 직접 설정할 때는 실행 명령 끝의 `--env-file outputs/rag/provider.env` 옵션을 생략한다. 6개 판본으로 소규모 색인을 따로 만들려면 `.venv/bin/python -m sffwiki_rag.index outputs/rag/pilot.sqlite --fetch-demo outputs/rag/snapshot.json`을 사용한다.

[로컬 웹 화면](http://127.0.0.1:8765)에서 예시를 누른 뒤 검색한다. JSON API는 POST /v1/queries, 준비 상태는 GET /health다. 질의마다 읽기 전용 SQLite 연결을 열며 원자적으로 교체한 색인 한 세대만 사용한다.

- 슬롯별 쿨러 공간 예시는 FTS5 BM25로 구성 행을 검색한다. 같은 판본·조건에서 슬롯 수가 늘고 높이 한계가 줄어드는 쌍이 필요하다. 없으면 같은 후보의 구성 행을 한 번 더 읽고, 비교가 성립하지 않으면 부분 답변 또는 보류로 끝낸다. JSON 응답과 웹의 검색 과정에 조회한 근거 ID가 표시된다.
- 장착 예시의 숫자와 케이스 이름은 바꿀 수 있다. 배플 미포함 GPU 길이·쿨러 높이만 계산한다. 바로 이어서 “그럼 쿨러만 바꾸면?”을 입력하면 같은 GPU를 유지하는 구성별 쿨러 한계를 보여준다. API 클라이언트는 직전 질문을 previous_question에 전달한다. 세션을 영구 저장하지 않는다.
- 부품군 조건 검색은 고정 판본의 해당 제품군을 모두 조회한다. SKU, 단위, 장착 조건과 측정 축을 확인할 수 있는 사양으로 목록과 계산 결과를 만든다. 일반 문서 검색에서는 OpenAI에 질문과 판본별 근거를 보내 답변과 인용을 생성한다. 서버는 원문의 인용 구절과 수치를 검증하고, 검증에 실패하면 가능한 경우 구조화 사양을 사용한다. 로컬 호환 모델은 원문 발췌를 지원한다.

```sh
# OpenAI. 서버 환경에 OPENAI_API_KEY가 있으면 기본 모델로 연결한다.
# 기존 로컬 JSON 키 파일을 쓰는 경우 다음 변수를 대신 설정한다.
export RAG_OPENAI_CREDENTIALS_FILE="/경로/openai-credentials.json"
export RAG_LLM_MODEL="gpt-6-luna"
```

키 파일 형식은 api_key 문자열 필드가 있는 JSON이다. 서버는 문서 질문과 회수한 근거를 공식 API에 보내고 응답 인용을 원문과 대조한다. 설정 파일에는 키 파일의 경로만 기록할 수 있다. 예를 들어 outputs/rag/provider.env에 설정을 보관했다면 uvicorn 실행 명령 끝에 `--env-file outputs/rag/provider.env`를 붙인다. 로컬 모델은 아래처럼 별도 URL을 지정한다. [OpenAI Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create)

```sh
export RAG_LLM_URL=http://127.0.0.1:11434/v1/chat/completions
export RAG_LLM_MODEL="설치된-모델-이름"
```

위 환경 변수는 서버 시작 전에 설정한다. 모델 설치·다운로드는 실행 절차에 포함하지 않는다. RAG_INDEX로 색인 위치를 변경할 수 있다. API에서 mode는 auto, documents, slot_example 중 하나다. slot_example은 질문을 슬롯별 쿨러 공간 사례 탐색으로 명시하는 옵션이며 product로 대상 제품을 제한할 수 있다. 자동 경로가 지원하지 않는 문장은 일반 문서 검색으로 처리한다.

이 버전은 고정 판본을 읽는 로컬 데모다. 제품군 전체의 존재·부재, 실제 조립 가능성 전체, 위키의 최신 상태를 판정하지 않는다. 공개 서비스에는 삭제 전파, 세션·전역 요청 한도, 평가셋과 운영 부하 검증이 추가로 필요하다. 로컬 질의 실행에는 아래의 시간·호출·동시 처리 한도를 적용한다.

고정 판본 개발 사례 6개를 재생하려면 저장소 루트에서 다음 명령을 실행한다. 상태, 필수 근거의 판본·위치, 수치와 재검색 횟수를 대조한다. 이 질문은 개발에 사용한 사례이며 독립 성능 평가셋은 별도로 구성한다.

```sh
PYTHONPATH=backend:. .venv/bin/python -m sffwiki_rag.evaluate outputs/rag/index.sqlite docs/rag/pilot-cases.json
```

## 대표 질문 20개 재생

로컬 서버를 실행한 뒤 아래 명령으로 새 응답을 저장한다. 10번은 직전 9번을 문맥으로 받는다. 단계별 원본 응답, 기준선과 최종 판정은 [평가 진행 기록](eval20/progress.md)에 있다.

```sh
.venv/bin/python docs/rag/eval20/replay.py outputs/rag/eval20-replay.json
```

## 자연어 질문과 답변 검토

OpenAI를 설정한 auto 요청은 현재 질문과 previous_question을 함께 검색한다. 같은 제품의 본문과 표·품번 근거를 모델에 주고 JSON Schema로 근거 ID와 숫자를 받는다. 서버가 해당 ID의 원문을 연결한다. 다음 호출은 본문이 인용한 행을 받아 제품·측정 축·설치 조건과 질문 충족 여부를 검토한다. 이미 찾은 미인용 근거는 별도 후보로 제공한다. 승인용 ID는 실제 인용에서, 재사용할 ID는 별도 후보에서 골라야 한다. 검토 결과에서 기존 근거 재사용, 추가 자료 검색, 사용자 입력 확인을 구분한다. 누락 근거가 있으면 원 질문에 나온 단서로 최대 8개를 한 번 더 조회한다. 새 답변이 검토를 통과하지 못하면 확인된 부분 답변이나 근거 후보를 반환한다. [인용 재사용 실행 기록](citation-reuse/results.md) GPU 두께 단독 질의는 구조화 GPU 허용 두께가 있는지도 검사한다.

trace에는 search, verify_answer, retrieve_product_details, generation_rejected, missing_axis가 표시될 수 있다. verify_answer.gap과 retrieve_product_details.added_ids에서 재검색 판단과 추가된 근거를 확인할 수 있다. 생성·검토는 최대 네 번의 채팅 모델 호출을 수행하며 각 호출의 읽기 제한 시간은 25초다. 검색 재정렬을 선택하면 채팅 호출 한 번이 추가되고, 의미 검색은 별도 임베딩 호출을 사용한다. 검토 모델의 판단도 오답일 수 있다. 자동 검토만으로 실제 조립을 보장할 수 없다.

[일반화 개선 기록](generalization/progress.md)에 개발 중의 실패와 재실행 결과를 저장한다. holdout20은 이번 수정 과정에서 사용했으므로 추가 평가에서는 개발 사례로 취급한다.

## 사양 필드 검증

OpenAI 생성 요청에는 field_facts를 함께 전달한다. 근거 ID·제품명·사양 필드·값·단위·조건이 연결된 목록이다. 모델이 선택한 claims는 실제 목록의 값과 단위에 일치해야 한다. 해당 필드의 원문은 서버가 반환 근거에 연결한다. trace의 validate_field_claims에서 선택한 내역을 확인할 수 있다.

현재 연결 범위는 구조화 단일 사양·장착 구성, SKU의 용량·속도·메모리 모듈 구성·포장 수량, 팬 본문의 명시적인 3축 치수다. 모델이 선택한 필드와 사용자가 의도한 측정 축이 일치하는지는 추가 검토가 필요하다. 자유 문장 전체의 의미를 이 검사만으로 증명할 수 없다.

하이픈·슬래시·밑줄을 포함한 SKU는 전체 번호로 대조한다. 같은 접두부에서 요청한 변형을 찾을 수 없으면 unknown_sku를 기록하고 needs_clarification을 반환한다. [품번·인용 실호출 기록](sku-citations/results.md) [사양 필드 개발 기록](field-claims/progress.md)에 변경과 실제 재생 결과가 있다.

## 구성별 치수 판정

모델이 decision_mode=dimensions를 선택하면 각 허용 사양 필드와 실제 치수 출처를 코드가 확인한다. 같은 원문과 장착 구성 안에서 축별 여유와 초과량을 계산하고 판정 문장을 작성한다. generation은 verified_constraints, trace에는 evaluate_constraints와 축별 결과가 표시된다.

실제 치수는 지원하는 사양 필드 또는 원 질문의 숫자·단위 구절이어야 한다. 재시도 피드백에만 있는 치수를 사용할 수 없다. CPU 소켓 등 치수 외 조건이 포함된 질문은 설명 경로로 처리한다. 모델의 필드·모드 선택이 올바른지와 요구를 빠짐없이 비교했는지는 별도 의미 검토가 필요하다. 실제 조립 간섭까지 확인한 결과는 아니다.

[구성별 판정 개발 기록](constraints/progress.md)과 [55문항 재생 결과](constraints/results.md)에 동작 범위와 남은 실패를 남겼다.

## 원 질문의 치수 후보

질문의 치수는 서버가 question_measurements 후보로 만들고 생성 모델은 actual_input_id를 선택한다. 현재·직전 질문의 역할과 단위 출처를 보존한다. 숫자에 단위가 붙지 않아도 질문에서 단위를 지정한 경우 이를 적용하고 답변에 표시한다. 지정된 단위가 없는 숫자에서 단위를 임의로 만들지 않는다.

치수 구절 검사에 실패한 재시도는 비교 모드를 유지한다. 현재 질문에 새 치수가 없는 후속 상한 요청은 설명 경로로 처리한다. 동일 실제 치수의 단일 축을 여러 제품에서 비교하면 계산된 여유로 순위를 제시한다. [단위 처리 개발 기록](units/progress.md)과 [65문항 결과](units/results.md)에 개선과 남은 실패를 기록했다.

## 호출 사용량과 거부 사유

각 응답에 request_id와 metrics를 반환한다. metrics에는 함수 처리 지연, 모델 호출 지연 합계, model_calls, usage_reported_calls, usage_complete와 토큰 합계가 있다. 호출 자체가 없으면 토큰은 0이다. 사용량을 보고하지 않은 호출이 있으면 그 부분은 합계에서 제외되고 usage_complete가 false다.

trace의 model_call은 생성·검토 단계, 요청 모델과 제공된 served_model, HTTP 상태, 토큰, 종료 사유와 지연을 기록한다. 타임아웃은 오류 유형만 기록한다. 관측 이벤트에 프롬프트·답변·인증 헤더를 넣지 않는다. 기존 API 결과에는 답변과 회수한 위키 근거가 포함된다.

validate_citations는 인용 검사 결과, attach_citations는 본문에 없던 검증된 선택 근거 ID를 서버가 연결한 기록이다. 별도의 운영 로그 저장소나 비용 계산은 추가하지 않았다. [호출 관측 개발 기록](observability/progress.md)과 [65문항 결과](observability/results.md)에 실측과 한계를 남겼다.

## 검색 방식과 벡터 색인

RAG_RETRIEVAL_MODE는 lexical, dense, hybrid, lexical_rerank, hybrid_rerank 중 하나다. 코드 기본값은 lexical이며 현재 로컬 provider.env는 lexical_rerank다. 정확한 제품·별칭·품번을 식별하면 같은 판본 근거를 확보한다. 나머지 문서 검색은 선택한 검색 방식을 사용한다.

lexical_rerank는 BM25 후보 20개를 읽고 모델이 최대 5개 원문 ID를 재정렬한다. dense는 의미 검색, hybrid는 BM25와 의미 검색 순위의 RRF 결합, hybrid_rerank는 두 후보 집합을 합친 최대 40개를 재정렬한다. 재정렬과 임베딩은 OpenAI API를 사용한다. 오프라인 검색은 lexical로 설정한다.

```sh
.venv/bin/python -m sffwiki_rag.dense outputs/rag/index.sqlite outputs/rag/vectors.sqlite --env-file outputs/rag/provider.env
.venv/bin/python docs/rag/retrieval-experiment/evaluate.py --rerank --output outputs/rag/retrieval-evaluation.json
```

벡터 색인은 원문 버전과 일치해야 한다. 누락·불일치·공급자 오류에서는 키워드 결과로 복귀하고 retrieval_fallback을 남긴다. RAG_VECTOR_INDEX로 파일을 지정할 수 있다. 배치 캐시로 중단 후 이어 만들고 완성된 파일만 교체한다. 현재는 text-embedding-3-small의 512차원 float32 정확 검색을 사용하며 대규모 ANN 성능은 검증하지 않았다.

metrics는 채팅 호출과 embedding_calls·embedding_tokens·embedding_usage_complete를 별도로 표시한다. 검색 실험의 지정 문서 Hit@5와 실제 답변의 충족 여부는 다른 지표다. [검색 방식 비교](retrieval-experiment/results.md)에 불리했던 실험 결과·지연·제품명 매칭 수정과 한계를 남겼다.

## 복합 제품 식별과 계산 후보

카탈로그에서 고유한 짧은 모델명과 하이픈 없는 정확한 품번도 식별한다. 여러 제품을 언급하면 제품별 근거를 확보하며, 기본형과 변형의 이름은 질문 안의 위치를 기준으로 구분한다. resolve_products에서 선택한 판본·품번 근거·모호한 후보를 확인할 수 있다.

모델은 제공된 인용·사양·계산 ID만 선택한다. 질문에 길이·높이·두께가 명시되면 해당 축의 유효한 mm 한계만 계산 후보로 제공한다. 맞는 구조화 한계가 없으면 원문 설명으로 처리한다. 생략된 축이나 제품의 의미까지 이 검사만으로 보장하지는 않는다.

[개선 과정과 실제 응답](entity-resolution/results.md)에 검색을 고친 뒤에도 남았던 계산 축 오류와 최종 확인을 기록했다. 재현할 때는 다음 명령으로 새 결과를 저장한다. 종료코드 0은 실행·해시 확인이며 정확도 자동 채점이 아니다.

```sh
.venv/bin/python docs/rag/entity-resolution/replay.py --output outputs/rag/entity-replay.json
```

전체 운영 준비 상태는 [현행 구현과 검증 범위](status.md)에 있다.

## 질의 실행 한도와 취소

기본값은 RAG_QUERY_TIMEOUT_SECONDS=60, RAG_MAX_PROVIDER_CALLS=6, RAG_MAX_CONCURRENT_QUERIES=4다. 서버 시작 시 읽으며 생성·검토·재정렬·질의 임베딩이 같은 호출 예산을 사용한다. 접수 슬롯이 가득 차면 429, 실행 마감은 504, 공급자 호출 한도는 503으로 응답한다. 오류에는 code·한국어 detail·request_id가 있고 X-Request-ID 헤더와 일치한다.

정상 응답과 접수 이후 오류의 limits에서 예약한 호출 수, 보고된 채팅·임베딩 토큰, 사용량 미확정 호출 수를 확인한다. 시간이 초과돼도 남은 Python 작업이 있으면 슬롯을 유지한다. 연결 종료와 마감은 진행 중인 공급자 통신을 취소한다.

이는 프로세스별 질의 실행 제한이다. 응답 전송, 계정별 요청 한도와 실제 금액 정산, 일괄 색인 구축은 별도 범위다. [실제 TCP 장애와 OpenAI 통합 검증](serving/results.md)에 중간 연결 정리 실패와 수정, 재현 명령, 남은 한계를 기록했다.

관리형 색인에서 공개 메타데이터 대사·삭제 차단을 실행하는 방법은 [관리형 색인 실행과 검증](index-lifecycle/results.md)에 있다. 기존 고정 평가를 재현할 때는 이 문서의 스냅샷 경로를 사용한다.

세션 API를 활성화하는 방법과 기준 턴·중복 요청·만료 계약은 [서버 관리 세션](sessions/results.md)에 있다. 기존 스냅샷 평가 요청은 세션 없이 실행할 수 있다.


## 요청 수신과 익명 접속 한도

질의와 세션 생성 POST의 본문은 최대 16 KiB까지 받으며 수신 시간은 8초다. 로컬에서도 아래 값을 설정하면 접속 네트워크별 질의 20회/분, 세션 생성 5회/분, API 프로세스당 동시 질의 2개를 적용한다.

```sh
export RAG_RATE_LIMIT_DB=outputs/rag/request-rate.sqlite
export RAG_MAX_CONCURRENT_QUERIES_PER_CLIENT=2
```

직접 접속하는 로컬 Uvicorn 명령에는 `--no-proxy-headers`를 지정한다. 공유 카운터, 본문 초과, 동일 접속의 동시 실행 제한과 오류 코드는 [요청 제한 검증](request-limits/results.md)에 기록했다.
