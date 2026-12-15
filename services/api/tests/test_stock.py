import httpx
import pytest

from app import stock
from app.domain import TimedText


def fixture():
    return {"title": "File:Ocean near coast.webm", "imageinfo": [{
        "mime": "video/webm", "width": 1280, "height": 720, "size": 1234567,
        "url": "https://upload.wikimedia.org/wikipedia/commons/1/11/Example.webm",
        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Example.webm",
        "extmetadata": {k: {"value": v} for k, v in {
            "License": "cc0", "LicenseUrl": stock.LICENSE, "LicenseShortName": "CC0",
            "Restrictions": "",
        }.items()},
    }]}


@pytest.mark.parametrize("field,value", [
    ("License", "cc-by-sa-4.0"), ("LicenseUrl", "https://example.org"),
    ("Restrictions", "personality rights"), ("LicenseShortName", "Public domain"),
])
def test_reject_missing_conflicting_or_restricted_licenses(field, value):
    page = fixture()
    assert stock.candidate(page, "ocean")
    page["imageinfo"][0]["extmetadata"][field]["value"] = value
    assert not stock.candidate(page, "ocean")
    del page["imageinfo"][0]["extmetadata"]["License"]
    assert not stock.candidate(page, "ocean")


def test_only_fixed_queries_and_verified_hosts(monkeypatch):
    page = fixture()
    assert not stock.candidate(page, "forest")
    page["imageinfo"][0]["url"] = "https://upload.wikimedia.org.example.org/other"
    assert not stock.candidate(page, "ocean")
    with pytest.raises(ValueError):
        stock.acquire("private phrase")
    calls = []
    monkeypatch.setattr(stock, "acquire", calls.append)
    cues = [TimedText(3, 6, "Private words about olas and the ocean")]
    assert stock.discover(cues, 0, [(0, 12)], []) == []
    assert calls == ["ocean"]
    local = dict(id="a"*64, tags="olas", duration=4)
    assert stock.discover(cues, 0, [(0, 12)], [local]) == []
    assert stock.discover(cues, 0, [(0, 2), (7, 15)], []) == []
    assert calls == ["ocean"]


def test_provider_failure_leaves_the_camera_visible(monkeypatch):
    def offline(topic):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(stock, "acquire", offline)
    assert stock.discover([TimedText(3, 6, "Ocean")], 0, [(0, 10)], None) == []
