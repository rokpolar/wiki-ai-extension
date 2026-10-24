"""Distributed build leases: one builder per group and two builders globally."""

from contextlib import contextmanager
import hashlib
import secrets
import threading

from cache import required_client
from config import settings


class BuildBusy(RuntimeError):
    pass


_RELEASE = "if redis.call('get',KEYS[1]) == ARGV[1] then return redis.call('del',KEYS[1]) else return 0 end"
_RENEW = "if redis.call('get',KEYS[1]) == ARGV[1] then return redis.call('expire',KEYS[1],90) else return 0 end"


@contextmanager
def distributed_build(template):
    if settings.is_mediawiki_mock:
        yield lambda: None
        return
    client = required_client()  # Missing Redis cannot create independent workers.
    token = secrets.token_urlsafe(24)
    group = "filter:build:group:" + hashlib.sha256(template.encode()).hexdigest()
    keys = []
    stop, lost = threading.Event(), threading.Event()

    def renew():
        while not stop.wait(20):
            try:
                if not all(client.eval(_RENEW, 1, key, token) for key in keys):
                    lost.set()
                    return
            except Exception:
                lost.set()
                return

    worker = None
    try:
        if not client.set(group, token, nx=True, ex=90):
            raise BuildBusy("This group is already being built")
        keys.append(group)
        for slot in range(2):
            key = f"filter:build:slot:{slot}"
            if client.set(key, token, nx=True, ex=90):
                keys.append(key)
                break
        else:
            raise BuildBusy("Two filter builds are already running")
        worker = threading.Thread(target=renew, daemon=True)
        worker.start()

        def verify():
            if lost.is_set() or not all(
                client.eval(_RENEW, 1, key, token) for key in keys
            ):
                raise RuntimeError("Filter build lease lost; snapshot not published")

        yield verify
    finally:
        stop.set()
        if worker:
            worker.join(timeout=4)
        for key in reversed(keys):
            try:
                client.eval(_RELEASE, 1, key, token)
            except Exception:
                pass  # The short lease expires; never delete another owner's key.
