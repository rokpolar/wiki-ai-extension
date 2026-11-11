"""Readiness coordinator with an explicit lower-layer storage dependency."""

from app.core.health import readiness as dependency_readiness
from app.storage.health import database_status


def readiness():
    return dependency_readiness(database_probe=database_status)
