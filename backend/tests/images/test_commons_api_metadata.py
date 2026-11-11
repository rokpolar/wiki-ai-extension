import json

import pytest

from app.images.commons_metadata import inspect_commons
from app.integrations.http import FetchResult
from tests.images.test_commons_image_rights import IMAGE, ZERO, record


def payload(**changes):
    metadata = {
        "Artist": {"value": "FritzchensFritz"},
        "LicenseUrl": {"value": ZERO},
        "LicenseShortName": {"value": "CC0"},
        **changes,
    }
    return {
        "query": {
            "pages": {
                "7": {"imageinfo": [{"url": IMAGE, "sha1": "a" * 40, "extmetadata": metadata}]}
            }
        }
    }


def check(data):
    return inspect_commons(
        record(), fetcher=lambda url, **kw: FetchResult(url, 200, {}, json.dumps(data).encode())
    )


def test_commons_api_original_hash_author_and_license():
    result = check(payload())
    assert result["rights_status"] == "verified"
    assert result["commons_metadata"]["sha1"] == "a" * 40


@pytest.mark.parametrize(
    "change",
    [
        {"LicenseReview": {"value": "review pending"}},
        {"LicenseUrl": {"value": "https://creativecommons.org/licenses/by-nd/4.0/"}},
        {"Artist": {"value": "Another author"}},
        {"Credit": {"value": "Flickr external source"}},
    ],
)
def test_pending_review_restricted_license_or_wrong_author_is_held(change):
    assert check(payload(**change))["rights_status"] == "needs_review"


def test_deleted_or_changed_original_is_held():
    data = payload()
    data["query"]["pages"]["7"]["imageinfo"][0]["url"] = IMAGE.replace("CPU", "Other")
    assert check(data)["rights_status"] == "needs_review"
    assert check({"query": {"pages": {"-1": {"missing": ""}}}})["rights_status"] == "needs_review"
