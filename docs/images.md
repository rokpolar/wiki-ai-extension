# Images, evidence and backfill

An image has separate file, product-match, reuse-rights, upload and article-reflection states. A URL, official source, caption, caller verdict or host write confirmation does not satisfy all of them. Runtime limits are defined in [config.py](../backend/app/core/config.py); versions are defined in [versions.py](../backend/app/core/versions.py).

## Candidate acquisition

`prepare_document` creates or reuses the scoped image job and makes a bounded check for existing Wiki files. `acquire_representative_image` rereads URLs the caller actually opened. It searches existing Wiki files, official pages/media, Commons and external candidates within configured budgets. External candidates are saved in the common candidate store with stable `candidate_id` values. Acquisition never uploads: pass the selected candidate ID to `upload_image_candidate`, then revalidate the article. Reaching a request/time/candidate limit leaves search partial; no official URL means external search was not performed.

Public HTML extraction considers src/srcset, lazy loading, picture/source, Open Graph, JSON-LD and original download links. Manufacturer adapters can change candidate ordering, but cannot approve identity or rights. The server does not run a browser to bypass blocked/dynamic sources. SSRF validation, redirect checks, size bounds and timeouts apply to downloads.

Files are decoded and inspected as PNG/JPEG/GIF/WEBP using actual bytes. MIME headers do not establish format. Representative-photo quality thresholds are stricter than ordinary attachment structure checks. Corrupt, transparent/placeholder, low-resolution or changed files retain distinct evidence. Inspection does not resize, crop or re-encode originals. Download again before upload and compare the stored SHA-256.

Model evidence must apply to that image and the exact manufacturer, SKU/MPN, color, generation, hardware revision and variant. Shared galleries and missing generation evidence require review. Scores determine review order, not permission. A current official page can still be insufficient for automatic matching.

## Reuse rights and authority

`register_external_image` records a candidate without uploading yet; pass `preparation_id` (or `acquisition_job_id`) to bind it to an article in progress. Under SFFWiki's personal/community wiki policy, product photos from official pages, press kits, retailers, or reviews (`product_source`) and URLs supplied or approved by the user in chat (`user_approved` / `user_owned`) can be uploaded through `upload_image_candidate` once image bytes are verified, recording their source URL and SHA-256 on `File:<filename>`. Direct user-attached photos from ChatGPT upload through `upload_user_image`. Formal CC/public-domain/written-permission checks remain available when specified, and explicitly rejected rights, explicit wrong-product mismatches (`model_mismatch`), corrupt/SSRF files, and administrator revocations remain blocked.

| Basis | Behavior |
|---|---|
| `product_source` | Default for official product pages, press kits, retailers, and reviews; uploads with source attribution recorded on `File:` |
| `user_approved` | User-supplied or user-approved public URL in chat; uploads with source attribution recorded on `File:` |
| `user_owned` | User-owned image (URL or ChatGPT attachment via `upload_user_image`); uploads with uploader attribution recorded on `File:` |
| `creative_commons` | Image-specific source block, rights holder, supported license name/link and attribution checked automatically |
| `public_domain` | Image-specific provider, public-domain/CC0 statement and corresponding link checked automatically |
| `manufacturer_media_kit` | Explicit terms permitting that image's Wiki reuse/redistribution |
| `explicit_permission` | Applicable permission evidence and redistribution scope for that image |
| `unknown` | No formal license asserted; falls back to `product_source` attribution on upload unless explicitly rejected |

The existing HTML verifier supports its explicit Creative Commons patterns, including unchanged BY-ND originals; Commons API handling applies separate source/review restrictions. Never infer that every license accepted by one path is accepted by another. NC restrictions, ambiguous footer licenses, unavailable sources and unsupported terms remain review cases. This is a lack of automated evidence, not a legal determination that reuse is forbidden.

Authority events and rights-document records are append-only. Grants bind account, Wiki, candidate/product, source URLs and SHA-256. Written permission references an access-controlled document ID with structured holder, grantor, scope, attribution, date and expiry/revocation conditions; do not submit private email bodies through MCP. Operator-controlled source-document access is a separate requirement. Public result views do not expose private permission documents.

## Upload and provenance

Host confirmation protects execution intent. The server independently checks OAuth write scope, live account/groups, Wiki upload/edit rights, rate limits, candidate ownership and image evidence. It cannot attest that the host displayed a confirmation dialog.

Filenames include content hashes. Do not overwrite existing files or ignore upload warnings. Reuse identical files where evidence permits; retry an invalid/colliding name without changing existing bytes. Preserve deleted-file warnings as failures rather than bypassing them.

Canonical `File:` descriptions include product/image identity, original page/file URLs, rights holder, license name/link, reuse basis, attribution, changes, check date and SHA-256. Preserve required credits and prior changes. A document source link alone does not establish reuse rights. Upload status and provenance-write status remain separate; a failed description write retains the filename and reports failure. A duplicate file's description is preserved and supplemented only with revision protection.

Source 403/468, CAPTCHA, private addresses and private redirects are blocking evidence; do not bypass them. Missing or unverified rights prevent uploading. A valid article without a usable photo can still publish and retain a photo-backfill task.

## Jobs, leases and recovery

`list_image_jobs` exposes scoped filters and aggregate metrics; `get_image_job` gives current job evidence. Search progress and processing status are separate. Missing historical runtime measurements remain null instead of estimates. Private document IDs and unrelated account/Wiki candidates are excluded from result views.

Acquisition and backfill leases are durable, bounded and token-fenced. Resume never bypasses an active lease. After expiry, the old token cannot write or checkpoint. Transient failures back off; permanent file failures need alternatives, model conflicts need exact research and rights holds need new evidence.

Persist upload intent and the candidate hash before sending bytes. Store the actual filename immediately after a response. If a response is lost, recover the same attempt through file/hash lookup and provenance checks before uploading again. An unresolved outcome remains `upload_outcome_unknown`; a changed source remains held. Recheck Wiki file hashes before article reflection and after its completion.

`set_representative_image(page_title, base_revision_id, filename, template_name)` reads the current article on the server and fills its empty photo field; callers do not send replacement text. Automatic backfill fills empty photo parameters only. On revision conflict, reread the latest page and preserve another editor's valid or unverified photo. It does not replace a broken nonempty filename without review. Check that non-photo content, title, identity and target revision remain correct.

## Read-only planning and retained legacy records

`list_image_jobs(view="backfill")` combines current scoped jobs with retained legacy tasks before pagination. Candidate snapshots are rechecked against owner/account/Wiki/product at read time. Read paths do not initialize or migrate databases.

The legacy image deletion stage is deferred by user decision. Candidates without account/Wiki identity, legacy backfill rows, `photo_identity_review`, the migration CLI and repair CLI remain. An uploader name, existing file or same-byte reference is evidence to review, not automatic permission to assign a missing scope or approve reuse. See [refactor status](refactor-status.md).

Use dry-run first:

```sh
cd backend
.venv/bin/python -m app.cli.photo_backfill --help
.venv/bin/python -m app.cli.image_candidates_migrate \
  --owner ACCOUNT --account-id ACCOUNT_ID --wiki-id WIKI_ID
.venv/bin/python -m app.cli.image_job_repair --help
```

A saved manifest does not authorize applying it. Apply requires explicit operational approval, a backup, correct account/Wiki connection, current revisions and rechecked file/model/rights evidence. Resume the same manifest for uncertain uploads. Do not put credentials in arguments or output. This refactor does not authorize public Wiki edits.

## Evidence limits

Offline synthetic HTML/image fixtures verify algorithms, not current remote URLs or licenses. An isolated real Wiki verifies API behavior, not client tool selection. Real client tests must be identified in request logs and include the full requested document path. Existing licensed third-party fixtures retain their own attribution in `backend/tests/fixtures/image_rights/README.md`.
