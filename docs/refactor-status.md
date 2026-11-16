# Refactor retention and release gates

The ordinary code refactor has completed stages 1–10, 12 and 13. Stage 11's legacy image deletion is deferred by explicit user decision. Public repository preparation is separate from a public visibility change.

## Retained work

- Legacy image candidates and visible backfill tasks remain accessible. Missing identity, model or rights evidence is not filled by guesswork. Keep the legacy reader, migration/repair CLIs and `photo_identity_review` until an approved migration proves data and list preservation.
- The user-approved Be Quiet orphan job was linked after backup. Only its merge link and one history event changed; both jobs were retained. A subsequent user ChatGPT Web run completed private prepare/validate/submit/read successfully and was confirmed from logs and DB.
- Historical database rows in `product_preparations`, `product_submissions`, `product_write_locks` and `product_identity_migrations` remain. The one-off canonical Product ID migrator was removed after the 312-product review. `orphan_uploads` keeps its historical rows; direct creation that wrote it is retired in 0.22.0.
- The snapshot-based structure and product-name review of all 312 products is complete. Issue #66 edit/validator preservation checks and deployment are complete in PR #85 (`17356bc`); see the [remaining-work plan](sffwiki-week-plan-2026-11-13.md). The owner requested removal of the obsolete offline quality-audit code, CLI, tests and repository reports on November 16, 2026. These were removed from the working tree; earlier versions remain in Git history. Current read-only Wiki checks remain in `app.audit`.
- The product filter has moved, with 74 historical commits, to the separate private site repository `sffwiki` (formerly `wiki-filter-extension`), now under its `filter/` folder. Its approved deployment transition preserved the Redis instance, settings and schedules. This repository retains the neutral contract and synthetic producer examples; the separate consumer checks its pinned examples independently.

## Optional public-release procedure (outside the active backlog)

The repository is currently PRIVATE. Public visibility and history rewriting are not requested current work or product-release blockers. The owner may request this separately. If requested, follow the procedure below.

Before history changes, prepare a complete private mirror/rollback, an isolated extraction/rewrite result and exact affected refs/path/author counts. Verify retained data and paths in the candidate. The user must approve the irreversible repository steps immediately before execution. No ordinary PR approval authorizes force-pushing rewritten history.

After an approved rewrite, scan the rewritten history for credentials, private identifiers and server paths; verify CI and deployment references and ensure no open PR is lost. The repository owner performs the public visibility change directly in GitHub. Do not label the repository ready for public release while these gates or retained-data review remain unresolved.

## Verification rules

Each stage is merged and deployed separately. Deployment requires green CI on the exact merged main commit, not only the PR HEAD. Use backup copies and the isolated native Wiki, then verify operating services, logs, database rows/schema and connected contract diagnostics. Preserve fixed hash tests and report any unverified behavior explicitly.

DB changes and contract changes additionally require actual connected ChatGPT document traffic before the next stage. Agent profile/draft reads do not satisfy that requirement. Public Wiki edits, DNS/nginx/account/permission changes and frontend changes need their own authorization when outside the approved plan.
