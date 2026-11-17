# Check connected tool metadata

Repository code, the running server and an existing client conversation can expose different tool definitions. A commit in Git is not proof of deployment. Read `get_profile.build_commit` and compare the exact intended release.

Supply the actual host inventory to `get_profile(client_tools=..., execution_path="web", mode="draft")`. Do not copy the server's `tools` list as evidence of the host inventory. Compare `tool_contract_hash`, which includes descriptions, parameters and annotations. Version constants live in [versions.py](../backend/app/core/versions.py).

Inventory equality is reported evidence, not a successful tool invocation. Capability probes for `prepare_document`, `validate_document`, `submit_document` and `get_document_submission` check callability without saving. They must agree on account, Wiki, mode and contract hash.

After an intentional contract change, the user refreshes the connection's metadata and opens a new conversation. If that does not update the definitions, inspect connection configuration before reconnecting. A model cannot claim to have clicked Refresh or created a new conversation without observing those UI actions.

Verify a real document through prepare → validate → submit(mode="draft") → get_wiki_draft when public publication is not authorized. Record a new run_key/draft_id and confirm the calls, results, error codes and retired-tool attempts in request logs. Agent diagnostic reads and probes do not count as actual document writing. See [publication](publication.md).

Image uploads are write actions. Host confirmation does not replace server permissions or image-specific reuse evidence. Additional rights-information elicitation is separate from write confirmation; unsupported elicitation is not consent. See [images](images.md).

0.24.0 adds `submit_review`, so the inventory is 30 tools; refresh metadata after deployment.

The 0.23.0 tool consolidation changes the public inventory from 37 to 29 tools. Refresh metadata after deployment; old names are not registered as aliases. See [tool migration](mcp-tools.md) for replacements and local operator commands.
