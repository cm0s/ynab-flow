"""Feature switches for receipts and AI: on/off reasons, no secrets in responses, app values over the environment."""
import json

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.models import AppSetting, Base
from src.settings import (STORED_EXTRACTION_MODEL, STORED_ITEMS_MODEL, STORED_KEY, STORED_MODEL, SettingsError, current,
                          encrypt_secret, encryption_status, features, load_settings, save_value)

MAILBOX_ENV = {
    "BRIDGE_MAILBOXES": "me, partner",
    "BRIDGE_ME_USER": "me@proton.me", "BRIDGE_ME_PASSWORD": "bridge-secret-1",
    "BRIDGE_PARTNER_USER": "partner@proton.me", "BRIDGE_PARTNER_PASSWORD": "bridge-secret-2",
}


def test_defaults_are_off_with_reasons():
    s = load_settings({})
    assert s.ai_model == "claude-sonnet-5-5" and s.ai_extraction_model == "claude-sonnet-5-5"
    assert s.ai_monthly_budget_usd == 10.0 and s.ai_max_concurrency == 4 and s.folders == ["INBOX"]
    f = features(s)
    assert not f["receipts"]["enabled"] and "BRIDGE_MAILBOXES" in f["receipts"]["reason"]
    assert not f["ai"]["enabled"] and "ANTHROPIC_API_KEY" in f["ai"]["reason"] and "Settings" in f["ai"]["reason"]


def test_configured_features_are_on_and_hide_secrets():
    env = {**MAILBOX_ENV, "ANTHROPIC_API_KEY": "sk-ant-secret", "AI_EXTRACTION_MODEL": "claude-haiku-5-5"}
    s = load_settings(env)
    f = features(s)
    assert f["receipts"]["enabled"] and f["receipts"]["mailboxes"] == ["me", "partner"]
    assert "not verified" in f["receipts"]["reason"]
    assert f["ai"]["enabled"] and f["ai"]["extraction_model"] == "claude-haiku-5-5"
    dumped = json.dumps(f) + repr(s)
    for secret in ("bridge-secret-1", "bridge-secret-2", "sk-ant-secret"):
        assert secret not in dumped


def test_incomplete_mailbox_names_the_missing_variables():
    f = features(load_settings({"BRIDGE_MAILBOXES": "me", "BRIDGE_ME_USER": "me@proton.me"}))
    assert not f["receipts"]["enabled"] and "BRIDGE_ME_USER/PASSWORD" in f["receipts"]["reason"]


def test_remote_bridge_requires_certificate(tmp_path):
    remote = {**MAILBOX_ENV, "BRIDGE_IMAP_HOST": "192.168.1.20"}
    f = features(load_settings(remote))
    assert not f["receipts"]["enabled"] and "BRIDGE_CERT_PATH" in f["receipts"]["reason"]
    cert = tmp_path / "bridge.pem"
    cert.write_text("cert")
    f = features(load_settings({**remote, "BRIDGE_CERT_PATH": str(cert)}))
    assert f["receipts"]["enabled"] and "verified" in f["receipts"]["reason"]


def test_invalid_numbers_are_reported():
    f = features(load_settings({"ANTHROPIC_API_KEY": "k", "AI_MONTHLY_BUDGET_USD": "lots"}))
    assert not f["ai"]["enabled"] and "AI_MONTHLY_BUDGET_USD" in f["ai"]["reason"]
    f = features(load_settings({"BRIDGE_MAILBOXES": "me", "BRIDGE_ME_USER": "u", "BRIDGE_ME_PASSWORD": "p",
                                "BRIDGE_FETCH_SINCE_DAYS": "-1"}))
    assert not f["receipts"]["enabled"] and "BRIDGE_FETCH_SINCE_DAYS" in f["receipts"]["reason"]


def test_features_endpoint_never_returns_credentials(env, monkeypatch):
    for key, value in {**MAILBOX_ENV, "ANTHROPIC_API_KEY": "sk-ant-secret"}.items():
        monkeypatch.setenv(key, value)
    response = env.client.get("/features")
    assert response.status_code == 200
    body = response.text
    assert response.json()["ai"]["enabled"] and response.json()["receipts"]["enabled"]
    for secret in ("bridge-secret-1", "bridge-secret-2", "sk-ant-secret", "me@proton.me"):
        assert secret not in body


# --- values set from the app take precedence over the environment ---

SECRET = Fernet.generate_key().decode()


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def test_precedence_app_over_env_over_default(db):
    env = {"SETTINGS_ENCRYPTION_KEY": SECRET, "ANTHROPIC_API_KEY": "sk-env", "AI_MODEL": "claude-opus-5-5"}
    s = current(db, env)
    assert (s.anthropic_api_key, s.key_source) == ("sk-env", "env")
    assert (s.ai_model, s.model_source) == ("claude-opus-5-5", "env")
    assert (s.ai_extraction_model, s.extraction_model_source) == ("claude-opus-5-5", "same")
    save_value(db, STORED_KEY, encrypt_secret("sk-app", env))
    save_value(db, STORED_MODEL, "claude-sonnet-5-5")
    db.commit()
    s = current(db, env)
    assert (s.anthropic_api_key, s.key_source) == ("sk-app", "app")
    assert (s.ai_model, s.model_source) == ("claude-sonnet-5-5", "app")
    s = current(db, {"SETTINGS_ENCRYPTION_KEY": SECRET})
    assert s.anthropic_api_key == "sk-app" and s.ai_model == "claude-sonnet-5-5"
    assert db.get(AppSetting, STORED_KEY).value != "sk-app"         # encrypted at rest


def test_nothing_set_uses_the_default_model(db):
    s = current(db, {})
    assert (s.ai_model, s.model_source) == ("claude-sonnet-5-5", "default")
    assert s.anthropic_api_key == "" and s.key_source == ""


def test_reading_model_follows_suggestions_until_set(db):
    save_value(db, STORED_MODEL, "claude-opus-5-5")
    db.commit()
    s = current(db, {})
    assert (s.ai_extraction_model, s.extraction_model_source) == ("claude-opus-5-5", "same")
    save_value(db, STORED_EXTRACTION_MODEL, "claude-haiku-5-5")
    db.commit()
    s = current(db, {})
    assert (s.ai_extraction_model, s.extraction_model_source) == ("claude-haiku-5-5", "app")
    assert s.ai_model == "claude-opus-5-5"
    save_value(db, STORED_EXTRACTION_MODEL, None)          # back to "same as suggestions"
    db.commit()
    assert current(db, {}).ai_extraction_model == "claude-opus-5-5"


def test_items_model_defaults_to_sonnet_independently_of_suggestions(db):
    save_value(db, STORED_MODEL, "claude-haiku-5-5")
    db.commit()
    s = current(db, {})
    assert (s.ai_items_model, s.items_model_source) == ("claude-sonnet-5-5", "default")
    assert s.ai_model == "claude-haiku-5-5"


def test_items_model_from_env_app_or_same_as_suggestions(db):
    env = {"AI_MODEL": "claude-haiku-5-5", "AI_ITEMS_MODEL": "claude-opus-5-5"}
    assert (current(db, env).ai_items_model, current(db, env).items_model_source) == ("claude-opus-5-5", "env")
    save_value(db, STORED_ITEMS_MODEL, "claude-haiku-5-5")
    db.commit()
    assert (current(db, env).ai_items_model, current(db, env).items_model_source) == ("claude-haiku-5-5", "app")
    save_value(db, STORED_ITEMS_MODEL, "same")
    db.commit()
    s = current(db, env)
    assert (s.ai_items_model, s.items_model_source) == ("claude-haiku-5-5", "app-same")   # follows AI_MODEL
    save_value(db, STORED_MODEL, "claude-opus-5-5")
    db.commit()
    assert current(db, env).ai_items_model == "claude-opus-5-5"
    save_value(db, STORED_ITEMS_MODEL, None)
    db.commit()
    assert current(db, {"AI_ITEMS_MODEL": "same"}).items_model_source == "env-same"


def test_saving_a_key_needs_a_valid_encryption_secret():
    assert not encryption_status({})["available"]
    with pytest.raises(SettingsError, match="SETTINGS_ENCRYPTION_KEY"):
        encrypt_secret("sk-app", {})
    with pytest.raises(SettingsError, match="not a valid key"):
        encrypt_secret("sk-app", {"SETTINGS_ENCRYPTION_KEY": "too-short"})
    assert encryption_status({"SETTINGS_ENCRYPTION_KEY": SECRET})["available"]


def test_undecryptable_key_is_ignored_and_reported(db):
    save_value(db, STORED_KEY, encrypt_secret("sk-app", {"SETTINGS_ENCRYPTION_KEY": SECRET}))
    db.commit()
    other = {"SETTINGS_ENCRYPTION_KEY": Fernet.generate_key().decode(), "ANTHROPIC_API_KEY": "sk-env"}
    s = current(db, other)
    assert s.key_state == "unreadable" and (s.anthropic_api_key, s.key_source) == ("sk-env", "env")
    assert features(s)["ai"]["enabled"]                     # the environment key still works
    s = current(db, {})                                       # secret removed altogether
    assert s.key_state == "unreadable" and s.anthropic_api_key == ""
    assert "Enter the key again in Settings" in features(s)["ai"]["reason"]
    assert "sk-app" not in repr(s)
