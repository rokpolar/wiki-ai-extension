"""SPA 서빙·정적 파일 캐시 테스트."""

import pytest

from app.api import spa


@pytest.fixture
def ui_index(tmp_path, monkeypatch):
    index = tmp_path / "index.html"
    index.write_text(
        '<script>window.AI_EXTENSION_BASE="{{AI_EXTENSION_BASE}}"</script>', encoding="utf-8"
    )
    monkeypatch.setattr(spa, "UI_INDEX", index)
    monkeypatch.setattr("app.core.config.settings.AI_EXTENSION_BASE_PATH", "ai-extension/")
    spa._render_index.cache_clear()
    return index


@pytest.mark.parametrize("path", spa.SPA_ROUTES)
def test_spa_routes_serve_index_with_base(client, ui_index, path):
    response = client.get(path)
    assert response.status_code == 200
    assert 'window.AI_EXTENSION_BASE="/ai-extension"' in response.text
    assert response.headers["cache-control"] == "no-cache"


def test_unknown_api_route_is_json_404(client):
    response = client.get("/api/nope")
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"


def test_static_files_have_cache_headers(client):
    response = client.get("/static/favicon.ico")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=86400"
