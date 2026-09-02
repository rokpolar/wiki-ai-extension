from __future__ import annotations

import json
import math
import re
import time
from dataclasses import asdict, dataclass
from enum import StrEnum
from urllib.parse import urljoin

import redis
import requests
from bs4 import BeautifulSoup

from config import settings
from dcinside.fetcher import DEFAULT_HEADERS
from dcinside.models import DcPostData
from dcinside.parser import parse_dc_post
from dcinside.url_validator import parse_dc_url


class DcFailureKind(StrEnum):
    NETWORK = "network"
    BLOCKED = "blocked"
    EMPTY = "empty"
    SCHEMA = "schema"


class RegistrationDcError(RuntimeError):
    def __init__(self, kind: DcFailureKind, message: str, *, retryable: bool = True):
        super().__init__(message)
        self.kind = kind
        self.retryable = retryable


@dataclass(frozen=True)
class GalleryPost:
    post_no: int
    title: str
    url: str
    author_uid: str | None


@dataclass(frozen=True)
class GallogActivity:
    uid: str
    gallery_name: str
    post_count: int
    total_count: int | None
    private: bool = False
    threshold_reached: bool = False


@dataclass(frozen=True)
class _GallogPage:
    total_count: int | None
    gallery_names: tuple[str, ...]
    filter_names: tuple[str, ...]
    private: bool
    has_next: bool


_TOTAL_RE = re.compile(r"(?:게시글|posting)\s*\(\s*([\d,]+)\s*\)", re.IGNORECASE)
_UID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class DcRegistrationClient:
    """Polite DCInside client used only by the registration worker."""

    def __init__(
        self,
        *,
        session: requests.Session | None = None,
        redis_client: redis.Redis | None = None,
        request_delay: float | None = None,
    ):
        self.session = session or requests.Session()
        self.session.headers.update(DEFAULT_HEADERS)
        self.redis = redis_client or redis.from_url(
            settings.CELERY_RESULT_BACKEND,
            decode_responses=True,
        )
        self.request_delay = max(
            0.0,
            settings.AUTO_APPROVAL_DC_REQUEST_DELAY_SEC
            if request_delay is None
            else request_delay,
        )

    def _throttle(self) -> None:
        if self.request_delay <= 0:
            return
        lock = self.redis.lock(
            "registration:dc:request-gate-lock",
            timeout=max(10, int(self.request_delay * 4)),
            blocking_timeout=30,
        )
        if not lock.acquire(blocking=True):
            raise RegistrationDcError(
                DcFailureKind.NETWORK,
                "디시 요청 전역 속도 제한 잠금을 획득하지 못했습니다.",
            )
        try:
            next_at_raw = self.redis.get("registration:dc:request-next-at")
            next_at = float(next_at_raw or 0)
            wait = next_at - time.time()
            if wait > 0:
                time.sleep(wait)
            self.redis.set(
                "registration:dc:request-next-at",
                str(time.time() + self.request_delay),
                ex=max(10, math.ceil(self.request_delay * 4)),
            )
        finally:
            lock.release()

    def _get(self, url: str, *, params: dict | None = None) -> str:
        self._throttle()
        try:
            response = self.session.get(
                url,
                params=params,
                timeout=settings.DC_FETCH_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise RegistrationDcError(
                DcFailureKind.NETWORK,
                f"디시 요청 실패: {exc}",
            ) from exc
        if response.status_code in {403, 429}:
            raise RegistrationDcError(
                DcFailureKind.BLOCKED,
                f"디시 요청이 차단되었습니다 (HTTP {response.status_code}).",
            )
        if response.status_code != 200:
            raise RegistrationDcError(
                DcFailureKind.NETWORK,
                f"디시 요청 실패 (HTTP {response.status_code}).",
            )
        if not response.content or not response.text.strip():
            raise RegistrationDcError(
                DcFailureKind.EMPTY,
                "디시가 HTTP 200 빈 응답을 반환했습니다.",
            )
        return response.text

    @staticmethod
    def parse_gallery_list(html: str) -> list[GalleryPost]:
        soup = BeautifulSoup(html, "html.parser")
        rows = soup.select("tr.ub-content[data-no]")
        if not rows:
            raise RegistrationDcError(
                DcFailureKind.SCHEMA,
                "갤러리 목록의 일반 글 행을 찾지 못했습니다.",
            )

        posts: list[GalleryPost] = []
        for row in rows:
            raw_no = (row.get("data-no") or "").strip()
            if not raw_no.isdigit():
                continue
            number_cell = row.select_one(".gall_num")
            if number_cell and not number_cell.get_text(strip=True).isdigit():
                continue
            link = row.select_one(".gall_tit a[href*='no=']")
            if not link:
                continue
            title = link.get_text(" ", strip=True)
            if not title:
                continue
            writer = row.select_one(".gall_writer")
            uid = ((writer.get("data-uid") if writer else "") or "").strip() or None
            posts.append(
                GalleryPost(
                    post_no=int(raw_no),
                    title=title,
                    url=urljoin("https://gall.dcinside.com", link.get("href") or ""),
                    author_uid=uid,
                )
            )
        if not posts:
            raise RegistrationDcError(
                DcFailureKind.SCHEMA,
                "갤러리 목록에서 처리 가능한 일반 글을 찾지 못했습니다.",
            )
        return posts

    def fetch_gallery_list(self, gallery_id: str) -> list[GalleryPost]:
        html = self._get(
            "https://gall.dcinside.com/mgallery/board/lists/",
            params={"id": gallery_id},
        )
        return self.parse_gallery_list(html)

    def fetch_post(self, url: str) -> DcPostData:
        html = self._get(url)
        try:
            post = parse_dc_post(html, parse_dc_url(url))
        except Exception as exc:
            raise RegistrationDcError(
                DcFailureKind.SCHEMA,
                f"게시글 HTML 파싱 실패: {exc}",
            ) from exc
        if not post.author_uid:
            raise RegistrationDcError(
                DcFailureKind.SCHEMA,
                "게시글에서 고정닉 data-uid를 찾지 못했습니다.",
                retryable=False,
            )
        return post

    @staticmethod
    def parse_gallog_page(html: str) -> _GallogPage:
        soup = BeautifulSoup(html, "html.parser")
        text = soup.get_text(" ", strip=True)
        total_match = _TOTAL_RE.search(text)
        total_count = int(total_match.group(1).replace(",", "")) if total_match else None

        rows = soup.select(
            ".cont_listbox li, .gallog_list li, ul.cont_list li, "
            "tr.ub-content, .posting_list li"
        )
        gallery_names = tuple(
            element.get_text(" ", strip=True)
            for element in soup.select("span.gall_name, .gall_name")
            if element.get_text(" ", strip=True)
        )
        filter_names = tuple(
            element.get_text(" ", strip=True)
            for element in soup.select(
                ".option_box li, .option_list li, .choice_box li, "
                ".gallog_option li, select[name='gallery'] option"
            )
            if element.get_text(" ", strip=True)
        )
        private_marker = bool(
            soup.select_one(".private, .private_txt, .secret, .no_access")
        ) or bool(
            re.search(
                r"(?:게시글|포스팅)[^.\n]{0,30}비공개|"
                r"비공개[^.\n]{0,30}(?:게시글|포스팅)",
                text,
            )
        )
        if total_count is not None and not gallery_names and "비공개" in text:
            private_marker = True
        if private_marker and not gallery_names:
            return _GallogPage(total_count, (), filter_names, True, False)

        page_links = soup.select("a[href*='page=']")
        current_page = 1
        current = soup.select_one(".page_num strong, .bottom_paging_box em, .paging strong")
        if current and current.get_text(strip=True).isdigit():
            current_page = int(current.get_text(strip=True))
        next_pages = []
        for link in page_links:
            match = re.search(r"[?&]page=(\d+)", link.get("href") or "")
            if match:
                next_pages.append(int(match.group(1)))
        has_next = any(page > current_page for page in next_pages)

        if total_count is None and not rows and not gallery_names:
            raise RegistrationDcError(
                DcFailureKind.SCHEMA,
                "갤로그의 총계, 게시글 행, 비공개 표식을 모두 찾지 못했습니다.",
            )
        if total_count and not rows and not gallery_names and not private_marker:
            raise RegistrationDcError(
                DcFailureKind.SCHEMA,
                "공개 갤로그 총계는 있지만 게시글 행이 없습니다.",
            )
        return _GallogPage(total_count, gallery_names, filter_names, False, has_next)

    def _cache_key(self, uid: str, gallery_name: str, threshold: int) -> str:
        return f"registration:gallog:{uid}:{gallery_name.casefold()}:{threshold}"

    def count_gallery_activity(
        self,
        uid: str,
        gallery_name: str,
        *,
        threshold: int,
        use_cache: bool = True,
    ) -> GallogActivity:
        if not _UID_RE.fullmatch(uid):
            raise RegistrationDcError(
                DcFailureKind.SCHEMA,
                "유효하지 않은 data-uid입니다.",
                retryable=False,
            )
        cache_key = self._cache_key(uid, gallery_name, threshold)
        if use_cache:
            cached = self.redis.get(cache_key)
            if cached:
                return GallogActivity(**json.loads(cached))

        count = 0
        page = 1
        total_count: int | None = None
        while True:
            html = self._get(
                f"https://gallog.dcinside.com/{uid}/posting",
                params={"page": page},
            )
            parsed = self.parse_gallog_page(html)
            if parsed.private:
                result = GallogActivity(uid, gallery_name, 0, total_count, private=True)
                self.redis.set(
                    cache_key,
                    json.dumps(asdict(result), ensure_ascii=False),
                    ex=settings.AUTO_APPROVAL_ACTIVITY_CACHE_SEC,
                )
                return result
            if page == 1:
                total_count = parsed.total_count
                normalized_filters = {
                    re.sub(r"\s*\(\d[\d,]*\)\s*$", "", name).strip().casefold()
                    for name in parsed.filter_names
                    if name.strip()
                }
                normalized_filters.discard("전체")
                if (
                    total_count is not None
                    and normalized_filters == {gallery_name.casefold()}
                ):
                    result = GallogActivity(
                        uid,
                        gallery_name,
                        total_count,
                        total_count,
                        threshold_reached=total_count >= threshold,
                    )
                    self.redis.set(
                        cache_key,
                        json.dumps(asdict(result), ensure_ascii=False),
                        ex=settings.AUTO_APPROVAL_ACTIVITY_CACHE_SEC,
                    )
                    return result
            count += sum(
                1 for name in parsed.gallery_names if name.casefold() == gallery_name.casefold()
            )
            if count >= threshold:
                result = GallogActivity(
                    uid,
                    gallery_name,
                    count,
                    total_count,
                    threshold_reached=True,
                )
                self.redis.set(
                    cache_key,
                    json.dumps(asdict(result), ensure_ascii=False),
                    ex=settings.AUTO_APPROVAL_ACTIVITY_CACHE_SEC,
                )
                return result
            if not parsed.has_next:
                break
            page += 1
            if page > 500:
                raise RegistrationDcError(
                    DcFailureKind.SCHEMA,
                    "갤로그 페이지 수가 비정상적으로 많아 중단했습니다.",
                )

        result = GallogActivity(
            uid,
            gallery_name,
            count,
            total_count,
            threshold_reached=count >= threshold,
        )
        self.redis.set(
            cache_key,
            json.dumps(asdict(result), ensure_ascii=False),
            ex=settings.AUTO_APPROVAL_ACTIVITY_CACHE_SEC,
        )
        return result

