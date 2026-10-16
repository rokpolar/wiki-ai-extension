"""Redis 키 이름 이전 테스트 — 옛 작업 기록·운영자 로그가 새 코드에서 보이는지 확인한다."""

import json

from app.cli.migrate_redis_keys import migrate
from app.storage.admin_logs import list_admin_logs
from app.storage.jobs import get_job, get_queue_id_for_task, list_failed_jobs, list_jobs_for_admin
from app.storage.task_logs import get_task_logs


def _seed_old_layout(r):
    job = {
        "queue_id": "q1",
        "job_type": "generate",
        "username": "Kim",
        "status": "failed",
        "task_id": "t1",
        "payload": {"page_title": "문서"},
        "error": "boom",
        "created_at": 100.0,
        "updated_at": 100.0,
    }
    r.setex("ai_extension:queue:q1", 3600, json.dumps(job))
    r.set("ai_extension:queue:task:t1", "q1")
    r.zadd("ai_extension:queue:user:Kim", {"q1": 100})
    r.zadd("ai_extension:queue:all", {"q1": 100})
    r.zadd("ai_extension:queue:failed", {"q1": 100})
    r.set(
        "ai_extension:admin:log:l1",
        json.dumps({"id": "l1", "ts_unix": 5, "message": "옛 로그", "level": "info"}),
    )
    r.zadd("ai_extension:admin:logs:index", {"l1": 5})
    r.rpush("ai_extension:logs:t1", json.dumps({"message": "작업 로그"}))
    r.set("ai_extension:session:abc", "{}")
    r.hset("ai_extension:bot_product:x", "a", "1")
    r.set("ai_extension:bot:bulk_mode", "1")


def test_old_records_are_visible_after_migration(fake_redis):
    _seed_old_layout(fake_redis)

    stats = migrate(fake_redis)

    assert stats == {"renamed": 8, "skipped": 0, "deleted": 2}
    assert get_job("q1")["error"] == "boom"
    assert get_queue_id_for_task("t1") == "q1"
    assert [job["queue_id"] for job in list_failed_jobs()] == ["q1"]
    assert list_jobs_for_admin(username="Kim")[1] == 1
    assert list_admin_logs()[0][0]["message"] == "옛 로그"
    assert get_task_logs("t1")[0]["message"] == "작업 로그"
    assert 0 < fake_redis.ttl("ai_extension:job:q1") <= 3600
    assert fake_redis.get("ai_extension:session:abc") == "{}"
    assert not fake_redis.keys("ai_extension:bot*")


def test_migration_is_idempotent_and_dry_run_changes_nothing(fake_redis):
    _seed_old_layout(fake_redis)
    before = sorted(fake_redis.keys("*"))
    assert migrate(fake_redis, dry_run=True)["renamed"] == 8
    assert sorted(fake_redis.keys("*")) == before

    migrate(fake_redis)
    assert migrate(fake_redis) == {"renamed": 0, "skipped": 0, "deleted": 0}
