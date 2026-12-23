"""Receipt (Proton Bridge) and AI settings, read from the environment (``backend/.env``).

The AI key and models can also be set from the app (``app_settings`` table); those
values take precedence over the environment, which stays the fallback. The stored
key is encrypted with ``SETTINGS_ENCRYPTION_KEY``.

Secrets (mailbox passwords, the Anthropic key) are kept out of ``repr`` and are
never returned by the API: ``features()`` reports only on/off and a reason.
"""

import ipaddress
import logging
import os
from dataclasses import dataclass, field
from typing import List, Optional

logger = logging.getLogger(__name__)

DEFAULT_AI_MODEL = "claude-sonnet-5-5"
STORED_KEY, STORED_MODEL, STORED_EXTRACTION_MODEL = "anthropic_api_key", "ai_model", "ai_extraction_model"
STORED_ITEMS_MODEL = "ai_items_model"
DEFAULT_ITEMS_MODEL = "claude-sonnet-5-5"   # item categorization is a judgment call; cost per receipt stays tiny
SAME_AS_SUGGESTIONS = "same"                # stored or env value: use the suggestions model
NO_KEY_REASON = "AI is off: add an API key in Settings, or set ANTHROPIC_API_KEY in the server's environment."
UNREADABLE_KEY_REASON = ("AI is off: the API key saved in Settings can no longer be read (SETTINGS_ENCRYPTION_KEY "
                         "changed or is missing). Enter the key again in Settings.")


@dataclass
class MailboxConfig:
    label: str
    user: str = field(default="", repr=False)
    password: str = field(default="", repr=False)

    @property
    def complete(self) -> bool:
        return bool(self.user and self.password)


@dataclass
class Settings:
    bridge_host: str = "127.0.0.1"
    bridge_port: int = 1143
    bridge_cert_path: str = ""
    mailboxes: List[MailboxConfig] = field(default_factory=list)
    folders: List[str] = field(default_factory=lambda: ["INBOX"])
    fetch_since_days: int = 60                       # only messages that arrived this recently; 0 = no limit
    anthropic_api_key: str = field(default="", repr=False)
    ai_model: str = DEFAULT_AI_MODEL
    ai_extraction_model: str = DEFAULT_AI_MODEL
    ai_items_model: str = DEFAULT_ITEMS_MODEL
    ai_monthly_budget_usd: float = 10.0
    ai_max_concurrency: int = 4
    key_source: str = ""                    # app | env | "" (no key)
    key_state: str = ""                     # unreadable: a key stored in the app could not be decrypted
    model_source: str = "default"           # app | env | default
    extraction_model_source: str = "same"   # app | env | same (as the suggestions model)
    items_model_source: str = "default"     # app | env | default; "same" is reported as app-same or env-same
    errors: List[str] = field(default_factory=list)  # invalid values, reported by features()

    @property
    def bridge_is_loopback(self) -> bool:
        host = self.bridge_host.strip().lower()
        if host == "localhost":
            return True
        try:
            return ipaddress.ip_address(host).is_loopback
        except ValueError:
            return False


def _split(value: str) -> List[str]:
    return [part.strip() for part in (value or "").split(",") if part.strip()]


def _number(env, name: str, default, cast, errors: List[str], minimum=None):
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = cast(raw)
    except ValueError:
        errors.append(f"{name} must be a number.")
        return default
    if minimum is not None and value < minimum:
        errors.append(f"{name} must be at least {minimum}.")
        return default
    return value


def _pick(app_value: Optional[str], env_value: Optional[str]):
    """The app value if set, else the environment value: (value, source) or ("", "")."""
    app_value, env_value = (app_value or "").strip(), (env_value or "").strip()
    if app_value:
        return app_value, "app"
    return (env_value, "env") if env_value else ("", "")


def load_settings(env: Optional[dict] = None, stored: Optional[dict] = None) -> Settings:
    """Read settings at call time so a changed ``.env`` (or a test) takes effect without import tricks.

    ``stored`` holds values set from the app (key already decrypted); they take precedence over ``env``.
    """
    env = os.environ if env is None else env
    stored = stored or {}
    errors: List[str] = []
    mailboxes = []
    for label in _split(env.get("BRIDGE_MAILBOXES", "")):
        key = env_key(label)
        mailboxes.append(MailboxConfig(
            label=label,
            user=env.get(f"BRIDGE_{key}_USER", "").strip(),
            password=env.get(f"BRIDGE_{key}_PASSWORD", ""),
        ))
    api_key, key_source = _pick(stored.get(STORED_KEY), env.get("ANTHROPIC_API_KEY"))
    ai_model, model_source = _pick(stored.get(STORED_MODEL), env.get("AI_MODEL"))
    ai_model, model_source = (ai_model, model_source) if ai_model else (DEFAULT_AI_MODEL, "default")
    extraction_model, extraction_source = _pick(stored.get(STORED_EXTRACTION_MODEL), env.get("AI_EXTRACTION_MODEL"))
    extraction_model, extraction_source = (extraction_model, extraction_source) if extraction_model else (ai_model, "same")
    items_model, items_source = _pick(stored.get(STORED_ITEMS_MODEL), env.get("AI_ITEMS_MODEL"))
    if not items_model:
        items_model, items_source = DEFAULT_ITEMS_MODEL, "default"
    elif items_model == SAME_AS_SUGGESTIONS:
        items_model, items_source = ai_model, f"{items_source}-same"
    return Settings(
        bridge_host=env.get("BRIDGE_IMAP_HOST", "").strip() or "127.0.0.1",
        bridge_port=_number(env, "BRIDGE_IMAP_PORT", 1143, int, errors, minimum=1),
        bridge_cert_path=env.get("BRIDGE_CERT_PATH", "").strip(),
        mailboxes=mailboxes,
        folders=_split(env.get("BRIDGE_FOLDERS", "")) or ["INBOX"],
        fetch_since_days=_number(env, "BRIDGE_FETCH_SINCE_DAYS", 60, int, errors, minimum=0),
        anthropic_api_key=api_key,
        ai_model=ai_model,
        ai_extraction_model=extraction_model,
        ai_items_model=items_model,
        ai_monthly_budget_usd=_number(env, "AI_MONTHLY_BUDGET_USD", 10.0, float, errors, minimum=0),
        ai_max_concurrency=_number(env, "AI_MAX_CONCURRENCY", 4, int, errors, minimum=1),
        key_source=key_source,
        model_source=model_source,
        extraction_model_source=extraction_source,
        items_model_source=items_source,
        errors=errors,
    )


# ---------------------------------------------------------------------------
# Values set from the app (encrypted key, models)
# ---------------------------------------------------------------------------

class SettingsError(Exception):
    """A setting cannot be saved; the message says why in plain terms."""


def _fernet(env: Optional[dict] = None):
    """The cipher for stored secrets, or None with the reason when ``SETTINGS_ENCRYPTION_KEY`` is missing or invalid."""
    from cryptography.fernet import Fernet
    env = os.environ if env is None else env
    secret = env.get("SETTINGS_ENCRYPTION_KEY", "").strip()
    if not secret:
        return None, ("The API key cannot be saved: set SETTINGS_ENCRYPTION_KEY on the server first "
                      "(see backend/.env.example).")
    try:
        return Fernet(secret.encode()), ""
    except (ValueError, TypeError):
        return None, ("The API key cannot be saved: SETTINGS_ENCRYPTION_KEY is not a valid key "
                      "(see backend/.env.example).")


def encryption_status(env: Optional[dict] = None) -> dict:
    cipher, reason = _fernet(env)
    return {"available": cipher is not None, "reason": reason}


def encrypt_secret(value: str, env: Optional[dict] = None) -> str:
    cipher, reason = _fernet(env)
    if cipher is None:
        raise SettingsError(reason)
    return cipher.encrypt(value.encode()).decode()


def decrypt_secret(token: str, env: Optional[dict] = None) -> Optional[str]:
    """The stored secret, or None when it cannot be decrypted (missing or changed encryption key)."""
    from cryptography.fernet import InvalidToken
    cipher, _ = _fernet(env)
    if cipher is None:
        return None
    try:
        return cipher.decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return None


def stored_values(db) -> dict:
    from src.models import AppSetting
    return {row.key: row.value for row in db.query(AppSetting).all()}


def save_value(db, key: str, value: Optional[str]) -> None:
    """Store a value set from the app; an empty value removes it so the environment applies again. Caller commits."""
    from src.models import AppSetting
    row = db.get(AppSetting, key)
    if not value:
        if row is not None:
            db.delete(row)
        return
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


def current(db, env: Optional[dict] = None) -> Settings:
    """Effective settings: values set from the app over the environment over the defaults."""
    stored = stored_values(db)
    unreadable = False
    if stored.get(STORED_KEY):
        key = decrypt_secret(stored[STORED_KEY], env)
        if key is None:
            logger.warning("The AI key stored in the app cannot be decrypted; it is ignored.")
            unreadable = True
        stored[STORED_KEY] = key or ""
    s = load_settings(env, stored)
    if unreadable:
        s.key_state = "unreadable"
    return s


def env_key(label: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in label).upper()


def receipts_feature(s: Settings) -> dict:
    if not s.mailboxes:
        return {"enabled": False, "reason": "No mailbox configured. Set BRIDGE_MAILBOXES and the per-mailbox "
                                            "BRIDGE_<LABEL>_USER / BRIDGE_<LABEL>_PASSWORD in the server's environment."}
    incomplete = [m.label for m in s.mailboxes if not m.complete]
    if incomplete:
        names = ", ".join(f"BRIDGE_{env_key(label)}_USER/PASSWORD" for label in incomplete)
        return {"enabled": False, "reason": f"Missing credentials for mailbox {', '.join(incomplete)} ({names})."}
    bridge_errors = [e for e in s.errors if e.startswith("BRIDGE_")]
    if bridge_errors:
        return {"enabled": False, "reason": " ".join(bridge_errors)}
    if s.bridge_cert_path:
        if not os.path.isfile(s.bridge_cert_path):
            return {"enabled": False, "reason": "BRIDGE_CERT_PATH does not point to a readable certificate file."}
        tls = "Bridge certificate verified against BRIDGE_CERT_PATH."
    elif s.bridge_is_loopback:
        tls = "Bridge certificate not verified (allowed only because Bridge runs on the same machine as the app)."
    else:
        return {"enabled": False, "reason": "Bridge runs on another machine: set BRIDGE_CERT_PATH so its "
                                            "certificate can be verified."}
    window = (f"Only messages from the last {s.fetch_since_days} days are read." if s.fetch_since_days
              else "All messages are read (BRIDGE_FETCH_SINCE_DAYS=0).")
    return {"enabled": True, "reason": f"{len(s.mailboxes)} mailbox(es) configured. {window} {tls}",
            "mailboxes": [m.label for m in s.mailboxes], "folders": s.folders,
            "fetch_since_days": s.fetch_since_days}


def ai_feature(s: Settings) -> dict:
    if not s.anthropic_api_key:
        return {"enabled": False, "reason": UNREADABLE_KEY_REASON if s.key_state == "unreadable" else NO_KEY_REASON}
    ai_errors = [e for e in s.errors if e.startswith("AI_")]
    if ai_errors:
        return {"enabled": False, "reason": " ".join(ai_errors)}
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return {"enabled": False, "reason": "The anthropic package is not installed (pip install -r requirements.txt)."}
    return {"enabled": True, "reason": "AI suggestions are available on request.", "model": s.ai_model,
            "extraction_model": s.ai_extraction_model, "items_model": s.ai_items_model, "monthly_budget_usd": s.ai_monthly_budget_usd}


def features(s: Optional[Settings] = None) -> dict:
    s = s or load_settings()
    return {"receipts": receipts_feature(s), "ai": ai_feature(s)}
