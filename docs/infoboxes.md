# Infobox schemas and normalization

같은 의미의 제품 사양은 서버의 `parse` / `render`를 거쳐 같은 표시 문자열로 맞춘다. 단위 변환이 필요한 값, 조건이 빠진 복합 값, 출처가 붙은 원문은 바꾸지 않고 문제로 남긴다.

내부 저장은 숫자·단위·조건·날짜 정밀도를 나눈 구조화 값이고, 아래 표는 위키에 보이는 형식이다.

사진 칸에는 검증된 위키 파일명만 넣는다. URL이나 `[[파일:]]` 문법은 저장하지 않는다. 이미지의 모델 일치, 라이선스, 출처, 파일 존재 검사는 기존과 같다. 사진이 없으면 다른 모델 사진으로 채우지 않는다.

알 수 없음은 빈 값으로 지우지 않는다. `해당 없음`, `아니요`, `0 mm`는 서로 다른 상태다.

MHz와 MT/s, GB와 GiB, TB와 TiB, Wh와 mAh는 서로 변환하지 않는다. GPU 보드 전력과 칩 전력, CPU TDP와 PBP/MTP도 같은 값으로 합치지 않는다. PBP/MTP는 기존 `TDP` 칸의 의미를 바꾸지 않기 위해 새 매개변수로 추가하지 않았다.

날짜 저장은 `YYYY`, `YYYY-MM`, `YYYY-MM-DD`이고 표시는 `2024년`, `2024년 5월`, `2024년 5월 12일`이다. 가격은 금액, 통화, 지역, 시점, 종류를 한 칸에 같이 보여 준다. 예: `1,590,000 KRW (KR, 2024년 5월, 출시가)`.

SKU의 용량과 속도는 별도 배열의 순서만으로 조합을 만들지 않는다. `SKU 사양` JSON이 그 묶음을 유지한다.

새 템플릿을 추가할 때는 `backend/app/products/schema.py`의 필드 정의만 늘리면 TemplateData 제안, Page Forms 입력 종류, 파서, 렌더러, 이 문서의 매개변수 목록 검사가 같은 정의를 본다.

## 템플릿과 매개변수

### Case

| 매개변수 | 자료형 | 단위 |
|---|---|---|
| 사이즈 | dimensions | mm |
| 부피 | quantity | L |
| 재질 | list |  |
| 출시일 | date |  |
| 수냉 | text |  |
| PCIe 슬롯 | integer | 슬롯 |
| 메인보드 호환 | list |  |
| 파워서플라이 호환 | list |  |
| 이름 | 식별·파일·복합·생성값 |  |
| 사진 | 식별·파일·복합·생성값 |  |
| 제조사 | 식별·파일·복합·생성값 |  |
| CPU 높이 | 식별·파일·복합·생성값 |  |
| GPU 크기 | 식별·파일·복합·생성값 |  |
| 정규화 사양 | 식별·파일·복합·생성값 |  |
| 문서 상태 | 식별·파일·복합·생성값 |  |

### Motherboard

| 매개변수 | 자료형 | 단위 |
|---|---|---|
| 소켓 | text |  |
| 칩셋 | text |  |
| DDR 버전 | enum |  |
| 사이즈 | enum |  |
| 전원부 | text |  |
| M.2 | list |  |
| 출시일 | date |  |
| 가격 | price |  |
| 이름 | 식별·파일·복합·생성값 |  |
| 사진 | 식별·파일·복합·생성값 |  |
| 정규화 사양 | 식별·파일·복합·생성값 |  |
| 문서 상태 | 식별·파일·복합·생성값 |  |

### CPU쿨러

| 매개변수 | 자료형 | 단위 |
|---|---|---|
| 냉각 방식 | enum |  |
| CPU소켓 | list |  |
| 높이 | quantity | mm |
| 라디에이터크기 | quantity | mm |
| 팬 크기/개수 | text |  |
| 최대 팬속 | quantity | RPM |
| TDP | quantity | W |
| 보증기간 | warranty |  |
| 출시일 | date |  |
| 출시가격 | price |  |
| 이름 | 식별·파일·복합·생성값 |  |
| 사진 | 식별·파일·복합·생성값 |  |
| 제조사 | 식별·파일·복합·생성값 |  |
| 정규화 사양 | 식별·파일·복합·생성값 |  |
| 문서 상태 | 식별·파일·복합·생성값 |  |

### Fan

| 매개변수 | 자료형 | 단위 |
|---|---|---|
| 팬 크기 | quantity | mm |
| 베어링 | text |  |
| 팬속도 | list |  |
| 최대풍량 | list |  |
| 최대풍압 | list |  |
| 최대 소음도 | list |  |
| 커넥터 핀 | enum |  |
| LED 지원 | bool |  |
| 팬 연결 방식 | text |  |
| 보증기간 | warranty |  |
| 출시일 | date |  |
| 출시가격 | price |  |
| 이름 | 식별·파일·복합·생성값 |  |
| 사진 | 식별·파일·복합·생성값 |  |
| 제조사 | 식별·파일·복합·생성값 |  |
| 정규화 사양 | 식별·파일·복합·생성값 |  |
| 문서 상태 | 식별·파일·복합·생성값 |  |

### PSU

| 매개변수 | 자료형 | 단위 |
|---|---|---|
| 정격 출력 | quantity | W |
| 폼팩터 | enum |  |
| 크기 | dimensions | mm |
| 80PLUS | enum |  |
| 케이블 방식 | enum |  |
| 커넥터 | list |  |
| 냉각팬/베어링 | text |  |
| 보증기간 | warranty |  |
| 출시일 | date |  |
| 출시가격 | price |  |
| 이름 | 식별·파일·복합·생성값 |  |
| 사진 | 식별·파일·복합·생성값 |  |
| 제조사 | 식별·파일·복합·생성값 |  |
| 정규화 사양 | 식별·파일·복합·생성값 |  |
| 문서 상태 | 식별·파일·복합·생성값 |  |

### GPU

| 매개변수 | 자료형 | 단위 |
|---|---|---|
| 칩셋제조사 | enum |  |
| 칩셋명 | text |  |
| 클럭 | quantity | MHz |
| 코어 수 | integer | 개 |
| 메모리 버스 | integer | bit |
| 인터페이스 | text |  |
| TDP | quantity | W |
| 권장 파워 | quantity | W |
| 출시일 | date |  |
| 출시가격 | price |  |
| 이름 | 식별·파일·복합·생성값 |  |
| 사진 | 식별·파일·복합·생성값 |  |
| 제조사 | 식별·파일·복합·생성값 |  |
| 크기 | 식별·파일·복합·생성값 |  |
| 메모리 | 식별·파일·복합·생성값 |  |
| 정규화 사양 | 식별·파일·복합·생성값 |  |
| 문서 상태 | 식별·파일·복합·생성값 |  |

### CPU

| 매개변수 | 자료형 | 단위 |
|---|---|---|
| 소켓 규격 | text |  |
| 기본클럭 | quantity | GHz |
| 최대클럭 | quantity | GHz |
| L3캐시 | quantity | MB |
| TDP | quantity | W |
| 공정 | text |  |
| 내장그래픽 | text |  |
| 메모리 호환 | list |  |
| 출시일 | date |  |
| 출시가격 | price |  |
| 이름 | 식별·파일·복합·생성값 |  |
| 사진 | 식별·파일·복합·생성값 |  |
| 제조사 | 식별·파일·복합·생성값 |  |
| 코어/스레드 | 식별·파일·복합·생성값 |  |
| 정규화 사양 | 식별·파일·복합·생성값 |  |
| 문서 상태 | 식별·파일·복합·생성값 |  |

### DRAM

| 매개변수 | 자료형 | 단위 |
|---|---|---|
| 메모리 규격 | enum |  |
| 폼팩터 | text |  |
| 용량 | quantity | GB |
| 동작 클럭 | quantity | MT/s |
| 램 타이밍 | text |  |
| 동작 전압 | quantity | V |
| 오버클럭 지원 | list |  |
| 방열판 | bool |  |
| 출시일 | date |  |
| 출시가격 | price |  |
| 이름 | 식별·파일·복합·생성값 |  |
| 사진 | 식별·파일·복합·생성값 |  |
| 제조사 | 식별·파일·복합·생성값 |  |
| SKU 사양 | 식별·파일·복합·생성값 |  |
| 정규화 사양 | 식별·파일·복합·생성값 |  |
| 문서 상태 | 식별·파일·복합·생성값 |  |

### SSD

| 매개변수 | 자료형 | 단위 |
|---|---|---|
| 용량 | quantity | GB |
| 폼팩터 | text |  |
| 인터페이스 | text |  |
| 프로토콜 | text |  |
| 컨트롤러 | text |  |
| DRAM 여부 | bool |  |
| 방열판 여부 | bool |  |
| 내구성 | quantity | TBW |
| 보증기간 | warranty |  |
| 출시일 | date |  |
| 출시가격 | price |  |
| 이름 | 식별·파일·복합·생성값 |  |
| 사진 | 식별·파일·복합·생성값 |  |
| 제조사 | 식별·파일·복합·생성값 |  |
| 읽기/쓰기 속도 | 식별·파일·복합·생성값 |  |
| 정규화 사양 | 식별·파일·복합·생성값 |  |
| 문서 상태 | 식별·파일·복합·생성값 |  |

### HDD

| 매개변수 | 자료형 | 단위 |
|---|---|---|
| 용량 | quantity | GB |
| 폼팩터 | text |  |
| 인터페이스 | text |  |
| 회전 속도 | integer | RPM |
| 캐시 | quantity | MB |
| 기록 방식 | enum |  |
| 전송 속도 | quantity | MB/s |
| 연간 작업 부하 | quantity | TB/year |
| 보증기간 | warranty |  |
| 출시일 | date |  |
| 출시가격 | price |  |
| 이름 | 식별·파일·복합·생성값 |  |
| 사진 | 식별·파일·복합·생성값 |  |
| 제조사 | 식별·파일·복합·생성값 |  |
| 정규화 사양 | 식별·파일·복합·생성값 |  |
| 문서 상태 | 식별·파일·복합·생성값 |  |

### 잡템

| 매개변수 | 자료형 | 단위 |
|---|---|---|
| 종류 | text |  |
| 설명1 | text |  |
| 설명2 | list |  |
| 이름 | 식별·파일·복합·생성값 |  |
| 제조사 | 식별·파일·복합·생성값 |  |
| 정규화 사양 | 식별·파일·복합·생성값 |  |
| 문서 상태 | 식별·파일·복합·생성값 |  |

### Laptop

| 매개변수 | 자료형 | 단위 |
|---|---|---|
| 프로세서 | text |  |
| 메모리 용량 | quantity | GB |
| 그래픽 | text |  |
| 저장장치 | text |  |
| 디스플레이 | text |  |
| 밝기 | quantity | cd/m² |
| 배터리 용량 | quantity | Wh |
| 충전 전력 | quantity | W |
| 크기 | dimensions | mm |
| 무게 | quantity | kg |
| 출시일 | date |  |
| 출시가격 | price |  |
| 이름 | 식별·파일·복합·생성값 |  |
| 사진 | 식별·파일·복합·생성값 |  |
| 제조사 | 식별·파일·복합·생성값 |  |
| 정규화 사양 | 식별·파일·복합·생성값 |  |
| 문서 상태 | 식별·파일·복합·생성값 |  |

### MiniPC

| 매개변수 | 자료형 | 단위 |
|---|---|---|
| 프로세서 | text |  |
| 메모리 용량 | quantity | GB |
| 그래픽 | text |  |
| 저장장치 | text |  |
| TDP | quantity | W |
| 크기 | dimensions | mm |
| 무게 | quantity | kg |
| 출시일 | date |  |
| 출시가격 | price |  |
| 이름 | 식별·파일·복합·생성값 |  |
| 사진 | 식별·파일·복합·생성값 |  |
| 제조사 | 식별·파일·복합·생성값 |  |
| 정규화 사양 | 식별·파일·복합·생성값 |  |
| 문서 상태 | 식별·파일·복합·생성값 |  |

### Monitor

| 매개변수 | 자료형 | 단위 |
|---|---|---|
| 화면 크기 | quantity | in |
| 화면 비율 | text |  |
| 패널 종류 | text |  |
| 해상도 | text |  |
| 최대 주사율 | quantity | Hz |
| 응답 속도 | quantity | ms |
| 밝기 | quantity | cd/m² |
| 명암비 | text |  |
| 색상 영역 | text |  |
| 입력 단자 | text |  |
| 스탠드 기능 | text |  |
| VESA 규격 | text |  |
| 소비 전력 | quantity | W |
| 출시일 | date |  |
| 출시가격 | price |  |
| 이름 | 식별·파일·복합·생성값 |  |
| 사진 | 식별·파일·복합·생성값 |  |
| 제조사 | 식별·파일·복합·생성값 |  |
| 정규화 사양 | 식별·파일·복합·생성값 |  |
| 문서 상태 | 식별·파일·복합·생성값 |  |

### TabletPC

| 매개변수 | 자료형 | 단위 |
|---|---|---|
| 프로세서 | text |  |
| 메모리 용량 | quantity | GB |
| 저장장치 | text |  |
| 그래픽 | text |  |
| 운영체제 | text |  |
| 디스플레이 | text |  |
| 해상도 | text |  |
| 화면 비율 | text |  |
| 밝기 | quantity | cd/m² |
| 주사율 | quantity | Hz |
| 터치·펜 | text |  |
| 연결 | text |  |
| 배터리 용량 | text |  |
| 충전 전력 | quantity | W |
| 크기 | dimensions | mm |
| 무게 | quantity | g |
| 출시일 | date |  |
| 출시가격 | price |  |
| 이름 | 식별·파일·복합·생성값 |  |
| 사진 | 식별·파일·복합·생성값 |  |
| 제조사 | 식별·파일·복합·생성값 |  |
| 정규화 사양 | 식별·파일·복합·생성값 |  |
| 문서 상태 | 식별·파일·복합·생성값 |  |

## Field semantics and formatting

Use the schema in `backend/app/products/schema.py` and the shared projection contract. Keep quantity, dimensions, integer, enum, bool, list, date, warranty and price types distinct. A field without a template parameter is retained as an unmapped fact, not discarded. Per-version configuration constraints and SKU combinations must keep their scope and source IDs.

CPU core/thread display is `6 코어 / 12 스레드`. Compatible unspaced input is normalized to this form. CPU TDP, PBP and MTP are distinct; do not infer one from another or merge multiple watt values. Preserve conditions such as the meaning stated in parentheses. Display normalization does not convert MHz to MT/s, decimal storage units to binary units, or mAh to Wh.

A photo parameter takes a verified Wiki filename only. Do not insert a URL or embedded file markup. Missing photos are not filled from another model. See [images](images.md).

## Read-only inventory

`app.cli.infobox_inventory` enumerates namespace-0 pages transcluding templates declared by CATEGORIES, using API continuation. It reads current page IDs/revisions and validates embedded projections against visible infoboxes. It does not edit Wiki pages or database records.

```sh
cd backend
.venv/bin/python -m app.cli.infobox_inventory --max-pages 10 --output /tmp/inventory.json
.venv/bin/pytest -q tests/products/test_infobox_inventory.py
```

Use `--api-url` for an isolated Wiki. Failed reads fail the command rather than certifying incomplete coverage. Statuses include valid_projection, legacy_without_projection, stale_or_invalid_projection, multiple_product_templates, missing_page_or_revision, missing_wikitext and audit_error.

`agent_ready_candidate` is a structural classification: valid projection, asserted root fields linked to existing source IDs, explicit production status and no obvious test-title flag. It does not verify manufacturer claims, SKU applicability, image rights or publication authorization. Test-like pages remain in the inventory. Retained historical audit snapshots are in [docs/audits](audits/infobox-backfill/summary.md); their counts are observations at their recorded revisions.

## Format-only migration review

```sh
cd backend
.venv/bin/python -m app.cli.infobox_format pages.json
```

Input pages contain title, revision_id and wikitext. The report classifies fields as already_standard, format_only, unresolved, preserved_reference or composite_or_identity. It always reports writes=none. The CLI's --apply does not log in or edit a public Wiki.

Review before/after values, units and conditions. Preserve body text, photo filenames, references, categories and SKU JSON. `migration_plan()` requires the saved and live revisions to match. `apply_approved()` takes explicitly approved titles, current revisions and a separately authorized writer; revision conflicts stop it. Repeated format-only planning should produce no further change. Rebuild display hashes only from the final preserved content.

TemplateData and forms derive from schema definitions. Template edits and index refreshes are separate authorized operations; a proposal does not apply them. Existing Cargo/default-form behavior is preserved. See [product projection](product-projection.md), [HDD schema](hdd-schema.md), [RAM family facts](ram-family-specs.md) and [publication](publication.md).
