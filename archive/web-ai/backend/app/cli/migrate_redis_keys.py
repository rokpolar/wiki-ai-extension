"""Redis 키 이름 이전 — 리팩토링 전 이름(ai_extension:queue:*, admin:log:* 등)을 새 이름으로 바꾼다.

작업 기록·운영자 로그·작업 로그를 보존하기 위한 일회성 명령이다. 여러 번 실행해도 안전하다
(RENAMENX라 이미 새 이름이 있으면 건너뛴다). TTL은 RENAME이 그대로 유지한다.

    python -m app.cli.migrate_redis_keys          # 실제 이전
    python -m app.cli.migrate_redis_keys --dry-run
"""

from __future__ import annotations

import argparse
import sys

import redis

from app.core import keys
from app.core.redis import get_redis

NS = keys.NAMESPACE

# (옛 접두사, 새 접두사) — 구체적인 것을 먼저 둔다 (queue:task: 가 queue: 보다 앞)
PREFIX_RENAMES = (
    (f"{NS}:queue:task:", f"{NS}:job_by_task:"),
    (f"{NS}:queue:user:", f"{NS}:jobs:user:"),
    (f"{NS}:admin:log:", f"{NS}:admin_log:"),
    (f"{NS}:logs:", f"{NS}:task_logs:"),
    (f"{NS}:queue:", f"{NS}:job:"),
)
EXACT_RENAMES = {
    f"{NS}:queue:failed": keys.JOBS_FAILED,
    f"{NS}:queue:all": keys.JOBS_ALL,
    f"{NS}:admin:logs:index": keys.ADMIN_LOGS_INDEX,
}
# 삭제된 기능(부품 수집 봇)이 남긴 키
OBSOLETE_PATTERNS = (f"{NS}:bot_*", f"{NS}:bot:*", f"{NS}:stats:bot_*")


def new_name(key: str) -> str | None:
    if key in EXACT_RENAMES:
        return EXACT_RENAMES[key]
    for old, new in PREFIX_RENAMES:
        if key.startswith(old):
            return new + key[len(old) :]
    return None


def migrate(client: redis.Redis, *, dry_run: bool = False) -> dict[str, int]:
    stats = {"renamed": 0, "skipped": 0, "deleted": 0}
    candidates = set(client.scan_iter(f"{NS}:queue*", count=1000))
    candidates |= set(client.scan_iter(f"{NS}:admin:*", count=1000))
    candidates |= set(client.scan_iter(f"{NS}:logs:*", count=1000))
    for key in sorted(candidates):
        target = new_name(key)
        if target is None:
            continue
        if dry_run or client.renamenx(key, target):
            stats["renamed"] += 1
        else:
            stats["skipped"] += 1

    for pattern in OBSOLETE_PATTERNS:
        for key in client.scan_iter(pattern, count=1000):
            if not dry_run:
                client.delete(key)
            stats["deleted"] += 1
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    print(migrate(get_redis(), dry_run=args.dry_run))
    return 0


if __name__ == "__main__":
    sys.exit(main())
