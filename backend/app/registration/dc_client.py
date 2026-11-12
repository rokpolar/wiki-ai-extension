"""DC registration queries, global request spacing and Gallog activity counts."""

from __future__ import annotations

import json
import math
import re
import time
from dataclasses import asdict, dataclass

import redis

from app.core import keys
from app.core.config import settings
from app.core.redis import get_redis
from app.integrations.dcinside import (
    DcClient,
    DcFetchError,
    DcParseError,
    DcPostData,
    GalleryPost,
    parse_dc_post,
    parse_dc_url,
    parse_gallery_list,
    parse_gallog_page,
)
from app.integrations.dcinside.client import GALLERY_BASE_URL, GALLOG_BASE_URL

_UID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_FILTER_COUNT_SUFFIX_RE = re.compile(r"\s*\(\d[\d,]*\)\s*$")
MAX_GALLOG_PAGES = 500


@dataclass(frozen=True)
class GallogActivity:
    uid: str
    gallery_name: str
    post_count: int
    total_count: int | None
    private: bool = False
    threshold_reached: bool = False


class RedisRequestGate:
    """Use Redis to space DC requests across worker processes."""

    def __init__(self, client: redis.Redis, delay_sec: float):
        self.client = client
        self.delay = max(0.0, delay_sec)

    def __call__(self) -> None:
        if self.delay <= 0:
            return
        lock = self.client.lock(
            keys.REGISTRATION_DC_GATE_LOCK,
            timeout=max(10, int(self.delay * 4)),
            blocking_timeout=30,
        )
        if not lock.acquire(blocking=True):
            raise DcFetchError("THROTTLED", "디시 요청 전역 속도 제한 잠금을 획득하지 못했습니다.")
        try:
            wait = float(self.client.get(keys.REGISTRATION_DC_NEXT_AT) or 0) - time.time()
            if wait > 0:
                time.sleep(wait)
            self.client.set(
                keys.REGISTRATION_DC_NEXT_AT,
                str(time.time() + self.delay),
                ex=max(10, math.ceil(self.delay * 4)),
            )
        finally:
            lock.release()


class RegistrationDcClient:
    def __init__(
        self,
        *,
        session=None,
        redis_client: redis.Redis | None = None,
        request_delay: float | None = None,
    ):
        self.redis = redis_client or get_redis()
        delay = (
            settings.AUTO_APPROVAL_DC_REQUEST_DELAY_SEC if request_delay is None else request_delay
        )
        self.dc = DcClient(session=session, throttle=RedisRequestGate(self.redis, delay))

    def fetch_gallery_list(self, gallery_id: str, page: int = 1) -> list[GalleryPost]:
        html = self.dc.get_html(
            f"{GALLERY_BASE_URL}/mgallery/board/lists/", params={"id": gallery_id, "page": page}
        )
        return parse_gallery_list(html)

    def fetch_post(self, url: str) -> DcPostData:
        html = self.dc.get_html(url)
        try:
            post = parse_dc_post(html, parse_dc_url(url))
        except DcParseError:
            raise
        except Exception as exc:
            raise DcParseError("SCHEMA", f"게시글 HTML 파싱 실패: {exc}") from exc
        if not post.author_uid:
            raise DcParseError(
                "NO_AUTHOR_UID", "게시글에서 고정닉 data-uid를 찾지 못했습니다.", retryable=False
            )
        return post

    def _cache(self, key: str, result: GallogActivity) -> GallogActivity:
        self.redis.set(
            key,
            json.dumps(asdict(result), ensure_ascii=False),
            ex=settings.AUTO_APPROVAL_ACTIVITY_CACHE_SEC,
        )
        return result

    def count_gallery_activity(
        self,
        uid: str,
        gallery_name: str,
        *,
        threshold: int,
        use_cache: bool = True,
    ) -> GallogActivity:
        """Count posts in gallery_name until threshold. If the Gallog filter selects only this
        gallery, use the total on the first page.
        """
        if not _UID_RE.fullmatch(uid):
            raise DcParseError("INVALID_UID", "유효하지 않은 data-uid입니다.", retryable=False)
        cache_key = keys.registration_gallog_cache(uid, gallery_name, threshold)
        if use_cache and (cached := self.redis.get(cache_key)):
            return GallogActivity(**json.loads(cached))

        target = gallery_name.casefold()
        count = 0
        total_count: int | None = None
        for page in range(1, MAX_GALLOG_PAGES + 1):
            parsed = parse_gallog_page(
                self.dc.get_html(f"{GALLOG_BASE_URL}/{uid}/posting", params={"page": page})
            )
            if parsed.private:
                return self._cache(
                    cache_key, GallogActivity(uid, gallery_name, 0, total_count, private=True)
                )
            if page == 1:
                total_count = parsed.total_count
                filters = {
                    _FILTER_COUNT_SUFFIX_RE.sub("", name).strip().casefold()
                    for name in parsed.filter_names
                    if name.strip()
                } - {"전체"}
                if total_count is not None and filters == {target}:
                    return self._cache(
                        cache_key,
                        GallogActivity(
                            uid,
                            gallery_name,
                            total_count,
                            total_count,
                            threshold_reached=total_count >= threshold,
                        ),
                    )
            count += sum(1 for name in parsed.gallery_names if name.casefold() == target)
            if count >= threshold or not parsed.has_next:
                break
        else:
            raise DcParseError("SCHEMA", "갤로그 페이지 수가 비정상적으로 많아 중단했습니다.")

        return self._cache(
            cache_key,
            GallogActivity(
                uid, gallery_name, count, total_count, threshold_reached=count >= threshold
            ),
        )
