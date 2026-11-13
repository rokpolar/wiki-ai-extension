# Refactor retention and release gates

The ordinary code refactor has completed stages 1–10, 12 and 13. Stage 11's legacy image deletion is deferred by explicit user decision. Public repository preparation is separate from a public visibility change.

## Retained work

- Legacy image candidates and visible backfill tasks remain accessible. Missing identity, model or rights evidence is not filled by guesswork. Keep the legacy reader, migration/repair CLIs and `photo_identity_review` until an approved migration proves data and list preservation.
- The user-approved Be Quiet orphan job was linked after backup. Only its merge link and one history event changed; both jobs were retained. A subsequent user ChatGPT Web run completed private prepare/validate/submit/read successfully and was confirmed from logs and DB.
- `product_preparations`, `product_submissions` and `product_write_locks` remain for B001 audit reads. The one-off canonical Product ID migrator (`products/identity_migration.py` and its `app.plugin.identity_migration` entry point) was removed after the 312-product review; its `product_identity_migrations` rows stay, and the runbooks under `docs/audits` describe the code as of commit `238248b`. `orphan_uploads` keeps its historical rows; direct creation that wrote it is retired in 0.22.0.
- The [November 13 weekly plan](sffwiki-week-plan-2026-11-13.md) replaces the B001 five-check completion gate. All 312 products have passed the snapshot-based structure and product-name review. Issue #66 edit/validator preservation checks and deployment are complete in PR #85 (`17356bc`); see the [remaining-work plan](sffwiki-week-plan-2026-11-13.md). Specification/source/image audits are excluded. Preserve the legacy audit code, evidence and hash-chain as history; do not use its zero full-five-check count as current progress.
- The product filter has moved, with 74 historical commits, to the separate private `wiki-filter-extension` repository. Its approved deployment transition preserved the Redis instance, settings and schedules. This repository retains the neutral contract and synthetic producer examples; the separate consumer checks its pinned examples independently.

## Optional public-release procedure (outside the active backlog)

The repository is currently PRIVATE. Public visibility and history rewriting are not requested current work or product-release blockers. The owner may request this separately. If requested, follow the procedure below.

Before history changes, prepare a complete private mirror/rollback, an isolated extraction/rewrite result and exact affected refs/path/author counts. Verify preserved audit data and retained paths in the candidate. The user must approve the irreversible repository steps immediately before execution. No ordinary PR approval authorizes force-pushing rewritten history.

After an approved rewrite, scan the rewritten history for credentials, private identifiers and server paths; verify CI and deployment references and ensure no open PR is lost. The repository owner performs the public visibility change directly in GitHub. Do not label the repository ready for public release while these gates or retained audit-data review remain unresolved.

## Verification rules

Each stage is merged and deployed separately. Deployment requires green CI on the exact merged main commit, not only the PR HEAD. Use backup copies and the isolated native Wiki, then verify operating services, logs, database rows/schema and connected contract diagnostics. Preserve fixed hash tests and report any unverified behavior explicitly.

DB changes and contract changes additionally require actual connected ChatGPT document traffic before the next stage. Agent profile/draft reads do not satisfy that requirement. Public Wiki edits, DNS/nginx/account/permission changes and frontend changes need their own authorization when outside the approved plan.
