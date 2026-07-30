from types import SimpleNamespace

import requests

from worker import _compute_retry_countdown, generate_wiki_doc_task, import_dcinside_task


def test_compute_retry_countdown_defaults_to_openrouter_delay():
    """Retry-After 없을 때 OpenRouter 기본 재시도 대기 시간을 쓰는지 검증한다."""
    task = SimpleNamespace(request=SimpleNamespace(retries=0))

    assert _compute_retry_countdown(task, requests.RequestException()) == 30


def test_compute_retry_countdown_respects_longer_retry_after():
    """Retry-After 헤더가 더 길면 그 값을 재시도 대기 시간으로 쓰는지 검증한다."""
    task = SimpleNamespace(request=SimpleNamespace(retries=0))
    response = requests.Response()
    response.headers["Retry-After"] = "30"
    exc = requests.HTTPError("rate limited", response=response)

    assert _compute_retry_countdown(task, exc) == 30


def test_openrouter_tasks_use_fixed_retry_delay():
    """OpenRouter 관련 Celery 작업이 고정 재시도 지연을 사용하는지 검증한다."""
    assert generate_wiki_doc_task.retry_kwargs["countdown"] == 30
    assert import_dcinside_task.retry_kwargs["countdown"] == 30
    assert generate_wiki_doc_task.retry_backoff is False
    assert import_dcinside_task.retry_backoff is False
