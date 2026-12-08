# 코드베이스와 문서의 생명주기

## 확인된 사실

분석 기준은 `wiki-ai-extension`의 `0b9aa8c2d84beb69ca8e6389ea3881cc25857314`이다. 공개 답변의 근거는 MediaWiki 페이지의 특정 revision이다. 계정별 조사 Record, 비공개 초안, 게시 영수증은 각각 작성자가 조사한 내용, 검토 중인 글, 과거 게시 성공을 증명한다. 같은 제품을 가리켜도 현재 공개 본문과 다를 수 있다. [구조 개요](../architecture.md) · [게시 계약](../publication.md)

### 실행 경계

| 구성 | 구현과 책임 |
|---|---|
| 웹 작업공간 | `app.main:app`의 FastAPI가 React/Vite SPA와 계정별 초안 API를 제공한다. `GET /api/mcp-drafts`, `GET /api/mcp-drafts/{draft_id}`는 비공개 작업공간용이다. [진입점](../../backend/app/main.py) · [라우트](../../backend/app/api/mcp_drafts.py) · [프런트엔드](../../frontend/package.json) |
| MCP | `app.mcp_server.main:app`이 별도 프로세스로 OAuth와 도구를 제공한다. 언어 모델은 연결된 클라이언트에서 동작한다. 서버는 Wiki·출처 조회, 검증, 저장과 게시를 수행한다. [등록 코드](../../backend/app/mcp_server/tools/__init__.py) · [도구 계약](../mcp-tools.md) |
| 인프라 | Compose의 API와 MCP가 SQLite 볼륨을 공유한다. Redis는 세션·OAuth·제한 등에 쓰인다. Python 3.11, FastAPI/Pydantic, mwclient, mwparserfromhell, requests, Node/React/Vite가 주요 구성이다. [Compose](../../docker-compose.yml) · [Python 의존성](../../backend/requirements.txt) |
| 사이트와 필터 | 별도 사이트 저장소의 Compose에는 MediaWiki와 MariaDB가 선언되어 있다. 별도 filter 서비스의 `/api/templates`, `/api/group/{template}`은 부품군·패싯·제품 읽기 모델을 제공한다. 템플릿 사용 페이지와 wikitext를 수집해 계산한 결과여서 원문과 캐시 시점이 다를 수 있다. 로컬 대조 기준 `37d092134ff8db6e2a63d5bf005206da72fc4e9e`. [사이트 구성](https://github.com/rokpolar/sffwiki/blob/37d092134ff8db6e2a63d5bf005206da72fc4e9e/infra/sffwiki/docker-compose.yml) · [필터 API](https://github.com/rokpolar/sffwiki/blob/37d092134ff8db6e2a63d5bf005206da72fc4e9e/filter/backend/main.py) |

### 저장소와 식별자

확장 서버는 `sqlite3.Row`와 직접 작성한 SQL을 사용한다. Pydantic 입출력 모델과 `PageSnapshot` dataclass는 ORM 엔티티가 아니다. MediaWiki 코어의 논리 관계는 페이지 → 여러 revision → slot의 본문이며 제목·분류 링크·리디렉션은 변할 수 있다. 운영 DB의 물리 스키마를 조사하지 않고 API의 `pageid`, `revid`, `parentid`, `slots.main`을 확인했다. [SQLite 연결](../../backend/app/storage/db.py) · [DDL](../../backend/app/storage/schema.py) · [PageSnapshot](../../backend/app/integrations/mediawiki/revisions.py) · [MediaWiki 스키마](https://www.mediawiki.org/wiki/Manual:Database_layout)

| SQLite 테이블 | 키·내용과 관계 |
|---|---|
| `product_records`, `product_record_history`, `product_identity_aliases` | 현재 Record는 `(product_id, owner)`에 JSON, 위키 제목·revision·인포박스 해시를 보관한다. 이력은 `(owner, product_id, record_hash)`, 별칭은 `(owner, legacy_id)`로 canonical ID를 연결한다. |
| `drafts`, `draft_versions`, `draft_approvals`, `draft_publish_attempts` | 초안마다 소유자, wikitext, content hash와 base revision이 있다. 새 버전은 새 draft ID에서 부모 ID를 가리킨다. 승인은 내용·계정에 결합하고 게시 시도는 별도로 추적한다. |
| `document_preparations`, `document_validations`, `document_submissions`, `document_publications` | 준비 키는 계정·위키·run·제목에 결합한다. 검증 요약은 준비 ID, 제출 재시도는 준비 ID와 request key, 게시 영수증은 제출 ID로 연결한다. 영수증에는 revision·URL·본문 해시가 있다. |
| `dataset_snapshots`, `dataset_outcomes` | `capture`는 소유자·제품·Record·본문·메타데이터로 내용 기반 snapshot ID를 만든다. `finish`는 snapshot에 결과를 추가한다. 게시 전 또는 실패한 조사도 존재한다. `export_rows`의 products/facts/body/sources/images/results는 이 데이터의 투영이다. [구현](../../backend/app/dataset/dataset.py) |
| `source_snapshots`, 이미지·요청 기록 | 외부 출처의 요청/최종/canonical URL, 조회 시각, HTTP 상태, 내용 해시, 잘림 여부 등은 별도의 관찰 기록이다. 제품 페이지 revision과 수명이 다르다. |

제품의 제조사·모델·별칭은 Record의 identity 속성이다. 제조사 마스터 테이블에 대한 FK는 이 확장 스키마에서 확인되지 않는다. `canonical_product_id`는 카테고리와 정규화된 제조사·모델로 후보 ID를 만들 수 있으나 원본 페이지의 영속 ID와 용도가 다르다. 한 제품 문서에는 여러 하드웨어 revision, 구성, SKU, 출처가 담긴다. 후기 제목은 첫 경로 이후 정확히 `후기`인 구성요소로 식별한다. 제품명 자체의 슬래시는 유효하다. 템플릿을 쓰는 부품군과 여러 개가 붙을 수 있는 위키 분류 링크도 별개다. [정규화](../../backend/app/products/normalize.py) · [제목 규칙](../../backend/app/core/titles.py) · [projection 계약](../product-projection.md)

### 부품군별 필드

`CATEGORIES`가 Record 필드·타입·단위·틀 이름·표시 순서·복합 매핑을 정의한다. 아래는 탐색에 필요한 대표 칸이다. 전체 매핑과 filter 전용 필드는 코드가 기준이다. [schema.py](../../backend/app/products/schema.py) · [틀별 설명](../infoboxes.md) · [공유 계약](../../shared/product_projection.json)

| category / 틀 | 사양 예와 해석 단위 |
|---|---|
| case / Case | 부피 L, 사이즈 mm, CPU 높이와 GPU 크기는 장착 구성별 한계 |
| motherboard / Motherboard | 소켓, 칩셋, DDR 버전, 폼팩터, M.2 |
| modt / MoDT | 탑재 프로세서, TDP W, 보드 크기, 메모리 슬롯 |
| cpu_cooler / CPU쿨러 | 냉각 방식, 높이, 소켓 호환, 수냉 라디에이터 |
| fan / Fan | 팬 크기, 팬속도, 최대풍량·풍압·소음, 커넥터 핀 |
| psu / PSU | 정격 출력 W, 폼팩터, 커넥터, 80PLUS |
| gpu / GPU | 칩셋명, 메모리, 보드 크기, TDP, 권장 파워 |
| cpu / CPU | 소켓 규격, 코어/스레드, 클럭 GHz, TDP W |
| ram / DRAM | 키트 용량 GB, 전송률 MT/s, 타이밍, SKU별 조합 |
| ssd / SSD | 용량별 읽기/쓰기 MB/s, 내구성 TBW, 방열판 옵션, SKU 가격 |
| hdd / HDD | 용량 GB, 회전 속도 RPM, 기록 방식, 연간 작업 부하 TB/year |
| accessory / 잡템 | 종류·설명 등 제품별 자유도 높은 칸 |
| laptop / Laptop | 프로세서, 메모리, 배터리 Wh, 충전 전력 W, 무게 kg |
| minipc / MiniPC | 프로세서, 저장장치, TDP W, 크기·무게 |
| monitor / Monitor | 대각선 in, 해상도, 최대 주사율 Hz, VESA 규격 |
| tablet_pc / TabletPC | 화면 비율, 주사율, 터치·펜, 배터리 표기, 무게 g |

`정규화 사양`에는 nowiki JSON이 들어갈 수 있다. `wiki_record.read`는 표시 칸·해시·revision별 인포박스를 검사하고, 수동 편집이나 구형 문서에서 복구 가능한 값과 `unresolved_fields`를 구분한다. `SKU 사양`, 공통 `fields`, 조건부 `configurations`, 하드웨어 `revisions`의 범위를 유지해야 한다. [공개 문서 판독](../../backend/app/products/wiki_record.py) · [하드웨어 버전 처리](../../backend/app/products/revision_boxes.py)

### 조회와 변경 경로

| 동작 | 진입점과 보장 범위 |
|---|---|
| 제목·목록 검색 | MCP `search_wiki_pages`의 단순 모드는 `list_page_titles`가 Wiki 검색과 prefix 열거를 합쳐 정확·접두·단어 일치를 정렬하고 본문만 맞은 결과를 제외한다. 확장 모드는 `products.catalog.search`가 카테고리·날짜·제조사·cursor를 처리한다. 제조사 조건은 제목 접두어 기반이다. `get_category_statistics`는 템플릿 transclusion·생성 로그를 사용하고 300초 캐시한다. [도구](../../backend/app/mcp_server/tools/wiki_read.py) · [페이지 목록](../../backend/app/integrations/mediawiki/pages.py) · [카탈로그](../../backend/app/products/catalog.py) |
| 제품 식별 | `find_matching_product_pages` → `find_product_pages` → `score_candidate`. 모델·제조사·별칭·SKU와 판별 규칙, 직접 제목 읽기와 제한된 검색을 조합한다. 제목 인덱스 10,000건·후보 100건 상한 및 부분 실패가 있어 `complete`를 확인한다. [검색](../../backend/app/products/search.py) · [점수화](../../backend/app/products/match.py) |
| 근거 문서 읽기 | MCP `get_wiki_page(include_product=true)`는 현재 원문, 절, page ID·revision 및 product 또는 product_error를 반환한다. 내부 `get_page_snapshot(revision_id=...)`은 과거 판본을 읽는다. `get_pages_wikitext`, `read_pages_for_audit`는 50제목까지 묶는다. 생성 코퍼스 열거에는 상한과 continuation을 구분해야 한다. [snapshot](../../backend/app/integrations/mediawiki/revisions.py) · [배치](../../backend/app/integrations/mediawiki/pages.py) |
| 보조 읽기 | `get_product_schema`, `get_wiki_template`, `audit_wiki_pages`는 스키마·틀·감사에 쓰인다. `get_collection_dataset`은 연결 소유자의 명시적 제품 ID 1~20개를 받는다. read-only 도구 annotation과 물리적인 DB 무쓰기는 별도다. `export_rows`는 `connect()`와 초기화 경로를 사용한다. [데이터셋 도구](../../backend/app/mcp_server/tools/dataset.py) · [구현](../../backend/app/dataset/dataset.py) |
| 생성·수정·버전 | `prepare_document → validate_document → submit_document`가 후보와 해시에 결합한다. draft는 비공개 저장, publish는 권한·revision 확인 후 위키에 쓴다. `create_page`의 createonly, `update_page`의 baserevid/nocreate, 게시 후 실제 revision 확인 및 불확정 시도 대사가 있다. 웹 초안 편집도 새 버전·재검증을 거친다. [파이프라인](../../backend/app/documents/pipeline.py) · [위키 쓰기](../../backend/app/integrations/mediawiki/revisions.py) |
| 이동·삭제·후기 | `move_wiki_page`, `delete_wiki_page`는 대상 ID·base revision과 계정 권한을 검사한다. 삭제 후에도 로컬 영수증이 남는다. `submit_review`는 제품에 연결된 사람의 후기 페이지를 작성한다. 위키에서 직접 한 편집도 공개 revision을 바꾼다. [도구](../../backend/app/mcp_server/tools/direct.py) · [이동](../wiki-page-move.md) · [삭제](../wiki-page-delete.md) |

## 가정

초기 사용자는 익명 독자이며 답변은 공개된 SFFWiki 판본을 기준으로 한다. 제조사 원문까지 검증하는 작업에는 별도 자료 수집·권리·적용 모델 검토가 필요하다.

## 권고

본문·사양 추출은 기존 판독기를 재사용하고, 평가 시점에는 공개 revision을 고정한다. 제목 탐색과 제품 식별을 각각 기준선으로 평가하면 자연어 본문 검색이 추가로 해결하는 질문을 측정할 수 있다.

## 미결 질문

일반 문서와 후기를 어느 단계부터 답변 근거로 허용할지, 필터 서비스와 공유할 계약 버전을 누가 관리할지 결정해야 한다.

## 알려진 한계

코드와 옆 저장소의 설정은 체크아웃 시점의 증거다. 배포 커밋, DB 물리 인덱스, 실제 MCP 클라이언트 권한, 캐시 적중률은 확인하지 않았다. 공개 익명 API 실측 범위는 [데이터 분석](data-analysis.md)에 있다.
