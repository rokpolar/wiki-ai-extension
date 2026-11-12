# Contributing

Use a branch from `main` with one of `feat/`, `fix/`, `refactor/`, `docs/`, `chore/` or `test/`. Include an issue number when applicable. Commit subjects use `feat.`, `fix.`, `refactor.`, `docs.`, `chore.` or `test.` followed by a specific summary. Open a pull request; do not commit directly to `main`.

Install the development dependencies and run:

```sh
make lint contracts typecheck test coverage
```

Run frontend checks and regenerate the tracked UI build when frontend source changes. Install optional local hooks with `backend/.venv/bin/pre-commit install`. CI also checks dependency advisories, the independent filter and shell syntax.

Keep these boundaries when changing the code:

- Domain code owns validation and persistence. MCP and HTTP adapters share those services.
- Keep stored IDs, hashes, canonical JSON separators, approval bindings and retry keys stable. Hash golden tests are not updated to conceal a changed output.
- Tool descriptions, input schemas and annotations are a public contract. Run `make contracts`. Regenerate fixtures only for an intentional contract change and name the affected tools in the PR. A deployed contract change needs client metadata refresh and a real client call.
- Schema retirement needs a backup, dry-run, copy test, one guarded transaction and an explicit retention decision. Keep startup DDL aligned with any retirement.
- Test doubles belong in `tests/support`; shared database/session fixtures belong in `conftest.py`. Do not import helpers from another `test_*` module. Access MCP registry internals only through `tests/support/mcp_tools.py`.
- Preserve B001 audit code, evidence and hash-chain history until that work is explicitly closed. Retained legacy image paths are not removal candidates merely because their records lack scope.

Explain the concrete trigger and resulting behavior, validation, deployment need and remaining uncertainty in the PR. Separate offline checks, isolated real-Wiki checks, CI and real client traffic. Do not claim a public write from a draft result or readiness response.

Do not use production Wiki pages, credentials, sessions or upload volumes in tests. Use synthetic examples and the isolated native MediaWiki fixture. Routine code changes do not authorize production data repair, account changes or public Wiki edits.

Version constants live in `backend/app/core/versions.py`. Do not bump policy/schema versions as part of a behavior-preserving refactor. Documentation generated from policy must still match `make contracts`.
