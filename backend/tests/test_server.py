"""Production entry point (src/server.py): the API under /api and the built frontend everywhere else."""
import pytest
from fastapi.testclient import TestClient

from src import auth
from src.server import create_app
from tests.test_auth import ENV, clock, code_at, database, PASSWORD  # noqa: F401  (fixtures)


@pytest.fixture()
def static_dir(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>YNAB Flow</title>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-abc123.js").write_text("console.log('app')")
    (tmp_path / "favicon.svg").write_text("<svg/>")
    return tmp_path


class RecordingApi:
    """A stand-in API that records what it receives."""

    def __init__(self):
        self.scopes, self.lifespan = [], []

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                message = await receive()
                self.lifespan.append(message["type"])
                if message["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                else:
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        self.scopes.append(scope)
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
        await send({"type": "http.response.body", "body": b"api"})


def test_api_paths_reach_the_api_with_the_prefix_as_root_path(static_dir):
    api = RecordingApi()
    client = TestClient(create_app(api, static_dir))
    for path in ("/api", "/api/health", "/api/plans/x/categories"):
        assert client.get(path).text == "api", path
    assert [s["root_path"] for s in api.scopes] == ["/api"] * 3
    assert [s["path"] for s in api.scopes] == ["/api", "/api/health", "/api/plans/x/categories"]
    assert client.get("/apix").text != "api"                       # only the /api segment, not a prefix of a name


def test_frontend_files_and_page_fallback(static_dir):
    client = TestClient(create_app(RecordingApi(), static_dir))
    start = client.get("/")
    assert start.status_code == 200 and "YNAB Flow" in start.text
    assert start.headers["cache-control"] == "no-cache"
    page = client.get("/some/page")
    assert page.status_code == 200 and "YNAB Flow" in page.text
    asset = client.get("/assets/index-abc123.js")
    assert asset.status_code == 200 and "console.log" in asset.text
    assert "immutable" in asset.headers["cache-control"]
    assert client.get("/favicon.svg").status_code == 200


def test_missing_file_is_404_not_the_start_page(static_dir):
    (static_dir / "404.html").write_text("<title>old 404 page</title>")   # never used, even if a build ships one
    client = TestClient(create_app(RecordingApi(), static_dir))
    assert "YNAB Flow" in client.get("/some/page").text
    missing = client.get("/assets/index-old999.js")
    assert missing.status_code == 404 and "YNAB Flow" not in missing.text
    assert client.post("/").status_code == 405                       # the frontend is read-only


def test_lifespan_events_reach_the_api(static_dir):
    api = RecordingApi()
    with TestClient(create_app(api, static_dir)):
        assert api.lifespan == ["lifespan.startup"]
    assert api.lifespan == ["lifespan.startup", "lifespan.shutdown"]


def test_real_api_health_through_the_prefix(static_dir, monkeypatch):
    from src.main import app
    monkeypatch.setenv("APP_REVISION", "abc123")
    client = TestClient(create_app(app, static_dir))
    assert client.get("/api/health").json() == {"status": "ok", "revision": "abc123"}
    assert client.get("/health").text.startswith("<!doctype html>")   # without the prefix it is a page path
    assert client.get("/api/openapi.json").json()["paths"]["/health"]  # docs open while sign-in is off


def test_session_cookie_set_through_the_prefix_opens_the_api(static_dir, database, clock, monkeypatch):
    from src.database import get_db
    from src.main import app, allowed_origins

    def override():
        db = database()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(auth, "_config", auth.load_config(ENV))
    app.dependency_overrides[get_db] = override
    try:
        client = TestClient(create_app(app, static_dir), base_url="https://testserver",
                            headers={"Origin": allowed_origins[0]})
        assert client.get("/api/plans").status_code == 401
        response = client.post("/api/auth/login",
                               json={"username": "admin", "password": PASSWORD, "code": code_at(auth._now())})
        assert response.status_code == 204
        assert "path=/" in response.headers["set-cookie"].lower()      # valid for the pages and the API alike
        assert client.get("/api/plans").status_code == 200
        assert client.get("/api/auth/session").json() == {"auth_enabled": True, "authenticated": True}
        assert client.get("/api/docs").status_code == 404
    finally:
        app.dependency_overrides.clear()
