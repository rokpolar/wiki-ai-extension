"""Compatibility paths for SQLite access; DDL lives in storage.schema."""

from app.storage.db import connect as connect
from app.storage.db import read_connection as shared_read_connection
from app.storage.schema import initialize as initialize


def read_connection():
    """Keep the pipeline's 10-second timeout and query-only behavior."""
    return shared_read_connection(timeout=10, query_only=True)
