"""Image fetching, upload and provenance verification."""

from __future__ import annotations

import base64
import hashlib

import app.images.authority as _image_authority
import app.images.backfill_manifest as _image_backfill_manifest
import app.images.candidates as _image_candidates
import app.images.flow as _image_flow
import app.images.runtime as _image_runtime
from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.errors import MediaWikiError
from app.integrations.mediawiki.fileinfo import verify_wiki_file
from app.integrations.mediawiki.identity import _draft_principal
from app.integrations.mediawiki.uploads import (
    PROVENANCE_ERRORS,
    ProvenanceConflict,
    _ensure_provenance,
    provenance_wikitext,
)


def default_uploader(session, page_title, *, require_authority: bool = True):
    def authorize(selected):
        _image_runtime.assert_active_lease()
        if require_authority:
            return _image_authority.validate_use(_draft_principal(session), selected)
        return None

    def upload(selected):
        if (
            selected.get("rights_status") != "verified"
            or selected.get("match_status") != "verified"
            or not selected.get("sha256")
        ):
            raise ConnectionError("rights_unverified")

        _image_authority.validate_use(_draft_principal(session), selected)
        provenance = {
            "rights_status": "verified",
            "source_page_url": selected.get("source_page_url") or "",
            "image_url": selected.get("image_url") or "",
            "rights_holder": selected.get("rights_holder") or "",
            "reuse_basis": selected.get("reuse_basis") or selected.get("license_name") or "",
            "reuse_basis_type": selected.get("reuse_basis_type") or "",
            "license_name": selected.get("license_name") or "",
            "license_url": selected.get("license_url") or "",
            "attribution_text": selected.get("attribution_text") or "",
            "sha256": selected.get("sha256") or "",
        }
        if any(
            not provenance[key]
            for key in (
                "source_page_url",
                "image_url",
                "rights_holder",
                "reuse_basis",
                "reuse_basis_type",
            )
        ):
            raise ConnectionError("rights_unverified")
        content, check = _image_candidates.fetch_external_image(selected.get("image_url") or "")
        if (
            content is None
            or check.get("status") != "validated"
            or not selected.get("sha256")
            or check.get("sha256") != selected["sha256"]
        ):
            raise ConnectionError(check.get("error_code") or "upload_failed")
        name = (selected.get("image_url") or "image").split("?", 1)[0].rsplit("/", 1)[-1]
        authorize(selected)
        result = _image_flow.upload_and_verify(
            {
                "base64": base64.b64encode(content).decode("ascii"),
                "mime": check["mime"],
                "width": check["width"],
                "height": check["height"],
                "filename": name,
            },
            {"source": "external", "rights_status": "verified"},
            page_title=page_title,
            task_id="representative-image",
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
            provenance=provenance,
        )
        if result.get("status") != "verified" or not result.get("filename"):
            raise ConnectionError(result.get("error_code") or "upload_failed")
        if result.get("provenance_status") not in {None, "written"}:
            raise ConnectionError("provenance_write_failed")
        return {"filename": result["filename"]}

    def provenance(intent, name):
        """Check the file's public record, repairing it only under current authority."""

        _image_backfill_manifest.assert_apply_lease()
        authorize(intent)
        record = provenance_wikitext(
            intent.get("page_title") or page_title,
            _image_candidates.provenance_for_upload(intent),
            sha256=intent.get("sha256") or "",
        )
        try:
            written = _ensure_provenance(
                name, record, wiki_cookies=session.wiki_cookies, wiki_username=session.username
            )
        except ProvenanceConflict:
            return "review_required"
        except (MediaWikiError, OSError, ValueError):
            return "failed"
        return "written" if written else "failed"

    def recover(intent):
        """Find an interrupted upload by bytes, then repair its provenance without uploading."""

        authorize(intent)
        content, check = _image_candidates.fetch_external_image(intent.get("image_url") or "")
        if (
            content is None
            or check.get("status") != "validated"
            or check.get("sha256") != intent.get("sha256")
        ):
            return None
        api = WikiApi(cookies=session.wiki_cookies)
        continuation = {}
        found = False
        for _ in range(10):
            response = api.get(
                action="query",
                list="allimages",
                aisha1=hashlib.sha1(content).hexdigest(),
                aiprop="url|sha1",
                ailimit=50,
                **continuation,
            )
            for image in response.get("query", {}).get("allimages", []):
                found = True
                name = image.get("name") or ""
                proven = proven_file(default_file_lookup, name, intent.get("sha256"))
                if not proven or proven.get("transient"):
                    continue
                state = provenance(intent, name)
                if state == "written":
                    return {"filename": proven["filename"]}
                return {"error_code": PROVENANCE_ERRORS[state]}
            continuation = response.get("continue") or {}
            if not continuation:
                # Only a finished search with no match proves the write never landed.
                return None if found else {"absent": True}
        return None

    upload.recover = recover
    upload.authorize = authorize
    upload.provenance = provenance
    return upload


def default_file_lookup(filename):
    checked = verify_wiki_file(filename)
    if checked.get("status") == "verified":
        url = checked.get("url") or ""
        sha = ""
        if url:
            content, image = _image_candidates.fetch_external_image(url)
            if content is not None:
                sha = image.get("sha256") or ""
        return {
            "observed_file_status": "verified",
            "filename": checked.get("filename") or filename,
            "url": url,
            "sha256": sha,
            "transient": False,
            "page_text": "",
            "links": [],
        }
    message = checked.get("message") or ""
    if "파일 판이 없습니다" in message:
        return {"observed_file_status": "missing", "filename": filename, "transient": False}
    return {"observed_file_status": "unavailable", "filename": filename, "transient": True}


def upload_or_recover(uploader, file_lookup, selected, filename):
    fallback = filename or (selected.get("image_url") or "").split("?", 1)[0].rsplit("/", 1)[-1]
    try:
        uploaded = uploader(selected)
    except PermissionError:
        raise
    except (OSError, TimeoutError, ConnectionError):
        recover = getattr(uploader, "recover", None)
        recovered = recover(selected) if recover else None
        name = (recovered or {}).get("filename") or fallback
        proven = proven_file(file_lookup, name, selected.get("sha256"))
        if proven and proven.get("filename"):
            return proven["filename"], "recovered"
        return filename, "failed"
    name = (uploaded or {}).get("filename") or filename
    return name, "uploaded" if name else "failed"


def same_filename(left, right):
    return (left or "").replace("_", " ").strip() == (right or "").replace("_", " ").strip()


def proven_file(file_lookup, filename, sha):
    """A wiki file is the same image only when its bytes hash matches."""
    if not filename or not sha:
        return None
    looked = file_lookup(filename)
    if looked.get("transient"):
        return {"transient": True}
    if (
        looked.get("observed_file_status") == "verified"
        and looked.get("url")
        and looked.get("sha256")
        and looked["sha256"] == sha
    ):
        return {"filename": looked.get("filename") or filename, "sha256": sha}
    return None
