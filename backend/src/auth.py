"""Built-in sign-in for the single admin: password + one-time code (TOTP), sessions held by the server.

Credentials come only from the environment (``ADMIN_USERNAME``, ``ADMIN_PASSWORD_HASH``, ``ADMIN_TOTP_SECRET``),
generated with ``python -m src.auth_setup``. Authentication is on when ``AUTH_REQUIRED=true`` or any of the three
is set; with none of them, every route stays open for local development and ``require_admin`` returns "dev-user".

A sign-in creates a row in ``auth_sessions`` keyed by the SHA-256 of a random cookie value; the value itself is
only ever sent as the ``__Host-ynab_session`` cookie (HttpOnly, Secure, SameSite=Strict, Path=/).
"""
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Dict, List, Optional
from urllib.parse import urlsplit

import pyotp
from argon2 import PasswordHasher, Type, extract_parameters
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from src.database import get_db
from src.models import AppSetting, AuthSession
from src.settings import save_value

logger = logging.getLogger(__name__)

COOKIE_NAME = "__Host-ynab_session"
IDLE_LIMIT = timedelta(days=7)
ABSOLUTE_LIMIT = timedelta(days=30)
TOUCH_INTERVAL = timedelta(minutes=5)       # last_seen_at is written at most this often
TOTP_INTERVAL = 30
CLIENT_WINDOW, CLIENT_MAX_FAILURES = 15 * 60, 5          # per client address, in memory
CODE_WINDOW, CODE_MAX_FAILURES, SUSPENSION = 3600, 5, 3600  # "password right, code wrong", from any address
LAST_STEP_KEY = "auth_last_totp_step"
CODE_FAILURES_KEY = "auth_code_failures"
SUSPENDED_UNTIL_KEY = "auth_suspended_until"
INVALID_CREDENTIALS = "Invalid username, password or code"
TOO_MANY_ATTEMPTS = "Too many attempts, try again later"
NOT_SIGNED_IN = "Not signed in"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
CONFIG_HELP = "Generate the values with: python -m src.auth_setup"

_BASE32 = re.compile(r"^[A-Z2-7]+=*$")
_BASE64_PART = re.compile(r"^[A-Za-z0-9+/]{11,}$")
_CODE = re.compile(r"^\d{6}$")
_hasher = PasswordHasher()


def _now() -> float:
    """The current time; tests freeze it."""
    return time.time()


def _utc(ts: float) -> datetime:
    """Naive UTC datetime, like the other models."""
    return datetime.fromtimestamp(ts, timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class AuthConfig:
    enabled: bool = False
    username: str = field(default="", repr=False)
    password_hash: str = field(default="", repr=False)
    totp_secret: str = field(default="", repr=False)
    problems: tuple = ()            # names the broken settings, never their values

    @property
    def fingerprint(self) -> str:
        """Changes whenever any credential changes; sessions created under another fingerprint are rejected."""
        material = "\0".join((self.username, self.password_hash, self.totp_secret))
        return hashlib.sha256(material.encode()).hexdigest()


def _is_argon2id(value: str) -> bool:
    parts = value.split("$")
    if len(parts) != 6 or not all(_BASE64_PART.match(part) for part in parts[4:]):
        return False
    try:
        return extract_parameters(value).type is Type.ID
    except (InvalidHashError, ValueError):
        return False


def _is_totp_secret(value: str) -> bool:
    if len(value.rstrip("=")) < 26 or not _BASE32.match(value):
        return False
    try:
        pyotp.TOTP(value).byte_secret()
    except (ValueError, TypeError):
        return False
    return True


def load_config(env=None) -> AuthConfig:
    env = os.environ if env is None else env
    username = env.get("ADMIN_USERNAME", "").strip()
    password_hash = env.get("ADMIN_PASSWORD_HASH", "").strip()
    totp_secret = env.get("ADMIN_TOTP_SECRET", "").strip().replace(" ", "").upper()
    required = env.get("AUTH_REQUIRED", "").strip().lower() == "true"
    if not (required or username or password_hash or totp_secret):
        return AuthConfig()
    problems = []
    if not username:
        problems.append("ADMIN_USERNAME is missing")
    if not password_hash:
        problems.append("ADMIN_PASSWORD_HASH is missing")
    elif not _is_argon2id(password_hash):
        problems.append("ADMIN_PASSWORD_HASH is not a valid Argon2id hash (if it contains $, check that the "
                        "hosting tool or .env loader kept it unchanged)")
    if not totp_secret:
        problems.append("ADMIN_TOTP_SECRET is missing")
    elif not _is_totp_secret(totp_secret):
        problems.append("ADMIN_TOTP_SECRET must be base32 text of at least 26 characters")
    return AuthConfig(True, username, password_hash, totp_secret, tuple(problems))


_config = load_config()


def current_config() -> AuthConfig:
    return _config


def validate_auth_config() -> None:
    """Refuse to start when authentication is enabled but a credential is missing or malformed."""
    if _config.problems:
        raise RuntimeError(
            "Authentication is enabled (AUTH_REQUIRED=true or an ADMIN_* variable is set) but cannot work: "
            + "; ".join(_config.problems) + ". " + CONFIG_HELP)


def configure(env=None) -> AuthConfig:
    """Reload the configuration from ``env`` (default: the process environment) and validate it."""
    global _config
    _config = load_config(env)
    reset_client_limits()
    validate_auth_config()
    return _config


# ---------------------------------------------------------------------------
# Attempt limits
# ---------------------------------------------------------------------------

_client_failures: Dict[str, List[float]] = {}
_login_lock = Lock()   # one sign-in at a time: keeps the replay guard and the counters consistent


def reset_client_limits() -> None:
    _client_failures.clear()


def _client_blocked(client: str, now: float) -> bool:
    recent = [t for t in _client_failures.get(client, []) if now - t < CLIENT_WINDOW]
    if recent:
        _client_failures[client] = recent
    else:
        _client_failures.pop(client, None)
    return len(recent) >= CLIENT_MAX_FAILURES


def _record_client_failure(client: str, now: float) -> None:
    if len(_client_failures) > 10_000:   # many addresses: drop the ones with nothing recent
        for key in [k for k, times in _client_failures.items() if not any(now - t < CLIENT_WINDOW for t in times)]:
            del _client_failures[key]
    _client_failures.setdefault(client, []).append(now)


def _stored(db: Session, key: str) -> str:
    row = db.get(AppSetting, key)
    return row.value if row else ""


def _suspended(db: Session, now: float) -> bool:
    try:
        return now < float(_stored(db, SUSPENDED_UNTIL_KEY) or 0)
    except ValueError:
        return False


def _record_code_failure(db: Session, now: float, client: str) -> None:
    """A correct password with a refused code: the password may be known to someone else."""
    try:
        times = [float(t) for t in json.loads(_stored(db, CODE_FAILURES_KEY) or "[]")]
    except (ValueError, TypeError):
        times = []
    times = [t for t in times if now - t < CODE_WINDOW] + [now]
    save_value(db, CODE_FAILURES_KEY, json.dumps(times))
    logger.warning("Sign-in refused: correct username and password but a wrong or reused one-time code "
                   "(client %s, %d in the last hour). If this was not you, generate new credentials.",
                   client, len(times))
    if len(times) >= CODE_MAX_FAILURES:
        save_value(db, SUSPENDED_UNTIL_KEY, repr(now + SUSPENSION))
        logger.warning("Sign-in suspended for one hour after %d wrong one-time codes with the correct password.",
                       len(times))
    db.commit()


# ---------------------------------------------------------------------------
# Credential check
# ---------------------------------------------------------------------------

def _password_matches(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def _accepted_step(secret: str, code: str, now: float, last_step: int) -> Optional[int]:
    """The newest time step (current one or one either side) whose code matches and is newer than the last
    accepted step, or None."""
    code = re.sub(r"\s", "", code)
    if not _CODE.match(code):
        return None
    totp = pyotp.TOTP(secret)
    current = int(now // TOTP_INTERVAL)
    for step in (current + 1, current, current - 1):
        if step > last_step and hmac.compare_digest(totp.generate_otp(step), code):
            return step
    return None


def _last_step(db: Session) -> int:
    try:
        return int(_stored(db, LAST_STEP_KEY) or 0)
    except ValueError:
        return 0


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------

def _session_id(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _start_session(db: Session, now: float, user_agent: str) -> str:
    current = _utc(now)
    db.query(AuthSession).filter(
        (AuthSession.expires_at <= current)
        | (AuthSession.last_seen_at <= current - IDLE_LIMIT)
        | (AuthSession.credential_fingerprint != _config.fingerprint)
    ).delete(synchronize_session=False)
    token = secrets.token_urlsafe(32)
    db.add(AuthSession(id=_session_id(token), created_at=current, last_seen_at=current,
                       expires_at=current + ABSOLUTE_LIMIT, credential_fingerprint=_config.fingerprint,
                       user_agent=(user_agent or "")[:200]))
    return token


def _valid_session(request: Request, db: Session) -> Optional[AuthSession]:
    token = request.cookies.get(COOKIE_NAME)
    if not token or len(token) > 128:
        return None
    row = db.get(AuthSession, _session_id(token))
    if row is None:
        return None
    current = _utc(_now())
    if (row.credential_fingerprint != _config.fingerprint or current >= row.expires_at
            or current - row.last_seen_at >= IDLE_LIMIT):
        db.delete(row)
        db.commit()
        return None
    if current - row.last_seen_at >= TOUCH_INTERVAL:
        row.last_seen_at = current
        db.commit()
    return row


def require_admin(request: Request, db: Session = Depends(get_db)) -> str:
    """The dependency every API route uses: 401 without a valid session when authentication is enabled."""
    if not _config.enabled:
        return "dev-user"
    if _valid_session(request, db) is None:
        raise HTTPException(status_code=401, detail=NOT_SIGNED_IN)
    return "admin"


def hide_when_auth_enabled() -> None:
    """The dependency of the API docs routes: with authentication enabled they answer 404, session or not,
    so the public app does not publish its route list (design D8)."""
    if _config.enabled:
        raise HTTPException(status_code=404)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(default="", max_length=256)
    password: str = Field(default="", max_length=1024)
    code: str = Field(default="", max_length=16)


@router.post("/login", status_code=204)
def login(req: LoginRequest, request: Request, db: Session = Depends(get_db)):
    if not _config.enabled:
        raise HTTPException(status_code=404, detail="Not Found")
    client = request.client.host if request.client else "unknown"
    with _login_lock:
        now = _now()
        if _suspended(db, now) or _client_blocked(client, now):
            raise HTTPException(status_code=429, detail=TOO_MANY_ATTEMPTS)
        username_ok = hmac.compare_digest(req.username.encode(), _config.username.encode())
        password_ok = _password_matches(_config.password_hash, req.password)   # runs even for a wrong username
        if not (username_ok and password_ok):
            _record_client_failure(client, now)
            raise HTTPException(status_code=401, detail=INVALID_CREDENTIALS)
        step = _accepted_step(_config.totp_secret, req.code, now, _last_step(db))
        if step is None:
            _record_client_failure(client, now)
            _record_code_failure(db, now, client)
            raise HTTPException(status_code=401, detail=INVALID_CREDENTIALS)
        save_value(db, LAST_STEP_KEY, str(step))
        token = _start_session(db, now, request.headers.get("user-agent", ""))
        db.commit()
        _client_failures.pop(client, None)
    response = Response(status_code=204)
    response.set_cookie(COOKIE_NAME, token, path="/", secure=True, httponly=True, samesite="strict")
    return response


@router.post("/logout", status_code=204)
def logout(request: Request, db: Session = Depends(get_db)):
    """Works without a valid session, so a stale tab can always sign out."""
    token = request.cookies.get(COOKIE_NAME)
    if _config.enabled and token and len(token) <= 128:
        db.query(AuthSession).filter(AuthSession.id == _session_id(token)).delete(synchronize_session=False)
        db.commit()
    response = Response(status_code=204)
    response.delete_cookie(COOKIE_NAME, path="/", secure=True, httponly=True, samesite="strict")
    return response


@router.get("/session")
def session_status(request: Request, db: Session = Depends(get_db)):
    """Never 401: tells the app whether to show the sign-in form. Disabled authentication counts as signed in."""
    if not _config.enabled:
        return {"auth_enabled": False, "authenticated": True}
    return {"auth_enabled": True, "authenticated": _valid_session(request, db) is not None}


# ---------------------------------------------------------------------------
# Origin check
# ---------------------------------------------------------------------------

def _origin_of(url: str) -> str:
    parts = urlsplit(url or "")
    if not (parts.scheme and parts.netloc):
        return ""
    return f"{parts.scheme}://{parts.netloc.rsplit('@', 1)[-1]}"


def _normalize_origin(origin: str) -> str:
    return origin.strip().rstrip("/").lower()


class OriginCheckMiddleware:
    """When authentication is enabled, refuse requests that can change data unless their ``Origin`` (or the
    origin of ``Referer``) is one of ``allowed_origins``. Backs up the SameSite cookie, sign-in included."""

    def __init__(self, app, allowed_origins):
        self.app = app
        self.allowed = {_normalize_origin(origin) for origin in allowed_origins if origin.strip()}

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] not in SAFE_METHODS and _config.enabled:
            headers = Headers(scope=scope)
            origin = headers.get("origin") or _origin_of(headers.get("referer", ""))
            if not origin or _normalize_origin(origin) not in self.allowed:
                response = JSONResponse({"detail": "Request refused: it does not come from an allowed origin"},
                                        status_code=403)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
