from unittest.mock import patch

from app.storage.job_queue import (
    create_job,
    delete_job,
    link_task,
    mark_failed,
    public_job_view,
)


@patch("app.storage.job_queue._redis")
def test_create_and_link_task(mock_redis_fn):
    """작업 생성 후 Celery task_id를 Redis 작업에 연결하는지 검증한다."""
    client = mock_redis_fn.return_value
    client.setex.return_value = True
    client.zadd.return_value = True
    client.expire.return_value = True
    client.get.return_value = None
    client.ttl.return_value = 3600

    queue_id = create_job(username="User", job_type="generate", payload={"text": "hello"})
    link_task(queue_id, "task-123")
    assert client.setex.called


@patch("app.storage.job_queue._redis")
def test_mark_failed_and_public_view(mock_redis_fn):
    """실패 표시와 공개용 작업 뷰의 이미지·텍스트 요약을 검증한다."""
    client = mock_redis_fn.return_value
    job = {
        "queue_id": "q1",
        "job_type": "append",
        "username": "User",
        "status": "processing",
        "task_id": "task-1",
        "payload": {"text": "body", "images": [{"mime": "image/png", "base64": "abc"}]},
        "error": None,
        "created_at": 1.0,
        "updated_at": 1.0,
        "user_retry_count": 0,
    }
    client.get.return_value = __import__("json").dumps(job)
    client.ttl.return_value = 3600

    mark_failed("q1", "HTTPError: 429")
    view = public_job_view(job)
    assert view["image_count"] == 1
    assert view["text_length"] == 4


@patch("app.storage.job_queue._redis")
def test_delete_job_removes_record(mock_redis_fn):
    """대기열 작업 삭제 시 Redis 레코드와 인덱스가 정리되는지 검증한다."""
    client = mock_redis_fn.return_value
    job = {
        "queue_id": "q1",
        "job_type": "generate",
        "username": "User",
        "status": "failed",
        "task_id": "task-1",
        "payload": {},
        "error": "boom",
        "created_at": 1.0,
        "updated_at": 1.0,
        "user_retry_count": 0,
    }
    client.get.return_value = __import__("json").dumps(job)

    assert delete_job("q1") is True
    client.delete.assert_any_call("ai_extension:queue:task:task-1")
    client.zrem.assert_any_call("ai_extension:queue:user:User", "q1")
    client.zrem.assert_any_call("ai_extension:queue:failed", "q1")
    client.delete.assert_any_call("ai_extension:queue:q1")
