"""Built-in admin sign-in (src/auth.py): configuration, credential check, sessions, limits and origin check.

Everything stays local: a low-cost Argon2 hash, TOTP codes computed for a frozen clock, an in-memory database.
"""
import hashlib
import logging
import re

import pyotp
import pytest
from argon2 import PasswordHasher, Type
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from src import auth
from src.models import AppSetting, AuthSession, Base

PASSWORD = "correct horse battery staple"
SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
FAST = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)   # verification reads the cost from the hash
HASH = FAST.hash(PASSWORD)
ENV = {"ADMIN_USERNAME": "admin", "ADMIN_PASSWORD_HASH": HASH, "ADMIN_TOTP_SECRET": SECRET}
COOKIE = auth.COOKIE_NAME
T0 = 1_800_000_010.0          # 10 seconds into a 30-second step
DAY = 86_400
OPEN_ROUTES = {("GET", "/health"), ("POST", "/auth/login"), ("POST", "/auth/logout"), ("GET", "/auth/session")}
DOCS_ROUTES = {("GET", "/docs"), ("GET", "/redoc"), ("GET", "/openapi.json")}   # 404 when authentication is on


def code_at(t, offset=0):
    return pyotp.TOTP(SECRET).generate_otp(int(t // 30) + offset)


def wrong_code(t):
    valid = {code_at(t, offset) for offset in (-1, 0, 1)}
    return next(code for code in ("000000", "111111", "222222", "333333") if code not in valid)


@pytest.fixture()
def clock(monkeypatch):
    class Clock:
        now = T0

        def advance(self, seconds):
            self.now += seconds

    frozen = Clock()
    monkeypatch.setattr(auth, "_now", lambda: frozen.now)
    return frozen


@pytest.fixture()
def database():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False)
    engine.dispose()


@pytest.fixture()
def api(database, clock, monkeypatch):
    """Factory for HTTPS clients with authentication enabled; each client is a separate browser."""
    from src.main import app, allowed_origins
    from src.database import get_db

    def override():
        db = database()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.delenv("YNAB_API_KEY", raising=False)   # a route doing work before the session check would fail
    monkeypatch.setattr(auth, "_config", auth.load_config(ENV))
    app.dependency_overrides[get_db] = override

    def make(address="203.0.113.1", origin=allowed_origins[0]):
        return TestClient(app, base_url="https://testserver", client=(address, 50000),
                          headers={"Origin": origin} if origin else {})

    yield make
    app.dependency_overrides.clear()


def sign_in(client, code=None, username="admin", password=PASSWORD):
    if code is None:
        code = code_at(auth._now())
    return client.post("/auth/login", json={"username": username, "password": password, "code": code})


def count(database, model):
    db = database()
    try:
        return db.query(model).count()
    finally:
        db.close()


def stored(database, key):
    db = database()
    try:
        row = db.get(AppSetting, key)
        return row.value if row else None
    finally:
        db.close()


# --- configuration (design D7) ---

def test_disabled_when_nothing_is_set():
    config = auth.load_config({})
    assert not config.enabled and not config.problems


def test_complete_configuration_enables_authentication():
    config = auth.configure(ENV)
    assert config.enabled and not config.problems
    assert PASSWORD not in repr(config) and HASH not in repr(config) and SECRET not in repr(config)


@pytest.mark.parametrize("env,missing", [
    ({"ADMIN_USERNAME": "admin"}, ["ADMIN_PASSWORD_HASH", "ADMIN_TOTP_SECRET"]),
    ({"ADMIN_TOTP_SECRET": SECRET}, ["ADMIN_USERNAME", "ADMIN_PASSWORD_HASH"]),
    ({"ADMIN_USERNAME": "admin", "ADMIN_PASSWORD_HASH": HASH}, ["ADMIN_TOTP_SECRET"]),
    ({"AUTH_REQUIRED": "true"}, ["ADMIN_USERNAME", "ADMIN_PASSWORD_HASH", "ADMIN_TOTP_SECRET"]),
])
def test_one_setting_enables_authentication_and_startup_names_the_missing_ones(env, missing):
    assert auth.load_config(env).enabled
    with pytest.raises(RuntimeError) as error:
        auth.configure(env)
    for name in missing:
        assert f"{name} is missing" in str(error.value)


MANGLED = re.sub(r"\$[a-z]+", "", HASH)   # what "$name" interpolation does to "$argon2id$v=19$m=…"
ARGON2I = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1, type=Type.I).hash(PASSWORD)


@pytest.mark.parametrize("name,value", [
    ("ADMIN_USERNAME", "   "),
    ("ADMIN_PASSWORD_HASH", "not-a-hash"),
    ("ADMIN_PASSWORD_HASH", MANGLED),
    ("ADMIN_PASSWORD_HASH", HASH.rsplit("$", 1)[0]),     # hash part cut off
    ("ADMIN_PASSWORD_HASH", ARGON2I),                     # Argon2i, not Argon2id
    ("ADMIN_TOTP_SECRET", "JBSWY3DPEHPK3PXP"),            # 16 characters: too short
    ("ADMIN_TOTP_SECRET", "not base32 at all, sorry!!!"),
    ("ADMIN_TOTP_SECRET", SECRET[:27]),                    # not a valid base32 length
])
def test_malformed_setting_fails_startup_naming_it_without_its_value(name, value):
    with pytest.raises(RuntimeError) as error:
        auth.configure({**ENV, name: value})
    message = str(error.value)
    assert name in message
    if value.strip():
        assert value.strip() not in message and value.strip().upper() not in message


# --- credential check (design D2, D4) ---

def test_correct_username_password_and_code_sign_in(api):
    assert sign_in(api()).status_code == 204


@pytest.mark.parametrize("field", ["username", "password", "code"])
def test_any_wrong_part_gives_the_same_error(api, field):
    wrong = {"username": {"username": "root"}, "password": {"password": "Tr0ub4dor&3"},
             "code": {"code": wrong_code(T0)}}[field]
    response = sign_in(api(), **wrong)
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid username, password or code"}
    assert "set-cookie" not in response.headers


def test_password_is_checked_even_when_the_username_is_wrong(api, monkeypatch):
    calls = []
    real = auth._password_matches
    monkeypatch.setattr(auth, "_password_matches", lambda h, p: calls.append(p) or real(h, p))
    sign_in(api(), username="root")
    assert calls == [PASSWORD]


def test_code_of_the_previous_step_is_accepted(api):
    assert sign_in(api(), code=code_at(T0, -1)).status_code == 204


def test_code_two_steps_old_is_refused(api):
    assert sign_in(api(), code=code_at(T0, -2)).status_code == 401


def test_a_code_works_only_once(api, clock):
    code = code_at(T0)
    assert sign_in(api(), code=code).status_code == 204
    assert sign_in(api(), code=code).status_code == 401
    assert sign_in(api(), code=code_at(T0, -1)).status_code == 401    # earlier steps are refused too
    clock.advance(30)
    assert sign_in(api(), code=code_at(clock.now)).status_code == 204


def test_used_code_stays_refused_after_a_restart(api, database):
    code = code_at(T0)
    assert sign_in(api(), code=code).status_code == 204
    auth.reset_client_limits()   # a restart loses the in-memory state; the replay guard lives in the database
    assert sign_in(api("198.51.100.7"), code=code).status_code == 401
    assert stored(database, auth.LAST_STEP_KEY) == str(int(T0 // 30))


# --- sessions (design D3) ---

def test_sign_in_sets_a_protected_cookie_and_stores_only_its_hash(api, database):
    response = sign_in(api())
    header = response.headers["set-cookie"]
    attributes = {part.strip().lower() for part in header.split(";")}
    assert header.startswith(f"{COOKIE}=")
    assert {"httponly", "secure", "samesite=strict", "path=/"} <= attributes
    assert not any(a.startswith(("domain", "max-age", "expires")) for a in attributes)
    assert response.content == b""
    token = response.cookies[COOKIE]
    db = database()
    row = db.query(AuthSession).one()
    assert row.id == hashlib.sha256(token.encode()).hexdigest() != token
    everything_stored = [str(getattr(row, c.name)) for c in AuthSession.__table__.columns]
    everything_stored += [s.value for s in db.query(AppSetting)]
    db.close()
    assert not any(token in value or PASSWORD in value for value in everything_stored)


def test_session_opens_protected_routes(api):
    client = api()
    assert client.get("/plans").status_code == 401
    sign_in(client)
    assert client.get("/plans").json() == []


def test_idle_session_expires_after_seven_days(api, clock):
    client = api()
    sign_in(client)
    clock.advance(7 * DAY - 60)
    assert client.get("/plans").status_code == 200     # use resets the idle limit
    clock.advance(7 * DAY + 1)
    assert client.get("/plans").status_code == 401


def test_session_ends_thirty_days_after_sign_in_even_when_used(api, clock, database):
    client = api()
    sign_in(client)
    for _ in range(4):
        clock.advance(6 * DAY)
        assert client.get("/plans").status_code == 200
    clock.advance(5 * DAY)
    assert client.get("/plans").status_code == 200      # day 29
    clock.advance(DAY + 1)
    assert client.get("/plans").status_code == 401      # day 30
    assert count(database, AuthSession) == 0


def test_last_seen_is_written_at_most_every_five_minutes(api, clock, database):
    client = api()
    sign_in(client)

    def last_seen():
        db = database()
        try:
            return db.query(AuthSession).one().last_seen_at
        finally:
            db.close()

    first = last_seen()
    clock.advance(60)
    client.get("/plans")
    assert last_seen() == first
    clock.advance(5 * 60)
    client.get("/plans")
    assert last_seen() > first


def test_changing_the_password_hash_ends_every_session(api, database, monkeypatch):
    client = api()
    sign_in(client)
    monkeypatch.setattr(auth, "_config", auth.load_config({**ENV, "ADMIN_PASSWORD_HASH": FAST.hash("new password")}))
    assert client.get("/plans").status_code == 401
    assert count(database, AuthSession) == 0


def test_expired_sessions_are_purged_at_sign_in(api, clock, database):
    sign_in(api())
    clock.advance(8 * DAY)
    sign_in(api())
    assert count(database, AuthSession) == 1


# --- routes (design D8) ---

def test_sign_out_deletes_the_session_and_clears_the_cookie(api, database):
    client = api()
    token = sign_in(client).cookies[COOKIE]
    response = client.post("/auth/logout")
    assert response.status_code == 204
    header = response.headers["set-cookie"].lower()
    assert header.startswith(f"{COOKIE.lower()}=") and "max-age=0" in header and "secure" in header
    assert count(database, AuthSession) == 0
    assert api().get("/plans", headers={"Cookie": f"{COOKIE}={token}"}).status_code == 401


def test_sign_out_without_a_session_still_clears_the_cookie(api):
    response = api().post("/auth/logout")
    assert response.status_code == 204 and "max-age=0" in response.headers["set-cookie"].lower()


def test_session_status_signed_out_and_signed_in(api):
    client = api()
    assert client.get("/auth/session").json() == {"auth_enabled": True, "authenticated": False}
    sign_in(client)
    assert client.get("/auth/session").json() == {"auth_enabled": True, "authenticated": True}


def test_local_development_without_authentication():
    from src.main import app
    client = TestClient(app, base_url="https://testserver")
    assert client.get("/auth/session").json() == {"auth_enabled": False, "authenticated": True}
    assert client.post("/auth/login", json={"username": "admin", "password": "x", "code": "123456"}).status_code == 404
    assert client.post("/normalize", json={"memo": "COOP 1234 BERN"}).status_code == 200   # no session, no Origin


def test_every_api_route_requires_a_session(api):
    """Walks the real routing table: nothing but the open routes may answer without a session."""
    from src.main import app
    client = api()
    checked = 0
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        path = re.sub(r"\{[^}]+\}", "x", route.path)
        for method in sorted(route.methods):
            if (method, route.path) in OPEN_ROUTES:
                continue
            response = client.request(method, path)
            expected = 404 if (method, route.path) in DOCS_ROUTES else 401
            assert response.status_code == expected, f"{method} {route.path} answered {response.status_code}"
            checked += 1
    assert checked >= 62


def test_access_is_decided_by_one_dependency_and_no_route_sets_credentials():
    from src.main import app
    routes = [route for route in app.routes if isinstance(route, APIRoute)]
    docs_paths = {path for _, path in DOCS_ROUTES}
    for route in routes:
        guard = auth.hide_when_auth_enabled if route.path in docs_paths else auth.require_admin
        if route.path != "/health" and not route.path.startswith("/auth/"):
            assert any(dep.call is guard for dep in route.dependant.dependencies), route.path
    assert docs_paths <= {route.path for route in routes}
    auth_routes = {(method, r.path) for r in routes if r.path.startswith("/auth") for method in r.methods}
    assert auth_routes == OPEN_ROUTES - {("GET", "/health")}    # no sign-up, setup or password change


def test_api_docs_are_hidden_when_authentication_is_on(api):
    client = api()
    for _, path in DOCS_ROUTES:
        assert client.get(path).status_code == 404, path
    assert sign_in(client).status_code == 204
    for _, path in DOCS_ROUTES:
        assert client.get(path).status_code == 404, f"{path} shown to a signed-in session"


def test_api_docs_are_served_in_local_development():
    from src.main import app
    client = TestClient(app)
    schema = client.get("/openapi.json")
    assert schema.status_code == 200
    paths = schema.json()["paths"]
    assert "/plans" in paths and "/auth/login" in paths
    assert not {"/docs", "/redoc", "/openapi.json"} & set(paths)      # the docs do not list themselves
    for path in ("/docs", "/redoc"):
        page = client.get(path)
        assert page.status_code == 200 and "/openapi.json" in page.text, path


# --- limits (design D4, D5) ---

def test_five_failures_from_one_address_block_it_for_fifteen_minutes(api, clock):
    attacker = api("198.51.100.66")
    for _ in range(5):
        assert sign_in(attacker, password="guess").status_code == 401
    response = sign_in(attacker)                                  # correct credentials
    assert response.status_code == 429
    assert response.json() == {"detail": "Too many attempts, try again later"}
    assert sign_in(api("203.0.113.9")).status_code == 204        # another address is unaffected
    clock.advance(15 * 60)
    assert sign_in(attacker).status_code == 204


def test_wrong_codes_with_the_right_password_suspend_every_sign_in_for_an_hour(api, clock, caplog):
    caplog.set_level(logging.WARNING, logger="src.auth")
    codes = []
    for n in range(5):
        codes.append(wrong_code(clock.now))
        assert sign_in(api(f"198.51.100.{n + 1}"), code=codes[-1]).status_code == 401
        clock.advance(60)
    fifth = clock.now - 60
    assert sign_in(api("203.0.113.9")).status_code == 429        # fully correct, from a new address
    auth.reset_client_limits()                                     # a restart does not lift the suspension
    clock.now = fifth + 59 * 60
    assert sign_in(api("203.0.113.10")).status_code == 429       # 59 minutes after the 5th wrong code
    clock.now = fifth + 61 * 60
    assert sign_in(api("203.0.113.11")).status_code == 204       # the hour has passed
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING and r.name == "src.auth"]
    assert sum("wrong or reused one-time code" in w for w in warnings) == 5
    assert any("suspended" in w for w in warnings)
    assert not any(PASSWORD in w or any(code in w for code in codes) for w in warnings)


def test_wrong_password_does_not_count_toward_the_suspension(api, database):
    for n in range(6):
        sign_in(api(f"198.51.100.{n + 1}"), password="guess")
    assert stored(database, auth.CODE_FAILURES_KEY) is None
    assert sign_in(api("203.0.113.9")).status_code == 204


# --- origin check (design D6) ---

def test_sign_in_from_another_site_is_refused_and_changes_nothing(api, database):
    response = sign_in(api(origin="https://evil.example"))
    assert response.status_code == 403
    assert count(database, AuthSession) == 0 and stored(database, auth.LAST_STEP_KEY) is None


def test_post_from_another_site_with_a_valid_session_is_refused(api, database):
    client = api()
    token = sign_in(client).cookies[COOKIE]
    evil = api(origin="https://evil.example")
    response = evil.post("/auth/logout", headers={"Cookie": f"{COOKIE}={token}"})
    assert response.status_code == 403
    assert count(database, AuthSession) == 1                      # the session survived
    assert client.post("/auth/logout").status_code == 204         # the app's own origin works


def test_post_without_origin_or_referer_is_refused_and_referer_is_a_fallback(api):
    from src.main import allowed_origins
    bare = api(origin=None)
    assert bare.post("/auth/login", json={}).status_code == 403
    assert bare.post("/auth/logout", headers={"Referer": f"{allowed_origins[0]}/settings"}).status_code == 204
    assert bare.post("/auth/logout", headers={"Referer": "https://evil.example/page"}).status_code == 403


def test_get_requests_need_no_origin(api):
    assert api(origin=None).get("/auth/session").status_code == 200
