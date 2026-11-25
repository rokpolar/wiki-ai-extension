# Infobox schemas and normalization

Use the server's `parse` / `render` functions to give equivalent product facts the same display text. Leave values that require unit conversion, compound values with missing conditions and source-bearing raw text unchanged, and report the problem.

Store numbers, units, conditions and date precision separately. The tables below describe the Wiki display format. Korean template names and parameter keys are the actual interface identifiers and remain unchanged.

Manual edits are reconciled at read time without rewriting the Wiki or stored Records.
When the reader can reconstruct the prior display and match its existing hash, it
reparses only changed parameters and retains unrelated fields, configurations, SKUs,
revisions and identity. Edited configuration values are removed from the old typed
view and retained as raw `unresolved_fields` when they cannot be parsed safely.
`projection_valid=false` still reports the stale embedded JSON;
`projection_reconciled=true` reports the reconciled read view, which can have unresolved
fields. If the original display cannot be proven, the original data is returned as
`unreconciled_projection` rather than treated as current facts. Neither flag verifies
specification accuracy. Article prose is not automatically converted into product facts.

A photo field accepts only a verified Wiki filename, without a URL or `[[파일:]]` markup. Keep the existing model-match, license, source and file-existence checks. Do not use another model's image to fill a missing photo.

Do not erase an unknown value into an empty value. `해당 없음` (not applicable), `아니요` (no) and `0 mm` are distinct states.

Do not convert between MHz and MT/s, GB and GiB, TB and TiB, or Wh and mAh. Keep GPU board power separate from chip power, and CPU TDP separate from PBP/MTP. PBP/MTP are not added as new parameters that would change the meaning of the existing `TDP` field.

Store dates as `YYYY`, `YYYY-MM` or `YYYY-MM-DD`, and display them as `2024년`, `2024년 5월` or `2024년 5월 12일`. Display a price with its amount, currency, region, date and price type, for example `1,590,000 KRW (KR, 2024년 5월, 출시가)`.

Do not combine SKU capacity and speed values by their positions in separate arrays. The `SKU 사양` JSON preserves each combination.

For a new template, add field definitions in `backend/app/products/schema.py`. TemplateData proposals, Page Forms input types, parsing, rendering and this document's parameter-coverage check use the same definitions.

## Hardware revisions

A model whose sources name several hardware revisions is one page with one complete infobox per revision. Each infobox has the same `이름` and `제조사`, its own `버전` (shown right after `이름`) and every spec that revision has. Colors and other minor options stay SKUs and never get an infobox; separately marketed models get their own page; a revision the sources do not name is never created.

The page is one Product Record. A spec every infobox states identically is stored once in `fields` (and `configurations`, by name and condition); a spec that differs, that only some infobox states, or that cites a source for one revision is stored in `revisions[].fields` for each infobox that states it. With one revision infobox nothing is common. A spec therefore never belongs to another revision. A revision item is `{name, hardware_revision, fields, configurations}`; a revision written without `hardware_revision` is named by its `name`. Its ID is `<product_id>@<revision key>`, derived from the revision with a leading `Rev.`/`Ver.`/`V` dropped, and never stored; on a revision page names, labels and hardware revisions compare by one key, which keeps the letters of every script, so `Rev. A` and `A` are one revision while `初期` and `改良` are two; a page with one infobox compares them as main does. `normalize_record` returns every infobox as `infoboxes` (`infobox_fields` is the first with `revision_infoboxes=True`, and otherwise the one infobox of common facts an older page shows), and `revision_views` and `common_view` give each revision's checked facts tagged `common` or `revision` for retrieval. With `revision_infoboxes=True`, which validating, reading and linking a revision page use, it also refuses a revision without a hardware revision or with a `variant`, a repeated `버전` or hardware revision, a spec stated both for every revision and for one, and a SKU naming a revision the record lacks.

SKUs every infobox lists are the product's; a SKU only some infobox lists is stored with `hardware_revision` set to that infobox's revision. A DRAM revision infobox lists the SKUs of every revision and its own, and a SKU row naming another revision is refused (`sku_revision_mismatch`).

Only the first infobox carries `정규화 사양`. Its top-level `display_fields` and `display_hash` bind that infobox, as before, and `infoboxes` binds every infobox (`hardware_revision`, `display_fields`, `display_hash`) in page order; the top level and the first entry must agree. Every fact, source, SKU and conflict is written with its keys sorted.

Validation, reading and draft linking all turn a page's infoboxes into a record with one function, `reconcile` in `backend/app/products/reconcile.py`. Each infobox is bound to its hardware revision on its own: the stored revision with its `버전` (the wiki revision an edit replaces, then the candidate's own verified projection), else its label; two infoboxes bound to one hardware revision are refused (`duplicate_revision`). Then:

1. A page whose infoboxes the stored record certifies unchanged (every infobox, in order, shows the display its `infoboxes[]` entry hashed, under the same `버전`), and whose own projection is absent or that record's keeps the stored record whole: facts, revisions, sources, conflicts and SKUs. A prose-only edit needs no new sources. A source the edit adds that targets a row backs only that row's facts: `infobox:<칸>` in every infobox, `infobox:<칸>@<버전>` in that one, whose common fact or SKU first becomes each revision's own, as a re-read row would make it. A calculated fact then cites its inputs' sources; a common one whose input became each revision's own becomes each revision's own, calculated from that revision's input. A `document` source backs no row, and a conflict the edit adds is kept. A wiki page edited since its projection was written certifies nothing.
2. Otherwise every visible row of every infobox is read from its text. A row's sources are its own `<ref>`s (a reference used by name cites what the page defines under the same `group` and `name`; only an ungrouped reference names a source by its ID) and the sources targeting `infobox:<칸>` (every infobox) or `infobox:<칸>@<버전>` (that one); `document` still covers every row. No row keeps a fact, condition or source from the stored record, so an edit that changes any infobox cites every row again; a row without a source is `missing_source`, named by the target to cite (`infobox:<칸>@<버전>`, or `infobox:<칸>` for a common spec). A row that states what the stored record states in the same scope (common, or the revision of the same key) keeps how that value was derived (`value_origin`, `derivation`, `tolerance`), its derivation pointed at where its inputs now stand and dropped only when it no longer holds; a calculated fact cites its inputs' sources, never a `document` one.
3. What no row can show is kept from the stored record (the reconciled wiki page counts): root facts at the root, a revision's with the revision of the same key while it has an infobox.
4. A spec is common only when every infobox states it identically, sources included, and it cites no source of one revision; otherwise each infobox that states it keeps its own.
5. Conflicts name a revision by its key while the page is reconciled, so moving an infobox moves them with it. An optional conflict's row leaves the infobox it is about; one whose fact became common or one revision's, or that shares its row with specs it does not dispute (`읽기/쓰기 속도`), is `source_conflict_unsettled`.

The reader certifies a page (`projection_valid`) only when its stored record passes the revision rules, binds every infobox in order under its hash, and generates what each infobox shows; otherwise it reads every row as validation does and keeps only what no row shows. A row citing a stored source for another model or hardware revision, by the rule validation reports as `model_conflict` or `revision_conflict`, does not keep that source and is listed in `unresolved_fields` with its revision and that `reason`. `changed_infobox_fields` names the rows that differ from what the record generates. Linking a draft compares each row with what the linked Record generates for its revision. A product infobox inside other markup makes a page with a `버전` anywhere invalid (`product_infobox_nested`). A web draft never saves a projection its rows no longer match: it drops it, a draft of a published revision page without one needs `validate_document` again, and a web edit that leaves a new draft a revision page without one is refused, a draft with one infobox grown into a revision page included (both `revision_projection_required`).

In `validate_document`, a source whose `applies_to.hardware_revision` names one revision cannot back another revision's spec or a common spec (`revision_conflict`); publication never changes what a source applies to. Every product infobox on the page counts: several infoboxes must share one category, name and manufacturer (otherwise `ambiguous_product_infobox`), each needs a distinct `버전` (`revision_label_required`, `duplicate_revision`; a comment is no part of a label), none may repeat a parameter (`duplicate_infobox_parameter`), and `정규화 사양` stays in the first (`projection_outside_first_infobox`). A source target `infobox:<칸>` or `infobox:<칸>@<버전>` that backs no fact, because no infobox has that `버전` or its row states nothing there, is `source_target_unmatched`, named by the target; a page with one infobox ignores such a target, as before. Dropping a revision's hardware revision needs `edit_policy="replace"` (`revision_infobox_removed`), in validation and in the web editor alike. A user source's published evidence is the rows whose facts cite it; one the page keeps and no row cites keeps the evidence it was published with.

A page written before this, with one infobox and its revisions kept in `정규화 사양` beside version sections, keeps validating and reading as before, `variant` revisions and restated common specs included, and gets the warning `revision_infoboxes_missing`; the audit reports it as `REVISION_INFOBOXES_MISSING` (low). Nothing converts such a page automatically.

The wiki templates need a `버전` parameter (TemplateData and header) before a page that uses it is published.

## Templates and parameters

### Case

| Parameter | Type | Unit |
|---|---|---|
| 사이즈 | dimensions | mm |
| 부피 | quantity | L |
| 재질 | list |  |
| 출시일 | date |  |
| 수냉 | text |  |
| PCIe 슬롯 | integer | 슬롯 |
| 메인보드 호환 | list |  |
| 파워서플라이 호환 | list |  |
| 이름 | identity/file/compound/generated |  |
| 사진 | identity/file/compound/generated |  |
| 제조사 | identity/file/compound/generated |  |
| CPU 높이 | identity/file/compound/generated |  |
| GPU 크기 | identity/file/compound/generated |  |
| 정규화 사양 | identity/file/compound/generated |  |
| 문서 상태 | identity/file/compound/generated |  |

### Motherboard

| Parameter | Type | Unit |
|---|---|---|
| 소켓 | text |  |
| 칩셋 | text |  |
| DDR 버전 | enum |  |
| 메모리 슬롯 | integer | 슬롯 |
| 최대 메모리 용량 | quantity | GB |
| 사이즈 | enum |  |
| 크기 | dimensions (W×D) | mm |
| 전원부 | text |  |
| M.2 | list |  |
| 무선 | text |  |
| 출시일 | date |  |
| 가격 | price |  |
| 이름 | identity/file/compound/generated |  |
| 사진 | identity/file/compound/generated |  |
| 정규화 사양 | identity/file/compound/generated |  |
| 문서 상태 | identity/file/compound/generated |  |

### MoDT

A Mobile on Desktop board: a desktop-style board with a soldered laptop processor. Socketed boards use Motherboard.

사이즈 accepts the board sizes Motherboard does plus 4X4 (10.4 × 10.2 cm, ASRock Industrial's 4X4 series). Intel NUC boards (UCFF) are not 4X4.

| Parameter | Type | Unit |
|---|---|---|
| 프로세서 | text |  |
| 최대클럭 | quantity | GHz |
| TDP | quantity | W |
| 내장그래픽 | text |  |
| DDR 버전 | enum |  |
| 메모리 슬롯 | integer | 슬롯 |
| 최대 메모리 용량 | quantity | GB |
| 사이즈 | enum |  |
| 크기 | dimensions (W×D) | mm |
| M.2 | list |  |
| PCIe 슬롯 | list |  |
| 무선 | text |  |
| 쿨러 | text |  |
| 출시일 | date |  |
| 가격 | price |  |
| 이름 | identity/file/compound/generated |  |
| 사진 | identity/file/compound/generated |  |
| 제조사 | identity/file/compound/generated |  |
| 코어/스레드 | identity/file/compound/generated |  |
| 정규화 사양 | identity/file/compound/generated |  |
| 문서 상태 | identity/file/compound/generated |  |

### CPU쿨러

| Parameter | Type | Unit |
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
| 이름 | identity/file/compound/generated |  |
| 사진 | identity/file/compound/generated |  |
| 제조사 | identity/file/compound/generated |  |
| 정규화 사양 | identity/file/compound/generated |  |
| 문서 상태 | identity/file/compound/generated |  |

### Fan

| Parameter | Type | Unit |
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
| 이름 | identity/file/compound/generated |  |
| 사진 | identity/file/compound/generated |  |
| 제조사 | identity/file/compound/generated |  |
| 정규화 사양 | identity/file/compound/generated |  |
| 문서 상태 | identity/file/compound/generated |  |

### PSU

| Parameter | Type | Unit |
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
| 이름 | identity/file/compound/generated |  |
| 사진 | identity/file/compound/generated |  |
| 제조사 | identity/file/compound/generated |  |
| 정규화 사양 | identity/file/compound/generated |  |
| 문서 상태 | identity/file/compound/generated |  |

### GPU

| Parameter | Type | Unit |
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
| 이름 | identity/file/compound/generated |  |
| 사진 | identity/file/compound/generated |  |
| 제조사 | identity/file/compound/generated |  |
| 크기 | identity/file/compound/generated |  |
| 메모리 | identity/file/compound/generated |  |
| 정규화 사양 | identity/file/compound/generated |  |
| 문서 상태 | identity/file/compound/generated |  |

### CPU

| Parameter | Type | Unit |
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
| 이름 | identity/file/compound/generated |  |
| 사진 | identity/file/compound/generated |  |
| 제조사 | identity/file/compound/generated |  |
| 코어/스레드 | identity/file/compound/generated |  |
| 정규화 사양 | identity/file/compound/generated |  |
| 문서 상태 | identity/file/compound/generated |  |

### DRAM

| Parameter | Type | Unit |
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
| 이름 | identity/file/compound/generated |  |
| 사진 | identity/file/compound/generated |  |
| 제조사 | identity/file/compound/generated |  |
| SKU 사양 | identity/file/compound/generated |  |
| 정규화 사양 | identity/file/compound/generated |  |
| 문서 상태 | identity/file/compound/generated |  |

### SSD

| Parameter | Type | Unit |
|---|---|---|
| 용량 | quantity, or number_set for a family (1000 / 2000 GB) | GB |
| 폼팩터 | text |  |
| 인터페이스 | text |  |
| 프로토콜 | text |  |
| 컨트롤러 | text |  |
| DRAM 여부 | bool |  |
| 방열판 여부 | bool |  |
| 내구성 | quantity, or number_set for a family | TBW |
| 보증기간 | warranty |  |
| 출시일 | date |  |
| 출시가격 | price |  |
| 이름 | identity/file/compound/generated |  |
| 사진 | identity/file/compound/generated |  |
| 제조사 | identity/file/compound/generated |  |
| 읽기/쓰기 속도 | identity/file/compound/generated |  |
| SKU 사양 | identity/file/compound/generated |  |
| 정규화 사양 | identity/file/compound/generated |  |
| 문서 상태 | identity/file/compound/generated |  |

An SSD sold in several capacities keeps one SKU per capacity (and heatsink option) in `skus`. Each SKU states `capacity_gb`, `read_mbs`, `write_mbs`, `endurance_tbw`, `heatsink` and the flat launch price `price_amount`, `price_currency`, `price_region` and `price_as_of`. `SKU 사양` holds these rows as JSON, and the 용량, 읽기/쓰기 속도 and 내구성 rows are generated as lists (`1000 / 2000 / 4000 GB`, `읽기 11700 / 12400 MB/s / 쓰기 9500 / 11800 MB/s`). 방열판 여부 is shown only when every SKU agrees, and a row is generated only when every SKU states it. The projection's family facts are what the SKUs state: one value is a quantity, several are a set (`capacity_gb`, `read_speeds`, `write_speeds`, `endurance_tbw`). A spec every SKU states counts as stated in validation coverage and the audit; a launch price needs its currency, region and date. A single-capacity drive is unchanged.

### HDD

| Parameter | Type | Unit |
|---|---|---|
| 용량 | quantity (shown in TB from 1000 GB; 1 TB = 1000 GB) | GB |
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
| 이름 | identity/file/compound/generated |  |
| 사진 | identity/file/compound/generated |  |
| 제조사 | identity/file/compound/generated |  |
| 정규화 사양 | identity/file/compound/generated |  |
| 문서 상태 | identity/file/compound/generated |  |

### 잡템

| Parameter | Type | Unit |
|---|---|---|
| 종류 | text |  |
| 설명1 | text |  |
| 설명2 | list |  |
| 이름 | identity/file/compound/generated |  |
| 제조사 | identity/file/compound/generated |  |
| 정규화 사양 | identity/file/compound/generated |  |
| 문서 상태 | identity/file/compound/generated |  |

### Laptop

| Parameter | Type | Unit |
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
| 이름 | identity/file/compound/generated |  |
| 사진 | identity/file/compound/generated |  |
| 제조사 | identity/file/compound/generated |  |
| 정규화 사양 | identity/file/compound/generated |  |
| 문서 상태 | identity/file/compound/generated |  |

### MiniPC

| Parameter | Type | Unit |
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
| 이름 | identity/file/compound/generated |  |
| 사진 | identity/file/compound/generated |  |
| 제조사 | identity/file/compound/generated |  |
| 정규화 사양 | identity/file/compound/generated |  |
| 문서 상태 | identity/file/compound/generated |  |

### Monitor

| Parameter | Type | Unit |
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
| 이름 | identity/file/compound/generated |  |
| 사진 | identity/file/compound/generated |  |
| 제조사 | identity/file/compound/generated |  |
| 정규화 사양 | identity/file/compound/generated |  |
| 문서 상태 | identity/file/compound/generated |  |

### TabletPC

| Parameter | Type | Unit |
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
| 이름 | identity/file/compound/generated |  |
| 사진 | identity/file/compound/generated |  |
| 제조사 | identity/file/compound/generated |  |
| 정규화 사양 | identity/file/compound/generated |  |
| 문서 상태 | identity/file/compound/generated |  |

## Field semantics and formatting

Use the schema in `backend/app/products/schema.py` and the shared projection contract. Keep quantity, dimensions, integer, enum, bool, list, date, warranty and price types distinct. A field without a template parameter is retained as an unmapped fact, not discarded. Per-version configuration constraints and SKU combinations must keep their scope and source IDs.

CPU core/thread display is `6 코어 / 12 스레드`. Compatible unspaced input is normalized to this form. CPU TDP, PBP and MTP are distinct; do not infer one from another or merge multiple watt values. Preserve conditions such as the meaning stated in parentheses. Display normalization does not convert MHz to MT/s, decimal storage units to binary units, or mAh to Wh.

`validate_document` lays out the product infobox itself: parameters in the category's `infobox` order from `schema.py`, one `|name=value` per line, then any parameter outside that order in its written order. Configuration parameters (Case `CPU 높이`, `GPU 크기`) keep their written order among their own slots, because configurations are numbered by it. Empty parameters are dropped; values, references and markup are kept as written apart from the display normalization above. A value that starts with list, indent or table markup starts on its own line. Duplicate parameters are reported and the infobox is left as written.

A photo parameter takes a verified Wiki filename only. Do not insert a URL or embedded file markup. Missing photos are not filled from another model. See [images](images.md).

## Read-only inventory

`app.cli.infobox_inventory` enumerates namespace-0 pages transcluding templates declared by CATEGORIES, using API continuation. It reads current page IDs/revisions and validates embedded projections against visible infoboxes. It does not edit Wiki pages or database records.

```sh
cd backend
.venv/bin/python -m app.cli.infobox_inventory --max-pages 10 --output /tmp/inventory.json
.venv/bin/pytest -q tests/products/test_infobox_inventory.py
```

Use `--api-url` for an isolated Wiki. Failed reads fail the command rather than certifying incomplete coverage. Statuses include valid_projection, legacy_without_projection, stale_or_invalid_projection, multiple_product_templates, missing_page_or_revision, missing_wikitext and audit_error.

`agent_ready_candidate` is a structural classification: valid projection, asserted root fields linked to existing source IDs, explicit production status and no obvious test-title flag. It does not verify manufacturer claims, SKU applicability, image rights or publication authorization. Test-like pages remain in the inventory.

## Format-only migration review

```sh
cd backend
.venv/bin/python -m app.cli.infobox_format pages.json
```

Input pages contain title, revision_id and wikitext. The report classifies fields as already_standard, format_only, unresolved, preserved_reference or composite_or_identity. It always reports writes=none. The CLI's --apply does not log in or edit a public Wiki.

Review before/after values, units and conditions. Preserve body text, photo filenames, references, categories and SKU JSON. `migration_plan()` requires the saved and live revisions to match. `apply_approved()` takes explicitly approved titles, current revisions and a separately authorized writer; revision conflicts stop it. Repeated format-only planning should produce no further change. Rebuild display hashes only from the final preserved content.

TemplateData and forms derive from schema definitions. Template edits and index refreshes are separate authorized operations; a proposal does not apply them. Existing Cargo/default-form behavior is preserved. See [product projection](product-projection.md), [HDD schema](hdd-schema.md), [RAM family facts](ram-family-specs.md) and [publication](publication.md).
