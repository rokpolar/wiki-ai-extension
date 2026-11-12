# Product compatibility evidence

`product_projection.json` and `product_policy.py` define the neutral producer contract. This repository checks them against its bundled application copy with `python scripts/check-product-projection.py`.

The read-only consumer is maintained in the separate private [filter repository](https://github.com/rokpolar/wiki-filter-extension). It bundles the contract for independent deployment. This repository does not require its checkout, dependencies or credentials to run CI.

`filter-contract-examples.json` contains six synthetic records and twelve public-document policy cases observed from the actual producer at the recorded source commit. It is byte-identical to the consumer's pinned `backend/tests/fixtures/producer-examples.json` at filter main `5ffa66ad167e4e3ad34f7c72b91388515f4b9352`. Preserve the record key order: embedded JSON strings are part of the observed output.

Producer CI compares all observations with the current implementation. Consumer CI checks its own behavior against the pinned observations. For a direct cross-repository check, run the consumer's `scripts/check-producer-contract.py --producer-root /path/to/wiki-ai-extension` using the producer Python environment. Independent green jobs alone do not prove that two new contract revisions are synchronized.

When the contract changes, review the input records, rendered fields and policy outputs in both repositories. Regenerate evidence with the actual producer and update both reviewed PRs; do not refresh expected values merely to hide a regression. The original commit history is retained in the private preservation mirror for provenance after any approved history rewrite.
