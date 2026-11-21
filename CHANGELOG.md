# Changelog

Runtime and contract versions are defined in [versions.py](backend/app/core/versions.py). This file records user-visible changes without maintaining a second version registry.

## Unreleased — one infobox per hardware revision

- A model whose sources name several hardware revisions is one page with one complete infobox per revision: the same `이름` and `제조사`, its own `버전` (new parameter, right after `이름`) and all of that revision's specs. All of them belong to one Product Record. A spec every infobox states identically is stored once in `fields`; the rest is in `revisions[].fields` for the revisions that state it, so a spec is never attributed to another revision. Colors and minor options stay SKUs, separately marketed models keep their own page, and the server never creates a revision the sources do not name. Single-infobox pages generate and validate byte for byte as before: replaying the 2026-11-20 snapshot, validating each of the 333 live product pages as an unchanged edit gives the same outcome, messages and wikitext, and the reader and audit give the same result on all 340 pages, apart from the two pages below.
- Record shape (PRODUCT_SCHEMA_VERSION `2026-11-21.1`): a `revisions[]` item names its `hardware_revision` and has no `variant`; one written without it, as older records were, is named by its `name` and kept as written. `normalize_record` returns `infoboxes` (one per revision, `infobox_fields` is the first) and no longer returns `revision_sections`. New errors: `revision_field_in_common` (a spec stated for every revision and for one), `unknown_sku_revision` (a SKU names a revision the record lacks). A source for one revision can back only that revision's facts (`revision_conflict`); a `Rev.`/`Ver.`/`V` prefix does not make a hardware revision different, so `Rev. A` and `A` compare equal, as names and as hardware revisions (`duplicate_revision`). A revision's ID is `<product_id>@<key>`, derived. A RAM revision's infobox lists the SKUs of every revision and its own; each revision is written in one key order, so equal records give equal bytes.
- `정규화 사양` stays in the first infobox. Its top-level `display_fields`/`display_hash` still bind that infobox; the new optional `infoboxes` list binds every infobox in page order. The contract version is unchanged.
- `validate_document` reads each infobox with its own sources (`infobox:<칸>@<버전>` targets reach one revision's infobox) and its own revision's retained facts, then splits common from revision facts. A spec citing a source for one revision is never common, and a page with one revision infobox keeps every spec on that revision. Each infobox's hardware revision comes from the candidate's kept projection, else the compared page; hidden facts, SKUs and kept `source_conflicts` follow it, not the label or the position. A row an edit leaves unchanged keeps the facts and sources the page stores for it, and a source newly aimed at one revision's row is added. A user source's published evidence shows only the infoboxes it speaks for. Unrelated infoboxes stay the `ambiguous_product_infobox` question. New errors: `revision_label_required`, `duplicate_revision`, `projection_outside_first_infobox`, `sku_revision_mismatch` (a SKU row names another infobox's revision), and `revision_infobox_removed` when an edit drops a revision's infobox without `edit_policy="replace"`. A page with one infobox and revisions kept in its projection (SSUPD MESHROOM D, LIAN LI A4-H2O, the only two live) validates as before and gets the warning `revision_infoboxes_missing` (audit: `REVISION_INFOBOXES_MISSING`, low); nothing converts it automatically.
- `get_wiki_page(include_product=true)` and the reader verify every infobox against its own hash and return `infoboxes` (`revision_id`, `name`, `hardware_revision`, `infobox_fields`, `display_valid`), `revision_views` and `common_view` (facts the schema does not know stay out of the views). The top-level hash must describe the first infobox, a visible row whose text contradicts the stored fact is read from the text, and a stored fact no row shows keeps its scope. `infobox_problems` names why a page with several infoboxes is not one product; such a page, including one that also carries another product's infobox, reuses nothing from its projection. `find_matching_product_pages` lists a valid revision page's `revisions` with their `revision_id` and matches a query that names one. Dataset fact rows of a revision carry `revision_id`. Linking a draft to a Record compares every infobox exactly with the one the Record makes. The audit adds `REVISION_INFOBOX_INVALID` (high) and `REVISION_INFOBOXES_MISSING` (low), counts a spec with a row as filled on a revision page only when every infobox shows it, and checks every infobox's photo.
- Needs the matching `버전` parameter in each wiki template (TemplateData, header, one Cargo index row per page) from the sffwiki repository before such a page is published; this change does not touch the wiki.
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
