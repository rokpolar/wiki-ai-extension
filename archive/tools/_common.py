"""운영 도구 스크립트 공용 — backend 패키지 import 경로와 Bot Password 로그인 사이트.

설정은 현재 디렉터리의 .env(또는 환경 변수)에서 읽으므로 backend 디렉터리에서 실행한다.
    cd backend && .venv/bin/python ../tools/<script>.py
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def bot_site():
    """Bot Password 계정으로 로그인한 mwclient Site를 반환한다 (편집용)."""
    import mwclient

    from app.core.config import settings
    from app.integrations.http import USER_AGENT
    from app.integrations.mediawiki.urls import site_parts

    if not settings.MW_APPROVAL_USERNAME or not settings.MW_APPROVAL_PASSWORD:
        raise SystemExit("MW_APPROVAL_USERNAME/MW_APPROVAL_PASSWORD(Bot Password)를 설정하세요.")
    scheme, host, path = site_parts()
    site = mwclient.Site(host, path=path, scheme=scheme, clients_useragent=USER_AGENT)
    site.login(settings.MW_APPROVAL_USERNAME, settings.MW_APPROVAL_PASSWORD)
    return site
