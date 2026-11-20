# Wiki AI Extension

An MCP server and private draft workspace for MediaWiki. The model runs in the connected client; this server does not call an LLM. It checks document inputs, source applicability, image evidence, account permissions and revision conflicts before writing to the Wiki.

## Current work

The 312-product structure/name review and document-data preservation fix are complete and deployed in PR #85 (`17356bc`). PR #87 implements blocking embedded article instructions and omitting six style-only warnings. The separate filter/comparison UI was checked against current Wiki data without finding a defect. Deployment evidence is recorded in Issue #23. See the [remaining-work plan](docs/sffwiki-week-plan-2026-11-13.md) and [Issue #23](https://github.com/rokpolar/wiki-ai-extension/issues/23). Specification, source and image audits are excluded.

## Document workflow

1. Read the current Wiki page and source material. Resolve an unclear model, revision or document scope in the conversation.
2. Call `prepare_document` with a unique `run_key` and an explicit `publication_intent`.
3. Write the article and call `validate_document`. Use the returned final wikitext and candidate hash.
4. Call `submit_document` with the same intent. `mode="draft"` stores a private SQLite draft; `mode="publish"` attempts a main-namespace Wiki write.
5. Read `get_document_submission` to confirm the result. A publication requires the actual title, URL and positive revision. For a private draft, call `get_wiki_draft` and open its `management_url` to review or edit it.

All article text goes through these steps. `set_representative_image` only fills an empty infobox photo field. The public MCP exposes 30 tools; see [tool inventory and migration](docs/mcp-tools.md). Under the default `edit_policy="preserve"`, validation refuses an edit that removes a section heading, reference, category or file. Pass `edit_policy="replace"` to `prepare_document` only when the user asked to delete parts of an article or rewrite it; validation lists the removed sections.

Ordinary requests to create or edit an article use publication intent; an explicit request to save only a draft uses draft intent. Review and summary requests do not authorize storage. A failed publication must not silently become a draft. The client host's write confirmation does not replace Wiki permissions, source checks or image reuse evidence.

Use `get_profile` with the client's actual tool inventory to compare contracts. Inventory comparison is reported evidence; capability probes check callability without writing. See [document and draft publication](docs/publication.md).

## Components

| Component | Responsibility |
|---|---|
| MCP server | OAuth, Wiki/source reads, document tools, private draft reads and image tools |
| FastAPI workspace | Login, private draft editing, preview, approval and publication |
| SQLite | Document attempts, private drafts, image evidence and recovery records |
| Redis | Sessions, OAuth state, caches and limits |
| MediaWiki | Published wikitext and revisions; the authoritative public document |

Product facts use a shared schema and a typed infobox projection. Image checks keep file validity, product identity and reuse rights separate. The application does not treat an official product page or a caller's verdict as image permission. See [architecture](docs/architecture.md), [infoboxes](docs/infoboxes.md) and [images](docs/images.md).

The independently deployed product filter lives in the `filter/` folder of the separate private [site repository](https://github.com/rokpolar/sffwiki). It is not required for MCP document writing. Existing legacy image records are retained; see [refactor status](docs/refactor-status.md).

## Local development

Use Python 3.11, Node 22 and Redis. All settings are defined in [config.py](backend/app/core/config.py); use [.env.example](.env.example) as a starting point. Do not overwrite an existing deployment's environment file.

```sh
cd backend
python3.11 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
# Set MW_SITE_URL, MW_PUBLIC_URL, PLUGIN_PUBLIC_URL and WEB_PUBLIC_URL first.
.venv/bin/uvicorn app.main:app --reload --port 8000
```

Run MCP in a separate process with one worker:

```sh
cd backend
.venv/bin/uvicorn app.mcp_server.main:app --port 8001 --workers 1
```

Compose supplies the same backend environment to `api` and `plugin`, with a shared `plugin_data` volume. New-account registration approval is not part of this repository; it lives in the `registration/` folder of the [sffwiki](https://github.com/rokpolar/sffwiki) repository. New database volumes must be initialized in the deployment procedure before readiness succeeds.

```sh
make lint contracts typecheck test coverage
cd frontend
npm ci
npm run check
npm test
npm run build
```

The tracked `backend/static/ui` build must match the frontend source. Tests isolate external HTTP, Redis and Wiki transports; passing offline tests does not establish real client tool selection or production write success.

## Deployment

Preserve existing Compose project names, volumes and environment files. Back up first, test the new image against a backup copy and an isolated Wiki, retain rollback images, then replace the intended services. Set `PLUGIN_BUILD_COMMIT` to the exact release commit and inspect both `/readyz` responses, logs and connected `get_profile`.

Refresh client metadata after a tool contract change and verify a real client run. Use private draft mode when publication is not authorized. Never use `down -v`, queue purges or volume pruning as a deployment step. See [operations](docs/operations.md) and [contributing](CONTRIBUTING.md). Host jobs and backups live in the private sffwiki repository.

Runtime and contract versions come from [versions.py](backend/app/core/versions.py). The code is licensed under [AGPL-3.0](LICENSE). Third-party media and fixtures retain their own licenses; the software license does not grant image reuse rights.
