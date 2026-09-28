"""임시저장 저장소·API 테스트."""

import pytest

from app.storage import drafts as store

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8


@pytest.fixture(autouse=True)
def draft_root(tmp_path, monkeypatch):
    root = tmp_path / "drafts"
    monkeypatch.setattr("app.storage.drafts.settings.DRAFT_STORAGE_ROOT", str(root))
    return root


def _save(username="alice", draft_id=None, **fields):
    return store.save_draft(
        username=username,
        is_admin=False,
        draft_id=draft_id,
        draft_type=store.DRAFT_TYPE_GENERATE,
        fields={"page_title": "테스트", "text": "본문", "label": "", **fields},
        ai_images=[{"filename": "a.png", "mime": "image/png", "content": PNG}],
        representative_image=None,
    )


def test_save_writes_metadata_and_files(draft_root):
    saved = _save()
    assert saved["label"] == "테스트"
    assert saved["image_count"] == 1
    image = saved["images"][0]
    draft = store.get_accessible_draft(saved["draft_id"], username="alice", is_admin=False)
    path, mime = store.get_image_file(draft, image["image_id"])
    assert path.read_bytes() == PNG
    assert mime == "image/png"
    assert path.is_relative_to(draft_root / "alice")


def test_access_is_owner_or_admin():
    saved = _save()
    assert store.get_accessible_draft(saved["draft_id"], username="bob", is_admin=False) is None
    assert store.get_accessible_draft(saved["draft_id"], username="admin", is_admin=True)


def test_path_segments_are_sanitized(draft_root):
    saved = _save(username="../../etc")
    draft = store.get_accessible_draft(saved["draft_id"], username="../../etc", is_admin=False)
    path, _ = store.get_image_file(draft, saved["images"][0]["image_id"])
    assert path.resolve().is_relative_to(draft_root.resolve())


def test_update_replaces_images_and_keeps_id():
    saved = _save()
    updated = _save(draft_id=saved["draft_id"], page_title="수정")
    assert updated["draft_id"] == saved["draft_id"]
    assert updated["page_title"] == "수정"
    assert updated["images"][0]["image_id"] != saved["images"][0]["image_id"]


def test_limit(monkeypatch):
    monkeypatch.setattr("app.storage.drafts.settings.DRAFT_MAX_PER_USER", 1)
    _save()
    with pytest.raises(store.DraftLimitReached):
        _save()


def test_list_filters_by_type():
    _save()
    assert len(store.list_user_drafts("alice", "generate")) == 1
    assert store.list_user_drafts("alice", "append") == []


def test_delete_removes_files(draft_root):
    saved = _save()
    draft = store.get_accessible_draft(saved["draft_id"], username="alice", is_admin=False)
    store.delete_draft(draft)
    assert store.get_accessible_draft(saved["draft_id"], username="alice", is_admin=False) is None
    assert not (draft_root / "alice" / saved["draft_id"]).exists()


def test_drafts_api_requires_login(client):
    assert client.get("/api/drafts").status_code == 401


def test_drafts_api_round_trip(user_client):
    response = user_client.post(
        "/api/drafts",
        data={"draft_type": "append", "page_title": "문서", "instruction": "요약"},
        files={"images": ("a.png", PNG, "image/png")},
    )
    assert response.status_code == 200
    draft = response.json()
    assert draft["draft_type"] == "append"
    assert draft["instruction"] == "요약"

    listed = user_client.get("/api/drafts?draft_type=append").json()
    assert [item["draft_id"] for item in listed] == [draft["draft_id"]]

    image_id = draft["images"][0]["image_id"]
    image = user_client.get(f"/api/drafts/{draft['draft_id']}/images/{image_id}")
    assert image.content == PNG

    assert user_client.delete(f"/api/drafts/{draft['draft_id']}").json()["ok"] is True
    assert user_client.get(f"/api/drafts/{draft['draft_id']}").status_code == 404


def test_drafts_api_rejects_empty(user_client):
    response = user_client.post("/api/drafts", data={"draft_type": "generate"})
    assert response.status_code == 400
    assert response.json()["code"] == "EMPTY_DRAFT"
