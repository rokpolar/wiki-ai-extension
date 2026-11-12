# Architecture

The connected MCP client supplies the language model. The backend performs deterministic validation, source reads, authorization, persistence and MediaWiki writes; it has no model-provider call path.

```mermaid
flowchart TD
    Client[Connected MCP client] --> MCP[MCP OAuth and tools]
    Browser[Private draft workspace] --> API[FastAPI routes]
    MCP --> Documents[documents: prepare / validate / submit]
    MCP --> Images[images: candidates / authority / acquisition / backfill]
    MCP --> Drafts[drafts: read / review / versions]
    API --> Drafts
    Documents --> Publication[publication: claims / attempts / receipts]
    Drafts --> Publication
    Images --> Wiki[MediaWiki integration]
    Publication --> Wiki
    Documents --> Storage[SQLite storage]
    Drafts --> Storage
    Images --> Storage
    MCP --> Redis[Redis sessions / OAuth / limits]
    API --> Redis
    Beat[Optional registration Beat] --> Worker[Registration worker]
    Worker --> Wiki
```

## Package ownership

| Package | Owns |
|---|---|
| `core` | Settings, principals, errors, stable serialization/hashes, request context and redaction |
| `storage` | SQLite connection/transaction lifecycle, schema groups, raw shared rows and catalog reads |
| `integrations` | MediaWiki and bounded external HTTP/DCInside transports |
| `products`, `wikitext`, `policy` | Typed facts, identities, template rendering and deterministic policy checks |
| `documents` | Immutable preparation contracts, unsaved candidates, questions and submission records |
| `drafts` | Private content versions, readiness, browser review and legacy record reads |
| `publication` | Target claims, approval bindings, revision-safe writes and uncertain-write reconciliation |
| `images` | Candidate bytes, model/rights evidence, scoped authority, upload receipts, jobs and backfill checkpoints |
| `mcp_server`, `api` | Transport/authentication adapters to shared domain services |
| `registration` | Optional account approval jobs and a separate approval database |
| `audit`, `audits` | Read-only page checks and the retained quality-audit ledger; these remain distinct |

Import-linter enforces the dependency contract in `backend/.importlinter`. Tests isolate external boundaries and centralize support in `backend/tests/support`.

## Persistence and identity

MediaWiki wikitext and revisions are the public document source. The embedded product projection records typed facts; Cargo/filter indexes are read models. SQLite stores execution evidence, private drafts, ownership, approval bindings and recovery state. It does not make an unverified source fact authoritative.

API and MCP share the `plugin_data` SQLite volume. Registration uses its own approval database. Redis holds sessions, OAuth state, caches, limits and task transport. Long-running document writes do not hold a SQLite transaction across network calls; durable claims and attempt records protect concurrency and recovery.

A preparation binds account, Wiki, target and publication intent. A changed candidate requires validation and a new submission key. An uncertain write must reconcile the same attempt using marker, author, parent revision and content hash before another write. Existing Product IDs must survive visible-content edits.

Private drafts are account scoped and versioned. Browser edits create a new validated version while preserving the original. Approval does not itself publish. Publication rechecks permissions, content hash, current revision and applicable record evidence.

## Interfaces and operations

`app.main:app` serves the workspace API and tracked SPA build. `app.mcp_server.main:app` serves OAuth and MCP with one worker for session/elicitation continuity. Version constants are in [versions.py](../backend/app/core/versions.py); tool contracts are checked against the committed MCP fixtures.

`/livez` checks process availability. `/readyz` checks Redis, the existing database and configuration without creating a database or editing the Wiki. Deployment initializes a new volume deliberately, validates backup copies, preserves project/volume names and checks both deployed build commits.

Read-only diagnostics, offline tests and isolated Wiki writes are separate evidence from real connected-client traffic. See [publication](publication.md), [images](images.md), [operations](../ops/README.md) and [retained work](refactor-status.md).
