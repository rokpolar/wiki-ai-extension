"""Public catalog contract for new approved models, without a matching seed entry."""
import pytest

from test_model_submissions import ADMIN, API, BROWSER, QUEUE, FakeWikiAuth, auth_client, browser, media_client, settings, upload  # noqa: F401


@pytest.mark.parametrize("category", ["mobo", "ram", "gpu", "psu", "cooler", "aio", "fan_top", "fan_rear"])
def test_new_part_appears_on_approval(settings, category):  # noqa: F811
    client, _ = auth_client(settings)
    title = "Community " + category.replace("_", " ")
    target = "cooler" if category == "aio" else category

    def matches():
        parts = client.get(API + "/catalog").json()["parts"]
        return [part for part in parts if part["wikiTitle"] == title]

    with client:
        assert not matches()
        res = upload(client, title, category, headers=browser())
        assert res.status_code == 201, res.text
        published = res.json()
        assert published["status"] == "approved"
        item, = matches()
        assert item["category"] == target
        assert item["glbUrl"] == published["publishedGlbUrl"] and item["modelTier"] == "glb"
        assert item["mountInterface"] == published["validation"]["metrics"]["mountInterface"]
        assert client.get(item["glbUrl"]).status_code == 200
        if category == "aio":
            assert item["specs"]["coolerStyle"] == "aio"
        resolved = client.get(API + "/resolve-parts", params={"titles": title}).json()
        assert resolved["resolved"][title]["id"] == item["id"]


def test_pending_part_appears_only_after_review(settings):  # noqa: F811
    title = "Community GPU Queue"
    with media_client(settings, set(), wiki_auth=FakeWikiAuth()) as client:
        pending = upload(client, title, "gpu", headers=BROWSER).json()
        assert pending["status"] == "pending"
        assert all(p["wikiTitle"] != title for p in client.get(API + "/catalog").json()["parts"])
        response = client.post(f"{QUEUE}/{pending['id']}/approve", headers=ADMIN)
        assert response.status_code == 200, response.text
        approved = response.json()
        parts = client.get(API + "/catalog").json()["parts"]
        assert [p["glbUrl"] for p in parts if p["wikiTitle"] == title] == [approved["publishedGlbUrl"]]


def test_approved_case_can_be_selected_and_saved(settings):  # noqa: F811
    with media_client(settings, set(), wiki_auth=FakeWikiAuth()) as client:
        title = "New Assembly Case"
        pending = upload(client, title, "case").json()
        approved = client.post(f"{QUEUE}/{pending['id']}/approve", headers=ADMIN).json()
        catalog = client.get(API + "/catalog").json()
        case, = [c for c in catalog["cases"] if c["wikiTitle"] == title]
        assert case["glbUrl"] == approved["publishedGlbUrl"]
        assert case["finishes"][0]["id"] == case["defaultFinish"] == "original"
        assert "mobo" in case["supportedCategories"]
        payload = {"caseId": case["id"], "selection": {}, "studioConfig": {}, "airflow": {}}
        assert client.post(API + "/builds", json=payload).status_code == 201
        assert client.post(API + "/compatibility", json=payload).status_code == 200
