# Operations

This repository holds the document service only: the MCP server, the workspace API and the workspace SPA. Host operations live in the private sffwiki repository: cron and systemd units, backups, health checks, server tuning, nginx examples, MediaWiki page sources (`infra/`) and the registration service (`registration/`). Production runs them from `/opt/sffwiki/site`. Change them there, not here.

## Deploying the document service

1. Build the new images, or reuse the images already built for this commit. Set `PLUGIN_BUILD_COMMIT` to the exact release commit.
2. From the new release directory, switch the stable link:

   ```bash
   sudo bash scripts/install-release-path.sh
   ```

   The script repoints `/opt/sffwiki/current` (override with `SFFWIKI_CURRENT_RELEASE`) to the release directory that holds it. It replaces the link atomically, refuses a target that exists and is not a symlink, and changes nothing else. `SFFWIKI_DRY_RUN=1` prints the plan. `SFFWIKI_RELEASE_SOURCE=/path` selects another release directory. If the directory does not exist, the current link stays in place and the script fails.
3. Start only the document service:

   ```bash
   docker compose -p wiki_ai_extension up -d --no-deps [--no-build] api plugin
   ```

4. Check `/readyz` on both services, the logs and a connected `get_profile`.

Never add `--profile registration`, and never use `down -v`, queue purges or volume pruning as a deployment step. Keep the existing Compose project name, volumes and environment files, and keep rollback images.

`/livez` only proves the process answers. `/readyz` checks the Redis ping, the required SQLite tables and migrations (read-only) and the URL settings, and returns HTTP 503 when the service is not ready. It never calls the wiki or a model and never creates or migrates the database. A new volume needs the approved schema initialization and migration first.

## MCP request report

Aggregates the MCP tool-call flow from request records, read-only. Run it in the `plugin` container.

```bash
python -m app.cli.request_report --run-key RUN_KEY
python -m app.cli.request_report --since 2026-11-05T00:47 --until 2026-11-05T00:59
```

The output is JSON: tool order, duration, retries (`retries`), failure codes (`failure_codes`), published revisions (`revisions`) and follow-up (`follow_up`). The actor is the log's `client_id`, or `unknown`. Read the actual change from the wiki diff of the revision.

## Document quality audit

The audit is read-only. It writes to neither the wiki nor the database. Follow [the audit procedure](wiki-audit.md).

```bash
python -m app.cli.audit_wiki_pages --output /tmp/audit.json --markdown /tmp/audit.md
```
