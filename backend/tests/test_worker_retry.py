from types import SimpleNamespace

import requests

from worker import _compute_retry_countdown, generate_wiki_doc_task, import_dcinside_task


def test_compute_retry_countdown_defaults_to_openrouter_delay():
    task = SimpleNamespace(request=SimpleNamespace(retries=0))

    assert _compute_retry_countdown(task, requests.RequestException()) == 10


def test_compute_retry_countdown_respects_longer_retry_after():
    task = SimpleNamespace(request=SimpleNamespace(retries=0))
    response = requests.Response()
    response.headers["Retry-After"] = "30"
    exc = requests.HTTPError("rate limited", response=response)

    assert _compute_retry_countdown(task, exc) == 30


def test_openrouter_tasks_use_fixed_retry_delay():
    assert generate_wiki_doc_task.retry_kwargs["countdown"] == 10
    assert import_dcinside_task.retry_kwargs["countdown"] == 10
    assert generate_wiki_doc_task.retry_backoff is False
    assert import_dcinside_task.retry_backoff is False
