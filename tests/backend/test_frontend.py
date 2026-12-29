import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.mark.parametrize("path", ["/", "/optimizer.js"])
def test_browsers_check_for_a_newer_page_on_every_load(path):
    client = TestClient(app)
    first = client.get(path)
    assert first.status_code == 200
    assert first.headers["Cache-Control"] == "no-cache"

    again = client.get(path, headers={"If-None-Match": first.headers["ETag"]})
    assert again.status_code == 304
    assert again.headers["Cache-Control"] == "no-cache"
