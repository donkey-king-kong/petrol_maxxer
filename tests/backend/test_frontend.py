import os
import re

import pytest
from fastapi.testclient import TestClient

from backend.main import FreshFiles, app


@pytest.mark.parametrize("path", ["/", "/optimizer.js"])
def test_browsers_check_for_a_newer_page_on_every_load(path):
    client = TestClient(app)
    first = client.get(path)
    assert first.status_code == 200
    assert first.headers["Cache-Control"] == "no-cache"

    again = client.get(path, headers={"If-None-Match": first.headers["ETag"]})
    assert again.status_code == 304
    assert again.headers["Cache-Control"] == "no-cache"


def test_an_update_is_noticed_even_with_the_same_date_and_size(tmp_path):
    page = tmp_path / "index.html"
    client = TestClient(FreshFiles(directory=tmp_path, html=True))
    page.write_text("old")
    os.utime(page, (1540000000, 1540000000))
    old = client.get("/")
    page.write_text("new")
    os.utime(page, (1540000000, 1540000000))

    again = client.get("/", headers={"If-None-Match": old.headers["ETag"]})
    assert (again.status_code, again.text) == (200, "new")
    by_date = client.get("/", headers={"If-Modified-Since": "Sat, 20 Oct 2018 01:46:40 GMT"})
    assert by_date.status_code == 200


def test_every_icon_the_page_and_manifest_name_is_served():
    client = TestClient(app)
    page = client.get("/").text
    paths = re.findall(r'<link rel="(?:icon|apple-touch-icon|manifest)" href="([^"]+)"', page)
    assert len(paths) == 4
    paths += [icon["src"] for icon in client.get("/manifest.json").json()["icons"]]
    for path in paths:
        assert client.get(f"/{path}").status_code == 200, path
