# Wiki AI Extension

An MCP server, private draft workspace, and 3D PC Build Studio for MediaWiki ([SFFWiki](https://sffwiki.org)). The model runs in the connected client; this server does not call an LLM directly for wiki writes. It validates document inputs, source applicability, image evidence, account permissions, and revision conflicts before publishing to the Wiki.

## Current status

Active planning and release baselines live in [docs/plans/README.md](docs/plans/README.md):

- **Completed baseline**: [docs/plans/01-done.md](docs/plans/01-done.md)
- **Next up**: [docs/plans/02-next.md](docs/plans/02-next.md)
- **Roadmap & ideas**: [docs/plans/03-ideas.md](docs/plans/03-ideas.md)
- **Full documentation index**: [docs/README.md](docs/README.md)

## Repository layout

| Path | Purpose |
|---|---|
| `backend/` | FastAPI workspace API + MediaWiki MCP server (`app.main`, `app.mcp_server.main`), product projection & image checks |
| `frontend/` | Private draft workspace UI (builds into `backend/static/ui`) |
| `prototypes/build-studio/` | SFFWiki 3D Build Studio (React 19 + Three.js PBR engine, FastAPI backend, Blender/R2 asset pipeline) — see [Build Studio README](prototypes/build-studio/README.md) |
| `shared/` | Shared schemas and cross-package contracts |
| `docs/` | Architecture, MCP tool contracts, 3D asset specs, operations, and planning ([index](docs/README.md)) |
| `scripts/` | Contract regeneration, product projection checks, and launch inventory audits |
| `tests/` | Cross-cutting and isolated native MediaWiki integration checks |

## Document workflow (V2)

1. `search_wiki(query)` finds an existing page for the product; an existing page is edited, never duplicated.
2. Research with `fetch_source_url`; `get_wiki_template` gives the infobox parameters.
3. A representative photo: `find_page_images` → `upload_wiki_image` (or `upload_wiki_image(photo=...)` for a user's attachment) returns a filename.
4. `save_wiki_page` publishes: the whole page, one section (`section_title`), a new section (`append_section`) or only a photo (`photo_filename`). Edits pass `base_revision_id` from `get_wiki_page`.

`save_wiki_page` is the only article write path. Before saving, the server refuses duplicate product pages, unreadable revisions, stale revisions (including the same account's own newer edit) and removed sections, references, categories or files unless the user asked for it (`allow_section_delete=true`). It restores the generated hidden infobox fields (`정규화 사양`, `SKU 사양`) from the latest revision, and recovers a save whose response was lost as `already_applied`. See [tool inventory](docs/mcp-tools.md).

Ordinary requests to create or edit an article publish directly. Review and summary requests do not authorize writes. The client host's write confirmation does not replace Wiki permissions. `get_profile` reports the connected account and the server's tool contract; it is not required before writing.

## Components

| Component | Responsibility |
|---|---|
| MCP server | OAuth, Wiki/source reads, document tools, private draft reads, image tools, and 3D model intake |
| FastAPI workspace | Login, private draft editing, preview, approval, and publication |
| Build Studio | Interactive 3D SFF PC assembly, compatibility checks, multi-case compare, custom paint, and community GLB intake |
| SQLite | Document attempts, private drafts, image evidence, recovery records, and Build Studio builds/submissions |
| Redis | Sessions, OAuth state, caches, and rate limits |
| MediaWiki | Published wikitext and revisions; the authoritative public document |

Product facts use a shared schema and a typed infobox projection. Image checks keep file validity, product identity and reuse rights separate. The application does not treat an official product page or a caller's verdict as image permission. See [architecture](docs/architecture.md), [infoboxes](docs/infoboxes.md), and [images](docs/images.md).

The independently deployed product filter and account-registration approval live in the separate private [site repository](https://github.com/rokpolar/sffwiki). Existing legacy image records are retained; see [refactor status](docs/refactor-status.md).

## Local development

Use Python 3.11, Node 22, and Redis. All backend settings are defined in [config.py](backend/app/core/config.py); use [.env.example](.env.example) as a starting point. Do not overwrite an existing deployment's environment file.

### Wiki MCP & workspace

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

### Build Studio

See [prototypes/build-studio/README.md](prototypes/build-studio/README.md) for architecture details and asset pipeline scripts.

```sh
# Frontend (Vite + React 19 + Three.js)
cd prototypes/build-studio
npm ci
npm run dev

# Backend (FastAPI)
cd prototypes/build-studio/backend
uvicorn app.main:app --reload --port 8008
```

### Verification commands

```sh
# Wiki backend + contracts
make lint contracts typecheck test coverage

# Workspace frontend (tracked backend/static/ui must match frontend source)
cd frontend && npm ci && npm run check && npm test && npm run build

# Build Studio (lint, import-linter, typecheck, build, frontend & backend tests)
make studio-check
```

Tests isolate external HTTP, Redis, and Wiki transports; passing offline tests does not establish real client tool selection or production write success.

## Deployment

Preserve existing Compose project names, volumes, and environment files. Back up first, test the new image against a backup copy and an isolated Wiki, retain rollback images, then replace the intended services. Set `PLUGIN_BUILD_COMMIT` to the exact release commit and inspect both `/readyz` responses, logs, and connected `get_profile`.

Refresh client metadata after a tool contract change and verify a real client run. Use private draft mode when publication is not authorized. Never use `down -v`, queue purges, or volume pruning as a deployment step. See [operations](docs/operations.md) and [contributing](CONTRIBUTING.md). Host jobs and backups live in the private sffwiki repository.

Runtime and contract versions come from [versions.py](backend/app/core/versions.py). The code is licensed under [AGPL-3.0](LICENSE). Third-party media and fixtures retain their own licenses; the software license does not grant image reuse rights.
