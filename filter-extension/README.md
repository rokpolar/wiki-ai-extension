# filter-extension

sffwiki에 등록된 부품을 **부품군(인포박스 틀)별로 골라 패싯 필터로 비교/탐색**하는 읽기 전용 플러그인.
ai-extension과 동일한 구조(FastAPI 백엔드 + Svelte 프런트 + nginx 서브경로)로 동작한다.

- 공개 URL: `https://sffwiki.org/filter-extension/`
- 백엔드: `127.0.0.1:49216` (nginx가 `/filter-extension/` → 프록시)
- 위키는 **비로그인 MediaWiki API로 읽기만** 한다(편집·업로드 없음).

## 동작 개요

공용 초안과 Cargo 전환 후 `CARGO_PRODUCT_INDEX=true`로 설정하면 Cargo 색인과 기본 transclusion 목록에서 제품 후보를 합친다. 사양 값은 항상 최신 위키 본문에서 읽는다. `정규화 사양`의 표시 값 hash가 다르면 무효화하고 현재 값을 다시 해석한다. 초안 이름공간은 공개 제품 목록에서 제외한다. 기본 false는 기존 조회 경로를 유지한다.

1. `/api/templates` — 부품군(틀) 목록을 자동 탐지한다.
   - 휴리스틱: TemplateData 보유 + `사진`류 이미지 파라미터 + ns0 transclusion ≥ `MIN_TRANSCLUSIONS`.
   - `PART_TEMPLATE_DENYLIST`(후기/부품링크 등)로 제외, `PART_TEMPLATE_ALLOWLIST`로 한정 가능.
2. `/api/group/{template}` — 선택한 부품군의 `{facets, items}` 인덱스(Redis 캐시).
   - `list=embeddedin`으로 문서 열거 → wikitext 배치 조회 → `mwparserfromhell`로 틀 파싱.
   - `정규화 사양` JSON의 축·단위·통화·구성 조건을 사용한다. 없는 문서는 단위가 일치하는 명백한 단일 수치만 읽고 모호한 원문은 표시만 한다.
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
curl -X POST -H "Authorization: Bearer $FILTER_REFRESH_TOKEN" http://127.0.0.1:49216/api/group/Case/refresh

# 전체 (cron이 1분마다 호출)
curl -X POST -H "Authorization: Bearer $FILTER_REFRESH_TOKEN" http://127.0.0.1:49216/api/refresh
```

갱신 API는 `FILTER_REFRESH_TOKEN`이 비어 있으면 거부한다. 운영 프록시는 외부 POST를 차단하고 내부 cron만 토큰을 사용한다. 전체·개별 갱신에 동일한 최소 60초 간격과 Redis 분산 빌드 한도(동시 2개)를 적용한다. 그룹별 중복 빌드는 합치고 실패 시 기존 성공 캐시를 보존한다.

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

## 비교 데이터 계약과 상태

`../shared/product_projection.json`이 생산자·소비자 계약 원본이다. `python scripts/check-product-projection.py`로 복사본과 공개 문서 정책의 일치를 확인한다. JSON은 `정규화 사양` nowiki 파라미터로 전달하며 사람이 표시 필드를 수정하면 해시 불일치로 폐기한다. 길이·두께·슬롯은 독립 축이고 서로 다른 구성의 GPU/쿨러 값을 공통 최댓값으로 만들지 않는다. 조합 조건은 같은 구성/SKU에서 모두 일치해야 한다.

가격은 amount/currency/price_kind로 구분한다. 환산하지 않으며 통화 미상은 수치 축에서 제외한다. 기본 통화는 KRW가 있으면 KRW, 아니면 제품 수가 많은 통화(동률은 코드순)다. 화면에서 통화를 전환할 수 있다. 원문과 제조사·메모리 canonical 태그는 각각 보존한다. MHz는 MT/s로 바꾸지 않는다.

공개 제품은 ns0이고 `문서 상태=production`이 기본이다. `test`/`시험` 등 명시 상태와 샌드박스 namespace는 제외하며 제목에 Test가 포함된 실제 제품은 유지한다. 기존 시험 문서의 이동과 정리는 별도 운영 검토가 필요하다.

성공 스냅샷은 60초 동안 fresh, 오류 시 최대 24시간 last-good을 제공하며 `stale`, `built_at`, `age_seconds`, `refresh_error`를 반환한다. API 오류·불완전 배치는 성공 캐시를 교체하지 않는다. `/livez`는 프로세스 생존, `/readyz`와 `/api/health`는 구성·Redis 준비 상태를 반환한다. 운영 Redis 장애 시 준비 상태는 503이며 메모리 대체는 mock 모드에만 허용한다.
