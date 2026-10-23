# filter-extension

sffwiki에 등록된 부품을 **부품군(인포박스 틀)별로 골라 패싯 필터로 비교/탐색**하는 읽기 전용 플러그인.
ai-extension과 동일한 구조(FastAPI 백엔드 + Svelte 프런트 + nginx 서브경로)로 동작한다.

- 공개 URL: `https://sffwiki.org/filter-extension/`
- 백엔드: `127.0.0.1:49216` (nginx가 `/filter-extension/` → 프록시)
- 위키는 **비로그인 MediaWiki API로 읽기만** 한다(편집·업로드 없음).

## 동작 개요

1. `/api/templates` — 부품군(틀) 목록을 자동 탐지한다.
   - 휴리스틱: TemplateData 보유 + `사진`류 이미지 파라미터 + ns0 transclusion ≥ `MIN_TRANSCLUSIONS`.
   - `PART_TEMPLATE_DENYLIST`(후기/부품링크 등)로 제외, `PART_TEMPLATE_ALLOWLIST`로 한정 가능.
2. `/api/group/{template}` — 선택한 부품군의 `{facets, items}` 인덱스(Redis 캐시).
   - `list=embeddedin`으로 문서 열거 → wikitext 배치 조회 → `mwparserfromhell`로 틀 파싱.
   - `product_specs.py`가 치수 축·구성·표준 태그·통화와 가격 기준을 정규화한다. 모델명과 슬롯 수는 길이로 사용하지 않는다.
   - 원문 설명은 `details`에 보존한다. 축이 없는 전체 치수는 임의로 길이로 해석하지 않는다.
   - `facets.py`가 TemplateData 타입 + 관측값으로 패싯을 도출(수치→range, 소수 distinct→tags).
   - 비교 가치가 없는 단발성 필드(1개 제품에만 있는 값)는 자동 패싯에서 제외.
   - 썸네일은 인포박스 `사진` 파일명을 `imageinfo`로 해석, 비면 PageImages로 폴백.
3. 프런트는 인덱스를 한 번 받아 **메모리에서 필터/정렬/검색**을 즉시 적용한다(URL 쿼리에 상태 동기화).

## 부품군별 정교화 (overrides)

`backend/overrides/{틀이름}.json`으로 라벨/단위/위젯/스펙바/정렬을 지정한다(파일 없으면 순수 자동).

```json
{
  "label": "케이스",
  "fields": { "부피": { "widget": "range", "unit": "L" } },
  "card_tags": ["메인보드 호환"],
  "card_metric": "부피",
  "spec_bars": [{ "field": "CPU 높이", "label": "CPU", "unit": "mm" }],
  "sort_default": "부피"
}
```

현재 동봉: `Case.json`(케이스), `GPU.json`(그래픽카드).

## 개발/배포

```bash
# 1) 환경 변수
cp .env.example .env   # MW_SITE_URL / MW_PUBLIC_URL 확인

# 2) 백엔드(+Redis) 기동
sudo docker compose up -d --build

# 3) 프런트 빌드/배포 (docker node로 빌드 → backend/static 복사)
bash scripts/deploy-filter-extension-ui.sh

# 4) nginx에 /filter-extension/ → 127.0.0.1:49216 프록시 추가 후 reload
```

### 캐시 갱신

```bash
# 부품군 하나
curl -X POST https://sffwiki.org/filter-extension/api/group/Case/refresh

# 전체 (cron이 1분마다 호출)
curl -X POST https://sffwiki.org/filter-extension/api/refresh
```

`CACHE_TTL_SEC` 기본값은 **60초(1분)**. 운영 서버는 cron(`ops/filter-refresh.sh`)으로 1분마다
`/api/refresh`를 호출해 위키 신규 문서가 filter-extension에 빠르게 반영되게 한다.

## 테스트

```bash
cd backend
docker run --rm -v "$PWD":/app -w /app python:3.11-slim \
  bash -lc "pip install -q mwparserfromhell pytest pydantic-settings && python -m pytest -q"
```

`tests/`는 파서/정규화/패싯을 고정 fixture로 검증한다.

## 표준화 연동

인포박스 표준화(`../wiki_ai_extension/docs/infobox_standardization_plan.md`)가 진행되어
필드가 수치/통제어휘로 정리될수록, 패싯이 best-effort에서 정밀로 자동 승급된다.
자유 텍스트·깨진 틀도 예외 없이 견디도록 방어적으로 파싱한다.

## 메모리 제품군 / SKU 검색

이 디렉터리는 기존 운영 필터 서비스의 소스를 본 저장소에서 함께 관리하기 위해 가져왔다.
환경 비밀값·운영 캐시·실행 파일은 포함하지 않는다. 기존 환경과 Docker Compose 프로젝트를
재사용하며, 빌드 산출물은 `backend/static`에 직접 만든다.

DRAM은 `4800 / 5600 / 6000 MT/s`를 실제 숫자 목록으로 파싱한다. 용량·속도·타이밍·전압의
조합은 인포박스의 `SKU 사양` JSON에서 같은 SKU에 모두 일치해야 한다.
자세한 형식과 기존 문서의 검색 동작은 [메모리 사양 계약](../docs/ram-family-specs.md)을 따른다.

```sh
python -m pytest -q filter-extension/backend/tests
cd filter-extension/frontend
npm ci
npm run check
npm test
npm run build
```

## 공개 제품 색인 v3

- 카드, 패싯, 정렬은 같은 `num / values / tags / configurations`를 사용한다. 케이스의 구성 관련 조건은 한 구성 행에서 모두 만족해야 한다. 구성별 최대값을 다른 구성과 결합하지 않는다.
- 표준 태그는 명시한 동의어만 합친다. DDR5/LPDDR5/GDDR5, Mini-DTX/DTX/Deep-ITX를 구분하고 상세 설명은 보존한다.
- 가격 수치 키는 `price:<원래 필드>:<통화>:<기준>`이다. 통화 또는 가격 기준이 다른 값은 같은 범위·정렬에 넣지 않는다. 환율 환산은 수행하지 않는다.
- 명시된 기존 시험 문서와 `분류:테스트`, `분류:테스트 문서`, `분류:샌드박스`, `Category:Test pages` 문서는 일반 제품 색인에서 제외한다. 문서 자체는 보존한다.
- Redis 키는 `filter:v3:*`, 응답 `format_version`은 3이다. 배포 시 전체 13개 부품군을 갱신한다. v2 키와 이전 정적 자산을 남기면 이전 코드로 되돌릴 수 있다.
- 실제 원문 fixture, 변환 검토표와 검증 범위는 [검토 보고서](reports/README.md)를 참고한다.

`python scripts/serve-review.py --help`는 이전/수정 빌드와 공개 문서 스냅샷을 로컬 브라우저에서 비교하는 도구다. API에 같은 150ms 지연을 넣어 로딩 상태를 확인하므로 운영 성능 수치로 사용할 수 없다.
