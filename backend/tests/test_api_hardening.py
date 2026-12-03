import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

os.environ.pop("ALLOWED_ORIGINS", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app  # noqa: E402

client = TestClient(app)


def test_debug_is_hidden_unless_the_token_matches(monkeypatch) -> None:
    assert client.get("/debug").status_code == 404
    monkeypatch.setenv("DEBUG_TOKEN", "s3cret-for-test")
    assert client.get("/debug", headers={"x-debug-token": "wrong"}).status_code == 404
    assert client.get("/debug", headers={"x-debug-token": "s3cret-for-test"}).status_code == 200


def test_unknown_origins_get_no_cors_grant_and_headers_are_set() -> None:
    pre = client.options("/api/runs", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in pre.headers
    ok = client.options("/api/runs", headers={"Origin": "http://localhost:3104", "Access-Control-Request-Method": "GET"})
    assert ok.headers["access-control-allow-origin"] == "http://localhost:3104"
    assert client.get("/health").headers["x-content-type-options"] == "nosniff"
