## Summary

<!-- Explain the concrete trigger and resulting behavior. -->

## Scope

- [ ] Wiki MCP / Backend (`backend/`)
- [ ] Draft Workspace UI (`frontend/` + `backend/static/ui`)
- [ ] Build Studio (`prototypes/build-studio/`)
- [ ] Shared contracts / Docs / CI (`shared/`, `docs/`, `.github/`)

## Validation

- [ ] Backend: `make lint contracts typecheck test`
- [ ] Frontend: `cd frontend && npm run check && npm test && npm run build`
- [ ] Build Studio: `make studio-check`
- [ ] Isolated real-Wiki / live E2E check (if applicable)

## Deployment & Contract Notes

- Contract / MCP tool metadata change: Yes / No
- Deployment / migration needed: Yes / No
- Remaining uncertainty: None / ...
