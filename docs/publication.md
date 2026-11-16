# Document and private draft publication

The MCP document tools and the browser workspace share domain services. Runtime, policy, schema and document-contract versions are defined in [versions.py](../backend/app/core/versions.py); tool schemas and annotations are checked against the MCP contract fixtures.

## Prepare, validate, submit and confirm

1. Read the latest target page. For multiple products, use `find_matching_product_pages` and resolve model/revision scope before preparing each document.
2. `prepare_document` binds the target, connected account/Wiki, `run_key` and explicit `publication_intent`. An ordinary create/edit request uses `publish`; an explicit draft-only request uses `draft`. Review/summary requests do not authorize saving. Resume exact preparation retries with the same key; changed intent or target needs a new preparation.
3. Fetch sources and draft the content. Pass actually visited source URLs to `acquire_representative_image` when needed. Acquisition never uploads; pass a verified external candidate ID to `upload_image_candidate` before validation. Call `validate_document`; use its returned final `wikitext` and `candidate_hash`, not an earlier local copy. Product infoboxes trigger product validation even when preparation omitted a product object.
4. Resolve blocking input errors and conversation questions, then validate again. Warnings about style, optional fields or missing photos are not publication approval and do not turn an otherwise valid article into a failure.
5. `submit_document` revalidates the same content, evidence and intent. It does not add a photo to a previously validated candidate. A changed filename or verification digest requires validation again.
6. Confirm `get_document_submission`. `outcome=published` requires the actual main-namespace title, URL and a positive revision. `ready`, `draft_saved`, data storage and HTTP success do not mean public publication.

An explicit private draft uses `submit_document(mode="draft")`, followed by `get_wiki_draft` for the returned ID. Its `management_url` opens the private web workspace. Never silently save a draft after a failed publish request. Direct create/edit tools are for explicit compatible direct operations and approved image-only operations; they do not bypass a document or draft refusal.

MediaWiki content and revisions are the public source of truth. The public embedded projection includes published facts and source identifiers. Private source excerpts and working evidence remain in the execution ledger. Do not collapse conditional configurations or SKU combinations into maxima; preserve existing typed revision data when visible content is unchanged. Preserve an existing Product ID through validation, saving and editing.

## Questions and resume

A blocking decision returns `outcome=needs_user_input`, `workflow_state=awaiting_user`, `decision_required=true`, `question_channel=conversation` and a resume record. The client must show the actual question/options and wait for the user's answer. A timeout, lack of elicitation support or silence is not an answer.

Pass answers to `validate_document(answers=[{issue_id, effect, answer?}])` under the same preparation. Only choices actually issued for that preparation are accepted. Answers do not establish product facts, image ownership or write permission. A new target remains `needs_new_target`; cancellation remains `user_declined`. Unanswered questions remain available in later responses.

`get_document_run(run_key)` reports each document as published, draft_saved, awaiting_user, user_declined, needs_new_target, needs_revision, in_progress or failed. `complete=true` requires every document to be published or draft_saved. The client must report unresolved documents explicitly.

Existing-page identity checks distinguish `same_product`, `conflict`, `unproven` and an explicit `user_decision`. String similarity alone does not establish identity. A conflicting model/manufacturer/revision cannot be accepted by choosing to keep the page. Titles are never changed automatically.

## Retries and uncertain writes

Use the same preparation and idempotency key for an exact submission retry. A changed validated candidate needs a new key under the same preparation. Reconcile an uncertain older submission before starting another write. Late responses from an old attempt must not overwrite newer state or claims.

Publication uses a durable target claim and attempt ledger. MediaWiki receives `createonly` for new articles or `baserevid`/`nocreate` for edits, plus a username assertion. Recovery requires the same attempt marker, author ID, parent revision and content hash. Matching article text alone is insufficient.

Rendering checks are advisory: `ok`, `warnings` and `not_checked` describe observed parser/render evidence. They do not independently verify facts or authorize writes.

## Private draft workspace

`list_wiki_drafts` and `GET /api/mcp-drafts` list only accessible own-account drafts. They support status, category, title, mode, date ranges, completion, sort and a filter-bound cursor. Wiki lookup failure is unknown staleness, not a clean result. Page revisions are queried in bounded batches.

`get_wiki_draft` returns full private wikitext, source/record references, stored validation, current readiness, approval/publication history and versions. The management URL is not a bearer permission. Administrators cannot use it to read another account's draft.

The web workspace renders sanitized MediaWiki previews in an isolated iframe. Unsaved changes must be previewed and saved before approval or publication. Saving creates a new version with the previous content hash as a concurrency condition; the original remains available. A new version does not inherit approval. Published versions remain immutable and can only be parents of a new edit against the latest Wiki revision.

Approval records a time-bounded grant for the exact account, target and hash; it is not a Wiki write. Publishing rechecks session, current groups/permissions, content hash, record binding, policy validation and base revision. Configured automatic-edit policy applies only to verified allowed accounts and eligible existing product documents; it does not authorize unrelated/new targets or bypass conflicts.

Browser writes require a valid approved session, same Origin and CSRF token. The server returns stale/conflict evidence when the Wiki has changed. Preserve the edited text for review instead of overwriting the Wiki.

## Verification and deployment

API and MCP share the existing SQLite volume. Before deployment, back up, start the image against a copy, compare all rows/schema and run isolated real-Wiki checks. Preserve Compose project names, old release images and `PLUGIN_BUILD_COMMIT`. Confirm both readiness builds, logs, the connected profile and the tool contract.

A contract change needs a user-performed client metadata Refresh and a new conversation. Verify prepare → validate → submit(mode="draft") → get_wiki_draft in real client traffic before proceeding past a contract or DB-change gate. Logs and `request_report` must show successful calls, new error codes and retired-tool attempts. Agent diagnostic reads, offline tests and isolated Wiki writes do not count as real client document writing.

See [operations](../ops/README.md), [images](images.md), [security](../SECURITY.md) and [retained refactor work](refactor-status.md).
