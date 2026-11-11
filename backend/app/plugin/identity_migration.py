"""Keep the B001 runbook entrypoint until the ongoing audit is complete."""

import sys

from app.products import identity_migration

if __name__ == "__main__":
    identity_migration.main()
else:
    sys.modules[__name__] = identity_migration
