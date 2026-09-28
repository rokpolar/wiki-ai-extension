"""Redis 저장소 테스트 — 작업 기록, 운영자 로그, 작업 로그."""

from app.core import keys
from app.storage.admin_logs import append_admin_log, list_admin_logs
from app.storage.jobs import (
    admin_job_view,
    create_job,
    delete_job,
    get_job,
    get_queue_id_for_task,
    link_task,
    list_jobs_for_admin,
    mark_completed,
    mark_failed,
)
from app.storage.task_logs import append_task_log, get_task_logs


def test_job_lifecycle(fake_redis):
    queue_id = create_job(username="User", job_type="generate", payload={"text": "hello"})
    assert get_job(queue_id)["status"] == "queued"

    link_task(queue_id, "task-1")
    assert get_queue_id_for_task("task-1") == queue_id
    assert get_job(queue_id)["status"] == "processing"

    mark_failed(queue_id, "HTTPError: 429")
    assert fake_redis.zscore(keys.JOBS_FAILED, queue_id) is not None

    mark_completed(
        queue_id, {"page_title": "문서", "url": "https://wiki.test/문서"}, models_used=["m"]
    )
    job = get_job(queue_id)
    assert job["status"] == "completed"
    assert job["result_url"] == "https://wiki.test/문서"
    assert job["models_used"] == ["m"]
    assert fake_redis.zscore(keys.JOBS_FAILED, queue_id) is None


def test_delete_job_removes_record_and_indexes(fake_redis):
    queue_id = create_job(username="User", job_type="generate", payload={})
    link_task(queue_id, "task-1")
    mark_failed(queue_id, "boom")

    assert delete_job(queue_id) is True
    assert fake_redis.exists(keys.job(queue_id), keys.job_by_task("task-1")) == 0
    for index in (keys.JOBS_ALL, keys.JOBS_FAILED, keys.jobs_by_user("User")):
        assert fake_redis.zscore(index, queue_id) is None
    assert delete_job(queue_id) is False


def test_admin_job_view_hides_cookie_values():
    view = admin_job_view(
        {
            "queue_id": "q1",
            "job_type": "append",
            "payload": {"text": "body", "images": [{}], "wiki_cookies": {"session": "secret"}},
        }
    )
    assert view["payload"]["wiki_cookies"] == {"_keys": ["session"]}
    assert view["image_count"] == 1
    assert view["text_length"] == 4


def test_list_jobs_for_admin_filters_and_paginates():
    for i in range(5):
        create_job(username="A" if i % 2 else "B", job_type="generate", payload={})
    items, total = list_jobs_for_admin(username="B", limit=2, offset=0)
    assert total == 3
    assert len(items) == 2
    assert {item["username"] for item in items} == {"B"}


def test_admin_logs_filter():
    append_admin_log("a", level="info", source="task", username="u1")
    append_admin_log("b", level="error", source="openrouter", username="u2")
    items, total = list_admin_logs(level="error")
    assert total == 1
    assert items[0]["message"] == "b"


def test_task_logs_are_chronological():
    append_task_log("t", "첫 로그", level="info", step="start")
    append_task_log("t", "에러", level="error", step="ai")
    logs = get_task_logs("t")
    assert [entry["message"] for entry in logs] == ["첫 로그", "에러"]
