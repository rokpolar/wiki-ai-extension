# Changelog

Runtime and contract versions are defined in [versions.py](backend/app/core/versions.py). This file records user-visible changes without maintaining a second version registry.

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
