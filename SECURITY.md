# Security

Report a vulnerability privately through the repository's GitHub Security Advisory form: **Security → Report a vulnerability**. If private reporting is unavailable, contact a repository maintainer through an existing private channel. Do not open a public issue containing credentials, private drafts, request bodies or exploit details.

Include the affected commit, entry point, expected permissions, reproduction in an isolated environment and a minimal redacted example. Never test an exploit against the public Wiki or another user's account without authorization.

## Security boundaries

- Wiki sessions and OAuth scopes are checked before tool execution. Pending accounts are denied. A host confirmation or model-supplied boolean does not grant permission.
- Private drafts are scoped to the connected account and Wiki. Their management URL is an identifier, not an authorization token.
- Browser writes require a session, same-origin checks and CSRF protection. Preview HTML is isolated and sanitized.
- Untrusted HTTP URLs use the public-address validation and pinned-connection transport. Redirects are checked again; response sizes and timeouts are bounded.
- Image bytes, model identity and reuse rights are separate checks. File existence, a caption and an official source do not establish permission to redistribute.
- Publication uses current revisions, account assertions and durable attempt records. Matching text alone does not prove a previous write belongs to an approved attempt.
- Logs redact secrets, but can contain private article or source text. Protect logs, SQLite volumes, backups and operator configuration with restricted filesystem access and retention policies.

Use HTTPS, keep environment files outside Git, pin the deployed build and install dependency updates through reviewed pull requests. The full stack includes separately operated services; the backend's readiness endpoint does not certify their security or factual content.
