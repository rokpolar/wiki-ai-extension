# Changelog

Runtime and contract versions are defined in [versions.py](backend/app/core/versions.py). This file records user-visible changes without maintaining a second version registry.

## Unreleased — sources checked against the server's own read

- **Source snapshots:** `fetch_source_url` and `fetch_product_source` keep what the server read and return a `snapshot_id`.
  - **What is kept:** the requested, final and canonical URLs, the fetch time, HTTP status, method, content hash, truncation, and the text, tables and extracted specifications the tool returned.
  - **Failed fetches** are kept too.
  - **Storage:** kept 30 days in a new `source_snapshots` table (at most 256 MB) and never published.
- **Bot-protection pages:** a challenge page served with HTTP 200 (Incapsula, Cloudflare and the like) is now `success=false`, `error_type=remote_block`, instead of a successful read with empty text. ASRock Industrial's site is one of these.
- **Evidence checks:** `validate_document` compares each web source with its snapshot (`sources[].snapshot_id`, else the newest snapshot of the URL) and reports a level and reasons in `verification.sources`.
  - **`server_verified`:** every quoted number is on the page with its unit, and at least 80% of the quote's meaningful words are there too (at least two words; two-letter Korean words count, particles are removed). The page names the model, and a source's revision as a whole; a short label such as `A` counts only after Rev or Version.
  - **Units and numbers:** rates and sizes stay different units (MB/s is not MB, and Mbps is bits). TBW matches TB only under an endurance heading. A number written beside a name (M.2, PCIe 4.0, DDR5) must appear with that word. Dates must be written as dates. A revision target that names no infobox fails. English rows without numbers are compared.
  - **Rows:** the quote must hold each cited row's numbers with their units. Rows are compared in their standard form, and each infobox is compared for an unscoped target. Exact scales count (GB/TB, MB/s/GB/s, MHz/GHz, mm/cm, g/kg, TBW=TB), and a list's trailing unit applies to each value. Dates are compared by year, month and day. Rows without numbers are listed as not compared.
  - **Snapshot choice:** the newest successful read of the requested or final URL, never a shared canonical URL. Submit reuses the snapshots validate used. Signed or token URLs are not kept.
  - **`unverified`:** read but something did not match, or the page is missing.
  - **`client_reported`:** never read, or blocked or timed out.
  - **`conflicting`** and **`not_checked`** (user material) are also reported.
  - **Not blocking:** the checks never block publication, and `server_verified` means the quote is real, not that the fact is right.
  - **Separate results:** format, source access and quote match are reported apart. `verification.claims` becomes `server_verified`, `partly_verified` or `unverified` instead of always `unverified`.
- **Record:** each published source in 정규화 사양 keeps `verification: {level, snapshot_id}`. Older sources have none.
- **Run report:** `get_document_run`'s `last_validation` counts the source levels.
- **Writer instructions:** quote fetched text and pass its `snapshot_id`.
- **Versions:** PRODUCT_SCHEMA_VERSION `2026-11-27.1`, SERVER_VERSION 0.38.0.

## Unreleased — compact document responses and per-document run status

- **`prepare_document(compact=true)`:** leaves out the editorial policy (`policy_version` stays) and the record JSON Schema. It keeps the category's `fields`, `configurations` and `infobox_research`, and says how to get the rest. For a case page the response drops from about 80,000 to about 6,000 characters.
- **`get_product_schema(include_json_schema=false)`:** leaves out the JSON Schema the same way.
- **`validate_document(compact=true)`:** leaves out the rendered preview HTML and the unified diff, and adds `diff_summary` with the changed line counts. Errors, questions, warnings, coverage, the render check, removed sections, hashes and the wikitext to submit are unchanged.
- **`get_document_run`:** each document now has `last_validation` and `missing`, or null if it was never validated.
  - `last_validation` is the latest validation's ready state, outcome, remaining error codes and fields, open question count, warning codes and check time.
  - `missing` is the applicable core and recommended rows still empty then.
  - The summary is kept in a new `document_validations` table, created at start-up. The stored preparation is not changed, and no article text is kept.
- **Defaults unchanged:** without `compact`, every response is as before.
- **Writer instructions:** use compact responses after the first document of a run.
- **Versions:** SERVER_VERSION 0.37.0.

## Unreleased — category statistics and product page search

- **`get_category_statistics(recent_days=7)`:** new read-only tool.
  - **Per category:** total product pages, how many were created and edited in the last `recent_days` (1 to 90), and the latest creation and edit times. Pages the creation log lacks (imported or moved) are counted apart as `created_at_unknown`.
  - **No page text:** it reads only template transclusions and the page-creation log, and reuses the result for five minutes. A client no longer has to audit every category to choose one.
- **`search_wiki_pages` filters:** new `category`, `manufacturer`, created and updated date ranges, `sort` (title, created_at, updated_at), `descending` and `cursor`.
  - **Product pages only:** with any of these, the search covers only product pages (no redirects or review subpages).
  - **Response:** `results` (category, first creation, last edit), `total`, `next_cursor` and `complete`, as well as `pages`.
  - **Manufacturer:** matches the start of the title, ignoring case and spacing.
  - **Cursor:** a cursor from other filters is refused.
  - **Unchanged:** a call with only `query` and `limit` searches every title as before and returns the same response.
- **Writer instructions:** point to the statistics tool for choosing a category.
- **Versions:** SERVER_VERSION 0.36.0.

## Unreleased — 4X4 boards and HDD capacity in TB

- **MoDT 4X4:** MoDT 사이즈 accepts `4X4` (key `4x4`), the 10.4 × 10.2 cm board ASRock Industrial's 4X4 series uses. Motherboard keeps its own list without it. Intel NUC boards (UCFF, 4 × 4 in) are a different size and are not 4X4.
- **HDD capacity in TB:** an HDD's 용량 may be written in TB (`24 TB`, `1.5 TB`). It is stored in GB as before (1 TB = 1000 GB exactly, as drive makers define it) and shown in TB from 1000 GB. Other capacities still refuse a unit conversion. Existing HDD rows such as `18000 GB` read as before and are rewritten to `18 TB` on their next save.
- **Contract:** the projection contract's MoDT form_factor gains the 4X4 label (pinned sha256 updated; the filter's copy changes with it).
- **Versions:** PRODUCT_SCHEMA_VERSION `2026-11-25.1`, SERVER_VERSION 0.35.0.

## Unreleased — SSD family facts reach the saved page

- **Fix:** a saved SSD family page now stores its family facts (`capacity_gb`, `read_speeds`, `write_speeds`, `endurance_tbw`, and the heatsink when every SKU agrees) in `정규화 사양`. In 0.34.0 the document pipeline projected the normalized record, which did not carry the SKU summary, so the filter found no family values. Crucial T700 (revision 1350) was saved without them.
- **Versions:** SERVER_VERSION 0.34.1.

## Unreleased — SSD SKUs

- An SSD sold in several capacities now keeps one SKU per capacity (and heatsink option), as RAM keeps memory kits.
  - **Each SKU** in `skus` states `capacity_gb`, `read_mbs`, `write_mbs`, `endurance_tbw`, `heatsink`, and a flat launch price (`price_amount`, `price_currency`, `price_region`, `price_as_of`). The price is flat so the `SKU 사양` JSON row never nests objects.
  - **Generated rows:** 용량, 읽기/쓰기 속도 and 내구성 are generated from the SKUs as lists (`1000 / 2000 / 4000 GB`, `읽기 11700 / 12400 MB/s / 쓰기 9500 / 11800 MB/s`). 방열판 여부 is shown when every SKU agrees. The SKU rows go in `SKU 사양`.
  - **Reading:** the reader reads these list rows back into `capacity_gb`, `endurance_tbw`, `read_speeds` and `write_speeds`. A single value stays the old quantity.
  - **Projection:** where every SKU states a spec, the family fact is what the SKUs state, so the projection carries what the infobox shows: one value stays a quantity (`capacity`), several become a set (`capacity_gb`, `read_speeds`, `write_speeds`, `endurance_tbw`), and the heatsink is kept only when every SKU agrees. A scalar or unknown left beside those SKUs is dropped. The summary is added after validation and cites the SKUs' sources, so a SKU whose source applies only to its option still validates. A spec some SKU leaves out keeps the family fact as written and gets no list row.
  - **Revision pages:** SSD SKUs on a page with one infobox per hardware revision are refused for now.
  - **Filter:** the family speed sets share the filter's 읽기 속도 and 쓰기 속도 fields with single speeds. The filter lists each SKU as its own row, as it does for DRAM, so capacity, speed, endurance and heatsink constraints must all hold for one SKU.
  - **Missing-spec checks:** a spec every SKU states counts as stated in validation coverage and the audit. A per-SKU launch price counts only with its currency, region and date.
- **Reading a page without a projection:** a row that one of the fields sharing it reads (용량 as one size or as a family's list) is no longer also reported as unresolved for the others. This was also true for RAM.
- **Format checks:** the `SKU 사양` format check keeps the generator's escapes for `|`, `{{` and `<`. A thousands separator in an SSD speed (`7,450 MB/s`) is reported as a format problem, as before, instead of failing the rewrite.
- **Shared SKU helpers:** SKU keys, summary rows, linking and reconciliation now take the category, so RAM and SSD share them. RAM output is unchanged.
- **Writer guidance:** `get_product_schema` returns an SSD `family_example`, and the writer instructions say not to keep per-capacity specs only in a body table.
- **Contract:** the projection contract gains the four SSD fields (pinned sha256 updated; the filter's copy changes with it).
- **Template:** needs sffwiki's `Template:SSD` TemplateData `SKU 사양` entry.
- **Versions:** PRODUCT_SCHEMA_VERSION `2026-11-24.1` (saved drafts revalidate), SERVER_VERSION 0.34.0.

## Unreleased — validation and audit agree on what is missing

- **Fan static pressure in `mmH2O`:** the shared value parser now matches a schema unit that contains a digit, so `1.66 mmH2O` reads as it validates. The audit had reported every fan's 최대풍압 as `INFOBOX_VALUE_NONSTANDARD`.
- **Source locators:**
  - Validation no longer fills a missing locator with `본문 근거`, the placeholder the audit then reported.
  - A source an edit supplies (other than `user_provided`) with no locator or a placeholder one gets `source_locator_required`.
  - Sources already stored on a page are untouched.
  - One shared list of placeholder locators (`products/facts.py`).
- **Applicability rules** (`products/applicability.py`), shared by validation and the audit. A row that cannot apply is never reported missing:
  - a radiator on an air cooler;
  - a protocol on a SATA drive;
  - a heatsink on a 2.5-inch drive.
  
  The audit reads the deciding value from the stored record, else from the visible row, and a missing deciding value never rules a row out. Recommended fields (with the PSU list) moved there from the audit.
- **`coverage` in validation:** `validate_document` returns `coverage` — the applicable core and recommended rows still empty, named by row. That is what the audit would report after publication. It never blocks.
- **Writer instructions:** write `해당 없음` for a row that cannot apply, give each source a locator naming the table or section read, and research the coverage rows before submitting.
- `validate_document`'s description changed, so its contract hash changed; its shape did not. SERVER_VERSION 0.33.0.

## Unreleased — MoDT category

- New product category `modt` (template `MoDT`) for Mobile on Desktop boards: desktop-style boards with a soldered laptop processor. Socketed boards stay `motherboard`.
- **Rows:**
  - processor: 프로세서, 코어/스레드, 최대클럭, TDP, 내장그래픽
  - memory: DDR 버전, 메모리 슬롯, 최대 메모리 용량
  - board: 사이즈 (the motherboard form factors), 크기 (W×D), M.2, PCIe 슬롯
  - other: 무선, 쿨러 (a cooler sold with the board), 출시일, 가격
- **Core facts:** processor, form factor and memory type.
- **Shared rules:** the motherboard form-factor enum is one shared definition, `BOARD_FORM_FACTOR`. The composite `코어/스레드` row now belongs to any category whose infobox has it, not to the CPU alone; CPU output is unchanged.
- `get_product_schema`'s description now lists every category, `modt` included; it also listed none of hdd, laptop, minipc, monitor and tablet_pc before. Its contract hash changed; its shape did not.
- **Needs** sffwiki's `Template:MoDT` and `Form:SFFWiki MoDT`. The projection contract gains `modt` (pinned sha256 updated; the filter's copy changes with it).
- SERVER_VERSION 0.32.0.

## Unreleased — research order and searched-vs-unsearched reporting

- The server instructions and the `get_product_schema` research guide (`infobox_research.instructions`) now give product research an order. They change only wording; tool shapes, contracts and the record model are unchanged.
  - Read the category's targets. A target whose `record_paths` point to a schema item with `major=true` is researched first; an empty field is never a conflict and never blocks submission.
  - Fill everything the model's official specification page states, then search other sources for the targets it does not state. The official page is the first source, not the only one: values it gives only for a series, a range or another variant are cross-checked.
  - Search press releases and launch news for release dates and launch prices.
  - Leave unsourced values empty, but keep a research log and report per document which empty targets were searched without result (with the sources actually opened) and which were not searched. A batch report includes the same split.
  - Compare the candidate with the targets before submission. After publication `audit_wiki_pages` may be run on the page; empty fields are classified from the research log, not from the audit.
- SERVER_VERSION 0.31.2.

## Unreleased — PSU forms show their names

- A case's `파워서플라이 호환` now shows the PSU forms by name (`SFX, SFX-L`, `ATX`, `Flex ATX`, `외장 전원 어댑터`) instead of the stored keys (`sfx, sfx_l`). The keys are unchanged; one label table (`PSU_FORM_LABELS` in `schema.py`) now serves both this list and a PSU's own `폼팩터`. Any spelling still reads (`sfx_l`, `SFX-L`, `sfx-l`), and recovering an edited page whose hash covers the old keys treats a choice cell that names the same choices as unchanged (this generalizes the 80PLUS case rule). Existing pages keep showing the keys until they are re-saved: the live wiki has neither string functions nor Scribunto, so `Template:Case` cannot relabel a list. The projection contract does not carry list item labels, so it is unchanged. SERVER_VERSION 0.31.1.

## Unreleased — motherboard wireless row

- Motherboards get a `무선` row after `M.2` (`fields.wireless`, text, cited like 칩셋 and 전원부): the Wi-Fi/Bluetooth module as the maker names it, such as `Wi-Fi 7 (Realtek RTL8922AE), Bluetooth 5.4`, or `해당 없음`. Boards whose PCB revisions differ only in the wireless module (GIGABYTE B860I/B760I AORUS) can now take one infobox per revision, with the module stored per revision and everything else once. Needs sffwiki's matching `Template:Motherboard` row (shown only when filled, so existing pages render unchanged). The projection contract gains the field (pinned sha256 updated; the filter's copy changes with it). The audit lists 무선 among the motherboard's recommended specs. SERVER_VERSION 0.31.0.

## Unreleased — 80PLUS shows its certification name

- The PSU `80PLUS` row now shows the certification as it is written (`Bronze`, `Platinum`), not the stored key (`bronze`, `platinum`). Any spelling still reads as before, so existing pages keep validating unchanged; a page the server lays out again, such as a revision page or a re-saved one, shows the name. The projection contract gains the labels (`shared/product_projection.json`, pinned sha256 updated; the filter's copy changes with it). SERVER_VERSION 0.30.1.

## Unreleased — one infobox per hardware revision

- A model whose sources name several hardware revisions is one page with one complete infobox per revision: the same `이름` and `제조사`, its own `버전` (new parameter, right after `이름`) and all of that revision's specs. All of them belong to one Product Record. A spec every infobox states identically is stored once in `fields`; the rest is in `revisions[].fields` for the revisions that state it, so a spec is never attributed to another revision. Colors and minor options stay SKUs, separately marketed models keep their own page, and the server never creates a revision the sources do not name. Single-infobox pages generate and validate as before. On the 2026-11-22 snapshot of the 339 live pages, the reader and the audit give the same result as main on every page except the two pages below, which gain only a low-severity audit issue.
- Record shape (PRODUCT_SCHEMA_VERSION `2026-11-21.1`): a `revisions[]` item is `{name, hardware_revision, fields, configurations}`; one written without `hardware_revision`, as older records were, is named by its `name` and kept as written. `normalize_record` returns `infoboxes` (one per revision) and no longer returns `revision_sections`; `infobox_fields` is the first of them with `revision_infoboxes=True`, and otherwise the one infobox of common facts an older page shows, as on main. A record is held to the rules of a page with one infobox per revision only where it is one (`normalize_record(..., revision_infoboxes=True)`: validating, reading and linking such a page): each revision names a non-empty hardware revision and no `variant` (`bad_value`), no two share a `버전` or hardware revision (`duplicate_revision`), no spec or configuration is stated both for every revision and for one (`revision_field_in_common`), and no SKU names a revision the record lacks (`unknown_sku_revision`). An older record whose single infobox keeps its revisions beside it is checked as on main, `variant` and restated common specs included. A source for one revision can back only that revision's facts (`revision_conflict`). On a revision page names, labels and hardware revisions compare by one key that keeps the letters of every script: a `Rev.`/`Ver.`/`V` prefix does not make a revision different (`Rev. A` and `A` are one, and `normalize-record` holds a record with revisions to the revision-page rules and refuses one naming both); a page with one infobox keeps main's duplicate-revision rule and `revision_conflict` comparison; `初期` and `改良` (or `1初期` and `1改良`) are two revisions, two infoboxes named `Example X 初期` and `Example X 改良` are two products, and a label with no letter or digit counts as missing. A revision's ID is `<product_id>@<key>`, derived. A RAM revision's infobox lists the SKUs of every revision and its own. On such a page every fact, source, SKU and conflict is written with its keys sorted, so equal records give equal bytes, and a common `해당 없음` stays in the projection; a single infobox's projection keeps main's bytes, and a record checked under the one-infobox rules writes its revisions as written, adding no default unit. A SKU's `speed_mts` that is not a list of numbers is `bad_value`, never an exception.
- `정규화 사양` stays in the first infobox. Its top-level `display_fields`/`display_hash` still bind that infobox; the new optional `infoboxes` list binds every infobox in page order. The contract version is unchanged.
- One function (`products/reconcile.py`) turns a revision page's infoboxes and the record compared with them into a record. `validate_document` compares a candidate with the wiki revision it edits, else with the candidate's own verified projection; the reader compares a page with its own projection; draft linking compares it with the linked Record. Each infobox is bound to its hardware revision on its own: the compared record's revision with its `버전`, else the candidate's verified projection's, else its label; two infoboxes bound to one revision are `duplicate_revision`. A page whose infoboxes the compared wiki revision certifies unchanged keeps the stored record whole, so a prose edit needs no new sources; a source it adds that targets a row backs only the facts of that row (`infobox:<칸>@<버전>` makes a common fact or SKU each revision's own first), a calculated fact cites its inputs' sources (a common one whose input became each revision's own becomes each revision's own), a `document` source backs none, and a conflict it adds is kept. Any other edit reads every visible row of every infobox from its text with the one row reader validation uses (`products/rows.py`): a row's sources are its own references (a reference used by name cites what the page defines for it) and the sources that target it (`infobox:<칸>` every infobox, `infobox:<칸>@<버전>` one revision's, `document` every row). No row inherits a fact, condition or source, so an agent that changes any infobox cites every row again; a row without one is `missing_source`, named by the target to cite. A row that states what the compared record states in the same scope (common, or the revision of the same key) keeps how that value was derived (`value_origin`, `derivation`, `tolerance`), its derivation pointed at where its inputs now stand and dropped only when it no longer holds; a calculated fact cites its inputs' sources, never a `document` one. What no row can show is kept from the compared record, a wiki page edited since its projection was written included: root facts at the root, a revision's with the revision of the same key. Conflicts and derivation inputs are addressed by revision key while the page is reconciled, so reordering infoboxes keeps each with its revision. A spec is common only when every infobox states it identically, sources included, and it cites no source of one revision, so a page with one revision infobox keeps every spec on it. An optional conflict's row leaves the infobox it is about; one whose fact became common or one revision's, or that shares its row with specs it does not dispute, is `source_conflict_unsettled`. A user source's published evidence is the rows whose facts cite it, so a prose edit never widens it, and publication never changes what a source applies to. A product infobox inside other markup makes a page with a `버전` anywhere invalid (`product_infobox_nested`), and a comment is no part of a `버전`. A generated row with one part, such as `6 코어` or `읽기 5000 MB/s`, reads back, on a page with one infobox too. Unrelated infoboxes stay the `ambiguous_product_infobox` question. New errors: `source_target_unmatched` (a source target `infobox:<칸>` or `infobox:<칸>@<버전>` on a revision page that backs no fact: no infobox has that `버전`, or its row states nothing there; a page with one infobox ignores it as before), `revision_label_required`, `duplicate_revision`, `projection_outside_first_infobox`, `duplicate_infobox_parameter` (a revision infobox repeats a parameter, which every consumer refuses), `sku_revision_mismatch` (a SKU row names another infobox's revision), and `revision_infobox_removed` when an edit drops a revision's hardware revision without `edit_policy="replace"`; the policy check every write path runs reports it, web edits included, and renaming a `버전` whose projection keeps its hardware revision removes nothing. A page with one infobox and revisions kept in its projection (SSUPD MESHROOM D, LIAN LI A4-H2O, the only two live) validates as on main and gets the warning `revision_infoboxes_missing` (audit: `REVISION_INFOBOXES_MISSING`, low); nothing converts it automatically.
- `get_wiki_page(include_product=true)` and the reader return, for a revision page, `infoboxes` (`revision_id`, `name`, `hardware_revision`, `infobox_fields`, `display_valid`), `revision_views` and `common_view` (facts the schema does not know stay out of the views). The stored record is rebuilt from `정규화 사양` and used only when it passes the revision-page rules above; the page is certified (`projection_valid`) only when every infobox is bound in its order under its display hash and shows what that record generates for its revision, so whatever validation writes reads back certified. Otherwise every row is read as validation reads it, composite and configuration rows included, citing stored sources only by its own references (told apart by `group` and `name`, an ungrouped one naming a source by its ID), and only what no row shows is kept; a row the reader cannot read is listed in `unresolved_fields` with its revision, and so is a row citing a source for another model or hardware revision, which the reader does not attach, with `reason` `model_conflict` or `revision_conflict` as validation reports it, and a SKU row naming another revision is not read into its infobox. `changed_infobox_fields` names the rows that differ from what the projection generates. A page that stores no Product ID names its revisions under the one its identity, or its `제조사` and `이름`, derives. A single infobox is found by its category's template name and read as on main. `infobox_problems` names why a page with several infoboxes is not one product; such a page, including one that also carries another product's infobox, reuses nothing from its projection, and a linked page that gains another product's infobox counts as edited (`stale_status`). `find_matching_product_pages` lists a valid revision page's `revisions` with the `revision_id` the reader names each by and matches a query naming one only under the model its infoboxes name. Dataset fact rows of a revision carry `revision_id`, also for a revision written with only its name. Linking a draft to a Record holds the Record to the revision-page rules, compares each infobox with what the Record generates for its revision and reports a row only when the facts it states differ, so a row with a reference or a DRAM page listing only its SKU rows links to the record it read back as; it also checks that each infobox is bound to the Record's hardware revision (`revision_hardware_mismatch`), and checks a RAM page with one infobox against every SKU. The audit adds `REVISION_INFOBOX_INVALID` (high) and `REVISION_INFOBOXES_MISSING` (low), counts a spec with a row as filled on a revision page only when every infobox's row states it (a row of several specs, such as `코어/스레드`, only when it reads as all of them, references stripped), and checks every infobox's photo. The render check looks for each revision's values in that revision's whole infobox table, whether its header shows `이름 · 버전` or `버전` after a line break, and the format migration fixes each infobox on its own, counting infoboxes of one category. A web edit never saves a revision page's projection stale: an edit to its rows drops it, a draft of a published revision page without one needs `validate_document` again, and a web edit that leaves a new draft a revision page without one is refused, a single-infobox draft grown into one included (both `revision_projection_required`); a single infobox still drops a stale projection only on a draft of a draft. Publishing a revision page captures the record it publishes for the dataset export, and a configuration fact of a revision written with only its name carries that revision's ID; a single infobox is captured as on main.
- Needs the matching `버전` parameter in each wiki template (TemplateData, header; every infobox stores its Cargo index row and the filter counts each page once) from the sffwiki repository before such a page is published; this change does not touch the wiki.
- Editorial policy `2026-11-21.1` (`product_identity`; saved drafts revalidate), SERVER_VERSION 0.30.0. The `get_product_schema`, `prepare_document` and `validate_document` descriptions changed, so their contract hashes changed; tool shapes did not.

## Unreleased — automation publishes without asking, and list items stay whole

- The automation account's `replace_and_publish` now only skips the consent step on every path. The legacy Product Record draft path no longer promotes its edits to `replace_product`. A draft rebuilt from a Record that drops existing sections, references, categories or files is still saved, but its validation fails under `preserve` and it cannot be published; revalidation and web edits keep `preserve`. Removing content needs an explicit `edit_policy="replace"`. `replace_product` is gone: a stored draft that carried it validates as `preserve`.
- Typed infobox values are read without losing text, or refused with `unparsed_infobox_value`.
  - A fact a visible row states is always read from that row. The embedded 정규화 사양 keeps only what no row shows (sources, aliases, a hidden condition), because its display hash binds the text, not the items read from it. Before, a projection with a matching hash replaced the parsed facts, so forged or previously split items survived validation. A stored fact for a shown row that the row's reading does not produce, such as a scalar `capacity` beside the `용량` set of a DRAM row, is dropped. On the live pages this corrects 15 projections whose items were split inside parentheses (12 Intel Core Ultra `memory_support`, 3 GIGABYTE `m2_slots`) the next time each page is validated, keeping their sources.
  - A list splits only at commas and semicolons outside matched brackets (`()`, `[]`, `（）`) and links, so `DDR5 (UDIMM, ECC), DDR4` stores two items. An unmatched bracket is refused. The display formatter uses the same splitter.
  - Refused: a list value with a comma directly between digits (`12V-2x6 (1,000 W 모델)`, `600,800 RPM`, `2,5"`); a value with a template or parameter left after references are removed (`{{nowrap|5,200 MT/s}}`), also in composite rows such as `코어/스레드` and in configurations; a non-text value spanning lines, `<br>` or bullets; a tag other than bold and italic. `{{!}}` reads as `|`. Free text keeps line and bullet boundaries as `; `.
  - A configuration row is split after its references are removed, so a citation's semicolon cannot add a configuration, and text left unread in a configuration (`최대 70 mm (측판 제거 시)`) is refused instead of dropped.
  - None of the refused forms appears on the 340 live product pages; the 19 embedded list fields in the 16 open production drafts agree with this reader.
- A web edit of a saved draft cannot change the generated 정규화 사양 (`generated_parameter_edited`), add a parameter whose name holds markup (`infobox_parameter_name_markup`), repeat a parameter (`duplicate_infobox_parameter`) or add a second product infobox (`multiple_product_infoboxes`). When it changes a visible row, the now-stale 정규화 사양 is removed rather than kept.
- A dash counts as a range only between digits outside a condition, so `1000 RPM (low-noise)` and `1000 RPM (20-40%)` are no longer nonstandard values. A heading made only of text and links is compared by its words, so linking it (`== [[포트 구성]] ==`) or changing its spacing is not a removal; a heading with templates, parameters or tags (`<math>`, `<sup>`) is compared as written.
- Editorial policy `2026-11-20.2`, so saved drafts revalidate. SERVER_VERSION 0.29.0. No MCP tool shape or description changed.

## Unreleased — edits keep existing sections

- Under the default `edit_policy="preserve"`, validation now refuses an edit that removes or renames a section heading (`removed_existing_content`, `kind: "section"`), as it already did for references, categories and files. Before, a dropped section was only listed in `removed_sections`. Repeated headings, such as one `호환성` per version, are counted, headings inside a wrapping tag such as `<div>` are included (not those in template arguments or references), and titles are compared as written apart from comments. Removing or renaming a section needs `edit_policy="replace"`, and a web edit of a draft saved with `replace` keeps that policy.
- The automation account's `replace_and_publish` policy does not change what a `prepare_document` edit may remove; `edit_policy` decides that. The server instructions and the `edit_action` of `find_matching_product_pages` no longer tell that account to replace existing content. (At the time the legacy Product Record draft path still used `replace_product`; see the entry above.)
- The format check no longer reads a dash inside a name as a measured range. `DDR5-5200`, `Mini-ITX`, `12V-2x6` and similar values in text and choice lists are standard, so the audit stops reporting them as `INFOBOX_VALUE_NONSTANDARD` (244 to 17 on the live product pages). Numeric lists such as `팬속도` still refuse `600-2000 RPM`. A list value with a comma that could group thousands (`1,000 W`, `600,800 RPM`) is left as written instead of being rewritten by a guess.
- Known limits of the section check, none used on the live product pages: an HTML heading (`<h2>`) is not read as a section, and a heading line followed by text on the same line still reads as a heading.
- Editorial policy `2026-11-20.1`: saved drafts revalidate under the section check before publication. SERVER_VERSION 0.28.0. The `prepare_document` description changed, so its contract hash changed; tool shapes did not.

## Unreleased — motherboard memory and board size rows

- Motherboard infoboxes show `메모리 슬롯` (`2 슬롯`), `최대 메모리 용량` (`96 GB`) and `크기` (`170 × 170 mm (W×D)`), after `DDR 버전` and `사이즈`. These facts were stored before but had no row. `product_projection.json` now names these visible parameters instead of the hidden `@memory_slots`, `@memory_max_capacity` and `@dimensions`, so the filter checks them against the page; the filter's bundled copy and pinned examples change with it. Needs the matching Template:Motherboard, form and filter contract change from the sffwiki repository.
- A stored fact whose infobox row neither the saved page nor the edit shows is kept on an infobox edit, since no writer removed it. A dimension written with a condition after its axes reads back. The mixed-revision check no longer compares the generated `정규화 사양` or `문서 상태`. A note or reference after a size's axes no longer exempts it from the SFX axis check, and the wiki reader keeps a size's condition.
- Follow-ups, also on main: a size with a tolerance (`±1 mm`) or a note with parentheses does not read back, as for PSU and Case sizes; the filter's text fallback compares `슬롯` and `개` inconsistently and does not convert TB to GB. SERVER_VERSION 0.27.0; PRODUCT_SCHEMA_VERSION is unchanged because record shapes did not change, so saved drafts stay current.

## Unreleased — the server lays out the product infobox

- `validate_document` now writes the product infobox in the category's parameter order, one `|name=value` per line, with parameters outside that order after it in their written order and empty parameters dropped. Before, the model's order, spacing and empty parameters went to the wiki as written. Values and references are unchanged. SERVER_VERSION 0.26.0.
- Validating the text that `validate_document` returned failed for any infobox with a price, because the server's own display form (`192 USD (US, 2022년 1월)`) did not parse back. Prices now read with the shared parser. On the 301 live product pages that validate as ready, 63 failed this way; none do now.
- Numbers with a thousands separator need 1-3 digits before the first comma, in prices as in every other quantity: `1,99 USD` and `1234,567 USD` are rejected instead of read as 199 and 1,234,567. `65.0 W` reads as 65 W instead of raising an error. Runs of spaces in a text value or a condition no longer change the stored facts.
- An infobox parameter name with a comment or template call is refused (`infobox_parameter_name_markup`), because it hides which name MediaWiki matches. No live product page has one. An infobox with a positional parameter is left as written. A refused infobox is returned exactly as written, with no photo added. Values with markup or line breaks are no longer flattened by display normalization.

- Configuration parameters (Case `CPU 높이`, `GPU 크기`) keep their written order among their own slots, because configurations are numbered by it; indexed conflicts keep meaning what they meant on main. A layout that would join markup across parameters, such as an unclosed comment, is not applied. An optional conflict no longer doubles when the returned text is validated again, and the projection writes identity in a fixed key order.
- Known limits: a value's internal spacing is normalized even on an unchanged edit; facts retained from an existing projection keep the key order they were stored with; RAM `용량=65.0 GB` is still reported as unparsed, as before. Follow-ups, also on main: an indexed optional conflict sent again on revalidation is stored twice once it gains `alternatives`, a caller conflict's key order, or a source's `applies_to` key order, changes the projection bytes; and `DDR4; DDR5` displays differently from `DDR4, DDR5` though both read as the same facts.

## Unreleased — infobox order follows the wiki templates

- Each category's infobox parameter order now comes from one tuple in `schema.py` that matches the wiki TemplateData (pinned in `backend/tests/fixtures/sffwiki_param_order.json`; `scripts/check-infobox-order.py --site-root <sffwiki>` compares it with the site repository). Case, CPU, GPU, SSD, HDD and accessory had drifted. `get_product_schema` lists `infobox_research.targets`, and validation lists `missing_fields`, in that order; TemplateData proposals use it as `paramOrder`. Some `unresolved_fields` from `get_wiki_page(include_product=true)` come back in a different order as a result. SERVER_VERSION 0.25.1.
- `schema.py` is now the one definition of every field, including the filter-only labels, projection keys and price basis that `product_projection.json` used to hold separately. `get_product_schema` shows them as `label`, `projection_param` and `price_kind`. The JSON is checked against the schema and its bytes are unchanged.

## Unreleased — review photos go with their review on request

- Deleting a review page (`제품/후기/<작성자>`) lists its photos in the dry run (`files`). A photo can go with the page only when it is a local, non-redirect file whose every version the connected account uploaded, that no other page embeds or links to, read in full while no wiki jobs are pending. The AI asks the user and passes the approved `file_page_id`s as `delete_file_ids`; those, and only while still eligible, are deleted after the page, each rechecked first and reported in `file_deletions` (`deleted` true, false or null when unknown). A page-only delete skips the photo scan. Before, a deleted review left its photos behind. SERVER_VERSION 0.25.0.
- Known limits: MediaWiki has no conditional delete, so a reupload in the moment between the final recheck and the delete request cannot be excluded, and links to a photo through `Special:Redirect/file` or `Special:FilePath` (like links from other sites) are not recorded by MediaWiki and cannot be seen. MediaWiki also caches the job count for about a minute.

## Unreleased — readable refusals and deleting your own review

- `delete_wiki_page`, `move_wiki_page` and `set_representative_image` return refusals as `ok=false` with `error_code` and `message`. Before, any refusal reached ChatGPT as a bare "Error executing tool …" with no reason. SERVER_VERSION 0.24.2.
- `delete_wiki_page` may delete a review page when the connected account made its first revision (`review_page_not_own` otherwise, including a hidden creator). Editing and moving reviews stay refused, and deleting still needs the wiki `delete` right.

## Unreleased — one-step review posting

- `submit_review` saves in one call when the user asks to post (`dry_run` now defaults to false); a preview is only for when the user asks for one. SERVER_VERSION 0.24.1.
- The tool keeps the user's text as written and no longer adds headings. A single photo goes only into 대표 사진; a gallery holds the second photo onward.

## Unreleased — assisted review posting

- Added the `submit_review` MCP tool (SERVER_VERSION 0.24.0, 30 tools). It turns review text, attached photos and an optional source URL that the user supplies into a new `제품/후기/<username>` page, saved under the connected account with 작성자 fixed to it. `dry_run` defaults to true. Source URLs appear under `== 출처 ==`; images from the source page are never uploaded. A product page without `{{후기 목록}}` gets an `== 후기 ==` section.
- `create_review_page` is the only write path past the review guard, and it only creates. Editing, moving and deleting review pages stay refused.

## Unreleased — host operations moved out

- Removed the `ops/`, `backup/` and `sffwiki/` folders (cron, systemd, backup, health-check and MediaWiki page sources) and the tests that only exercised them. They live in `infra/` of the private sffwiki repository and run from `/opt/sffwiki/site`.
- Added `scripts/install-release-path.sh`, a self-contained release switch. It only repoints `/opt/sffwiki/current` and no longer reads `/etc/sffwiki/operations.conf`. AI deploys use it in place of `ops/install-release-path.sh`.
- Added `docs/operations.md` with the deploy steps and the request report and document quality audit notes that were in `ops/README.md`.

## Unreleased — registration moved out

- Removed the DCInside registration approval service (Celery worker and beat, the `registration` compose profile, the DCInside client, the `AUTO_APPROVAL_*`, `MW_APPROVAL_*`, `CELERY_*` and `DC_*` settings and the Celery dependency). It runs from the `registration/` folder of the sffwiki repository.
- Removed the admin dashboard of automatic approval logs (`/admin/dashboard`, `/api/admin/dashboard/logs`). Its only writer moved with the service, so it has shown no new entries since the 2026-11-16 cutover.
- The registration SQLite schema group is gone from `storage/schema.py`. It was created only in the separate approval database, never in the document database.

## Unreleased — tooling and configuration

- `PLUGIN_PUBLIC_URL` has no production default; the MCP server refuses to start without it. The HTTP user agent and the infobox inventory CLI derive their URLs from settings.
- mypy covers drafts, policy, audit, api and services in addition to the earlier packages. CI checks every shell script with `bash -n` and ShellCheck errors, and ruff covers all of `scripts/`.
- The module import check runs each module in its own interpreter in parallel (one test instead of 213).

## Unreleased — retired code removed

- Simplified editorial guidance and removed heading/author-note style warnings. Required fields, photo filename checks, embedded-instruction errors and reference/category/file preservation checks remain. Editorial policy is now `2026-11-16.1`; saved drafts require current-policy revalidation.

- Removed the obsolete offline quality-audit package, CLI, related tests and repository audit reports. Current read-only Wiki checks and database retention rules remain.

- Draft publication no longer asks for consent inside a tool call; approval always comes from the web workspace. Without one, a draft returns `approval_required` with its web approval link as before.
- Removed code with no remaining caller: the direct-creation upload helpers and `orphan_uploads` writes, the always-discarded style checks and `related`/`extra_warnings` validation inputs, the `promote-dry-run` and dataset export CLIs, the canonical Product ID migrator, unused settings (`MAX_IMAGES`, `DC_MAX_IMAGES`), the unused HDD template copy and empty packages.
- The isolated MediaWiki harness imports the current modules again.

## 0.22.1 — one template-name and SKU rule

- Every template-name comparison uses `core.titles.template_key`: underscores and repeated spaces collapse, and only a `틀:`/`Template:` prefix is dropped. `{{틀:CPU}}` is now validated like `{{CPU}}`; `{{:CPU}}` and other namespaces are no longer mistaken for the template.
- Documents, record comparison and structured reads share `products.memory.load_sku_rows`. A value that is not a list of objects becomes an `unresolved_fields` entry instead of `record.skus`.

## 0.22.0 — one write path

- `create_wiki_page` and text edits through `update_wiki_page` are retired. They write nothing and return `document_workflow_required`; the image-only photo insert, `delete_wiki_page` and `move_wiki_page` remain.
- `prepare_document(edit_policy="replace")` lets a user-requested deletion or rewrite remove references, categories and files. Validation reports `removed_sections` for every edit.
- `find_matching_product_pages` allows automatic editing only for a complete search with one conflict-free title and infobox match. A bad row fails alone with `invalid_product_input`.
- Search and submission share one manufacturer-prefix rule, so "Fractal Terra" and "Fractal Design Terra" match while other models and versions stay distinct.
- An existing page whose revision text cannot be read now fails with `incomplete_revision` instead of being treated as empty.
- `search_wiki_pages` ranks exact and prefix title matches first and drops pages that only match in their body.
- `submit_document` records `answers` like `validate_document`. A preparation owned by another account reports `document_preparation_not_owned`.
- Validation reports `verification.claims="unverified"`: the server checks format and identity, not the caller's observed facts.

## Unreleased — public repository preparation

- Consolidated document writing around prepare, validate and submit, with explicit private draft storage and web management.
- Retired unused product-submission, Work and asynchronous source-extraction paths. Historical product records and selected tables remain readable.
- Preserved observed Product IDs through document validation, private draft storage and review.
- Centralized stable JSON/hash, SQLite lifecycle and schema ownership helpers; separated document, draft, publication and image domains.
- Split image acquisition and backfill modules while preserving leases, authority checks, byte rechecks and recovery behavior.
- Standardized code errors while preserving response shapes and Korean user messages.
- Added contract/hash golden checks, isolated module imports, layered import rules, shared test support, scoped type checking and a coverage floor.
- Kept legacy image migration paths and B001 audit code/data after explicit retention decisions. The approved orphan-job linkage was a data repair, not a Wiki edit.

Repository history rewriting, filter extraction and the public visibility change remain separate approval steps. See [refactor status](docs/refactor-status.md).
