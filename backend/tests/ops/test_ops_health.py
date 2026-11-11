"""Readiness is a cheap dependency probe, independent from process liveness."""

import sqlite3
from pathlib import Path

import pytest
import redis
from starlette.testclient import TestClient

from app.core.config import settings
from app.services.health import readiness


def ready_database():
    database = Path(settings.PLUGIN_DB_PATH)
    database.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(database) as conn:
        for table in (
            "drafts",
            "document_preparations",
            "document_submissions",
            "document_publications",
            "publication_targets",
            "draft_owner_accounts",
            "draft_approvals",
            "draft_publish_attempts",
        ):
            conn.execute(f"CREATE TABLE {table} (id TEXT)")
        conn.execute("CREATE TABLE pipeline_migrations (name TEXT)")
        conn.execute("INSERT INTO pipeline_migrations VALUES ('single-product-v1')")


def test_readiness_rejects_missing_database_without_creating_it(client):
    assert client.get("/livez").status_code == 200
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json()["checks"]["database"] == "unavailable"
    assert not Path(settings.PLUGIN_DB_PATH).exists()


def test_api_and_mcp_readiness_share_dependencies(client, monkeypatch):
    from app.mcp_server.main import create_app

    ready_database()
    assert client.get("/readyz").status_code == 200
    with TestClient(create_app()) as plugin:
        assert plugin.get("/readyz").status_code == 200
        monkeypatch.setattr(
            "app.core.health.get_redis", lambda: (_ for _ in ()).throw(redis.ConnectionError())
        )
        assert plugin.get("/livez").status_code == 200
        assert plugin.get("/readyz").status_code == 503
    assert client.get("/readyz").status_code == 503


@pytest.mark.parametrize(
    "setting,value", [("MW_SITE_URL", ""), ("MW_SITE_URL", "bad"), ("PLUGIN_PUBLIC_URL", "bad")]
)
def test_readiness_requires_local_configuration_without_echoing_it(monkeypatch, setting, value):
    ready_database()
    monkeypatch.setattr(settings, setting, value)
    result = readiness()
    assert not result["ready"]
    assert result["checks"]["wiki_configuration"] == "missing"
    assert "bad" not in str(result)


def test_readiness_requires_completed_migration():
    ready_database()
    with sqlite3.connect(settings.PLUGIN_DB_PATH) as conn:
        conn.execute("DELETE FROM pipeline_migrations")
    assert readiness()["checks"]["database"] == "migration_required"
