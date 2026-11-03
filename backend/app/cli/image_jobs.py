"""Local read-only image operations. Scope must be supplied explicitly."""

import argparse
import json

from app.plugin.image_management import job_detail, list_jobs, pipeline_metrics
from app.plugin.principal import DraftPrincipal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["list", "detail", "metrics"])
    parser.add_argument("--owner", required=True)
    parser.add_argument("--account-id", required=True)
    parser.add_argument("--wiki-id", required=True)
    parser.add_argument("--job-id")
    parser.add_argument("--filters", default="{}", help="JSON object")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args()
    principal = DraftPrincipal(args.owner, args.wiki_id, 0, args.account_id)
    if args.operation == "metrics":
        result = pipeline_metrics(principal)
    elif args.operation == "detail":
        if not args.job_id:
            parser.error("detail requires --job-id")
        result = job_detail(principal, args.job_id)
    else:
        result = list_jobs(
            principal, filters=json.loads(args.filters), limit=args.limit, offset=args.offset
        )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
