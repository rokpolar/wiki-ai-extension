"""미디어위키 연동 — URL, Action API, 문서 조회·저장, 파일 업로드, TemplateData."""

from app.integrations.mediawiki.api import WikiApi, is_logged_in
from app.integrations.mediawiki.errors import (
    MediaWikiError,
    MediaWikiNotConfigured,
    PageConflictError,
    WikiApiError,
    WikiPermissionError,
    WikiUnavailableError,
)
from app.integrations.mediawiki.pages import (
    get_page_wikitext,
    list_page_titles,
    publish_new_page,
    publish_page_edit,
)
from app.integrations.mediawiki.templatedata import (
    get_template_data,
    get_templates_data,
    list_template_names,
    strip_template_namespace,
)
from app.integrations.mediawiki.uploads import (
    find_representative_image_param,
    sanitize_upload_filename,
    upload_gallery_images,
    upload_representative_image,
)
from app.integrations.mediawiki.urls import api_url, edit_url, page_url

__all__ = [
    "MediaWikiError",
    "MediaWikiNotConfigured",
    "PageConflictError",
    "WikiApi",
    "WikiApiError",
    "WikiPermissionError",
    "WikiUnavailableError",
    "api_url",
    "edit_url",
    "find_representative_image_param",
    "get_page_wikitext",
    "get_template_data",
    "get_templates_data",
    "is_logged_in",
    "list_page_titles",
    "list_template_names",
    "page_url",
    "publish_new_page",
    "publish_page_edit",
    "sanitize_upload_filename",
    "strip_template_namespace",
    "upload_gallery_images",
    "upload_representative_image",
]
