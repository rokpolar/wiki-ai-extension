"""문서 작업(Celery) 흐름 테스트 — 외부 호출(AI·위키·디시)은 대역으로 바꾼다."""

from unittest.mock import MagicMock

import pytest
import requests

from app.integrations.dcinside import DcImage, DcPostData
from app.storage.jobs import create_job, get_job, link_task
from app.storage.task_logs import get_task_logs
from app.tasks import documents
from app.tasks.support import compute_retry_countdown


@pytest.fixture
def wiki(monkeypatch):
    """위키 쪽 호출을 기록하는 대역."""
    calls: dict = {"published": [], "edits": [], "uploads": []}

    def publish_new_page(title, wikitext, **kwargs):
        calls["published"].append((title, wikitext, kwargs))
        return {
            "page_title": title,
            "wikitext": wikitext,
            "url": f"https://wiki.test/{title}",
            "saved": True,
            "draft": False,
        }

    def publish_page_edit(title, wikitext, **kwargs):
        calls["edits"].append((title, wikitext))
        return {
            "page_title": title,
            "wikitext": wikitext,
            "url": f"https://wiki.test/{title}",
            "saved": True,
            "draft": False,
        }

    monkeypatch.setattr(documents, "publish_new_page", publish_new_page)
    monkeypatch.setattr(documents, "publish_page_edit", publish_page_edit)
    monkeypatch.setattr(
        documents, "get_template_data", lambda name: {"params": {"이름": {}, "사진": {}}}
    )
    monkeypatch.setattr(
        documents,
        "get_templates_data",
        lambda names: {n: {"params": {"이름": {}, "사진": {}}} for n in names},
    )
    monkeypatch.setattr(
        documents,
        "upload_gallery_images",
        lambda images, **kw: [f"g{i}.png" for i, _ in enumerate(images)],
    )
    monkeypatch.setattr(
        "app.tasks.support.upload_representative_image",
        lambda image, **kw: calls["uploads"].append(kw) or "rep.jpg",
    )
    return calls


def _run(task, task_id="task-1", **kwargs):
    return task.apply(kwargs=kwargs, task_id=task_id).get(propagate=True)


def test_generate_fills_fields_and_publishes(wiki, monkeypatch):
    monkeypatch.setattr(
        documents,
        "extract_template_fields",
        lambda **kw: {
            "title": "AI",
            "fields": {"이름": "홍길동", "환각": "x", "빈값": ""},
            "body_wikitext": "== 개요 ==\n본문",
        },
    )
    queue_id = create_job(username="u", job_type="generate", payload={})
    link_task(queue_id, "task-1")

    result = _run(
        documents.generate_wiki_doc_task,
        text="자료",
        template_name="인물정보",
        page_title="홍길동",
        representative_image={"base64": "", "mime": "image/jpeg"},
        wiki_cookies={"s": "1"},
        wiki_username="u",
    )

    assert result["saved"] is True
    assert result["extracted_fields"] == {"이름": "홍길동", "사진": "rep.jpg"}
    title, wikitext, kwargs = wiki["published"][0]
    assert title == "홍길동"
    assert wikitext.startswith("{{인물정보\n|이름=홍길동\n|사진=rep.jpg\n}}")
    assert kwargs["summary_action"] == "AI 자동 생성"
    assert get_job(queue_id)["status"] == "completed"
    assert any("완료" in entry["message"] for entry in get_task_logs("task-1"))


def test_generate_failure_marks_job_failed(wiki, monkeypatch):
    def boom(**kw):
        raise ValueError("AI 응답이 비어 있습니다.")

    monkeypatch.setattr(documents, "extract_template_fields", boom)
    queue_id = create_job(username="u", job_type="generate", payload={})
    link_task(queue_id, "task-2")

    with pytest.raises(ValueError):
        _run(
            documents.generate_wiki_doc_task,
            task_id="task-2",
            text="x",
            template_name="t",
            page_title="p",
        )
    job = get_job(queue_id)
    assert job["status"] == "failed"
    assert "AI 응답이 비어 있습니다" in job["error"]


def test_append_edits_page_with_infobox_image_and_gallery(wiki, monkeypatch):
    existing = "{{인물정보\n|이름=홍길동\n}}\n== 개요 ==\n기존"
    monkeypatch.setattr(documents, "get_page_wikitext", lambda title: existing)
    monkeypatch.setattr(
        documents,
        "append_to_existing_page",
        lambda **kw: {"wikitext": existing + "\n추가", "summary": "추가함"},
    )

    result = _run(
        documents.append_to_page_task,
        page_title="홍길동",
        text="추가 자료",
        images=[{"base64": "", "mime": "image/png"}],
        representative_image={"base64": "", "mime": "image/jpeg"},
        wiki_cookies={"s": "1"},
        wiki_username="u",
    )

    assert result["summary"] == "추가함"
    _, merged = wiki["edits"][0]
    assert "|사진=rep.jpg" in merged
    assert "g0.png" in merged


def test_append_missing_page_fails(wiki, monkeypatch):
    monkeypatch.setattr(documents, "get_page_wikitext", lambda title: None)
    with pytest.raises(documents.PageConflictError):
        _run(documents.append_to_page_task, page_title="없음", text="x")


def test_dcimport_fetches_post_and_publishes_with_source(wiki, monkeypatch):
    post = DcPostData(
        source_url="https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1",
        gallery_id="sff",
        gallery_type="mgallery",
        post_no=1,
        title="글 제목",
        gallery_name="SFF",
        author="a",
        posted_at="",
        body_text="본문",
        images=[DcImage(url="https://dcimg1.dcinside.co.kr/viewimage.php?no=1", order=0)],
    )
    client = MagicMock()
    client.get_html.return_value = "<html></html>"
    monkeypatch.setattr(documents, "DcClient", lambda: client)
    monkeypatch.setattr(documents, "parse_dc_post", lambda html, parts: post)
    monkeypatch.setattr(
        documents, "download_images", lambda images, c: ([{"base64": "", "mime": "image/png"}], [])
    )
    monkeypatch.setattr(
        documents,
        "transform_dc_post_to_wiki",
        lambda post, **kw: {
            "title": "AI 제목",
            "fields": {"이름": "x"},
            "wikitext": "== 개요 ==\n본문",
        },
    )

    result = _run(
        documents.import_dcinside_task,
        url=post.source_url,
        template_name="인물정보",
        page_title="위키 제목",
    )

    title, wikitext, kwargs = wiki["published"][0]
    assert title == "위키 제목"
    assert wikitext.startswith("{{인물정보")
    assert kwargs["source_url"] == post.source_url
    assert result["source_meta"]["image_count"] == 1


def test_document_tasks_retry_transient_errors():
    options = documents.DOCUMENT_TASK_OPTIONS
    assert requests.RequestException in options["autoretry_for"]
    assert documents.generate_wiki_doc_task.name == "documents.generate"
    assert documents.generate_wiki_doc_task.retry_kwargs["countdown"] == 30
    assert documents.generate_wiki_doc_task.retry_backoff is False


def test_compute_retry_countdown():
    assert compute_retry_countdown(requests.RequestException()) == 30
    response = requests.Response()
    response.headers["Retry-After"] = "90"
    assert compute_retry_countdown(requests.HTTPError("429", response=response)) == 90
