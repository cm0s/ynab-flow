"""AI key and models set from the app: checked, encrypted, never returned, and used by the next request."""
from datetime import datetime

import pytest
from cryptography.fernet import Fernet

from src import settings
from src.ai.client import AIError, AIMisconfigured, TokenUsage, cost_usd
from src.main import app
from src.models import AIUsage, AppSetting, Receipt

KEY = "sk-ant-api03-secret-value-a3F9"


@pytest.fixture()
def checker(monkeypatch):
    """A fake Anthropic check: records what was checked; set ``outcome`` to an exception to fail."""
    monkeypatch.setenv("SETTINGS_ENCRYPTION_KEY", Fernet.generate_key().decode())

    class Checker:
        def __init__(self):
            self.calls, self.outcome = [], None

        def __call__(self, api_key, model):
            self.calls.append((api_key, model))
            if self.outcome:
                raise self.outcome
    fake = Checker()
    app.state.ai_key_checker = fake
    app.state.ai_transport = None
    yield fake
    app.state.ai_key_checker = None


def test_valid_key_is_stored_encrypted_and_used(env, checker):
    assert env.client.get("/features").json()["ai"]["enabled"] is False
    body = env.client.put("/settings/ai/key", json={"api_key": f"  {KEY} "}).json()
    assert body["key"] == {"set": True, "last4": "a3F9", "source": "app", "state": ""}
    assert checker.calls == [(KEY, "claude-sonnet-5-5")]
    stored = env.db.get(AppSetting, settings.STORED_KEY).value
    assert stored and KEY not in stored
    assert settings.current(env.db).anthropic_api_key == KEY          # the next AI request uses it
    assert env.client.get("/features").json()["ai"]["enabled"] is True
    for path in ("/settings/ai", "/features", "/ai/usage"):
        assert KEY not in env.client.get(path).text


def test_rejected_or_unchecked_key_is_not_stored(env, checker):
    checker.outcome = AIMisconfigured("Anthropic rejected the API key.")
    response = env.client.put("/settings/ai/key", json={"api_key": KEY})
    assert response.status_code == 422 and response.json()["detail"] == "Anthropic rejected the API key."
    checker.outcome = AIError("Could not reach the AI service to check this. Try again.")
    response = env.client.put("/settings/ai/key", json={"api_key": KEY})
    assert response.status_code == 503 and "try again" in response.json()["detail"].lower()
    assert env.db.query(AppSetting).count() == 0 and KEY not in response.text


def test_key_needs_the_encryption_secret_but_models_do_not(env, checker, monkeypatch):
    monkeypatch.delenv("SETTINGS_ENCRYPTION_KEY")
    response = env.client.put("/settings/ai/key", json={"api_key": KEY})
    assert response.status_code == 409 and "SETTINGS_ENCRYPTION_KEY" in response.json()["detail"]
    assert checker.calls == []
    body = env.client.put("/settings/ai/models", json={"ai_model": "claude-opus-5-5"}).json()
    assert body["ai_model"] == "claude-opus-5-5" and body["encryption"]["available"] is False


def test_removing_the_stored_key_falls_back_to_env(env, checker, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-env-key-WXYZ")
    env.client.put("/settings/ai/key", json={"api_key": KEY})
    assert env.client.get("/settings/ai").json()["key"]["source"] == "app"
    body = env.client.delete("/settings/ai/key").json()
    assert body["key"] == {"set": True, "last4": "WXYZ", "source": "env", "state": ""}
    assert body["feature"]["enabled"] is True


def test_models_known_are_accepted_without_a_check_unknown_are_checked(env, checker):
    env.client.put("/settings/ai/key", json={"api_key": KEY})
    checker.calls.clear()
    body = env.client.put("/settings/ai/models", json={"ai_model": "claude-opus-5-5",
                                                       "ai_extraction_model": "claude-haiku-5-5"}).json()
    assert checker.calls == []
    assert (body["ai_model"], body["model_source"]) == ("claude-opus-5-5", "app")
    assert (body["ai_extraction_model"], body["extraction_model_source"]) == ("claude-haiku-5-5", "app")
    checker.outcome = AIMisconfigured("Anthropic does not know the model 'claude-nope-1'.")
    response = env.client.put("/settings/ai/models", json={"ai_model": "claude-nope-1"})
    assert response.status_code == 422 and "claude-nope-1" in response.json()["detail"]
    assert checker.calls == [(KEY, "claude-nope-1")]
    assert settings.current(env.db).ai_model == "claude-opus-5-5"     # unchanged
    response = env.client.put("/settings/ai/models", json={"ai_model": "Robert'); DROP"})
    assert response.status_code == 422


def test_unknown_model_without_a_key_is_stored_unchecked(env, checker):
    body = env.client.put("/settings/ai/models", json={"ai_model": "claude-future-9"}).json()
    assert checker.calls == [] and body["ai_model"] == "claude-future-9"
    assert body["price_known"]["ai_model"] is False


def test_same_as_suggestions_and_env_fallback(env, checker, monkeypatch):
    monkeypatch.setenv("AI_MODEL", "claude-opus-5-5")
    body = env.client.get("/settings/ai").json()
    assert (body["ai_model"], body["model_source"]) == ("claude-opus-5-5", "env")
    assert body["extraction_model_source"] == "same" and body["fallback"]["ai_extraction_model"] is None
    body = env.client.put("/settings/ai/models", json={"ai_model": "claude-haiku-5-5"}).json()
    assert body["ai_extraction_model"] == "claude-haiku-5-5"                 # follows the suggestions model
    body = env.client.put("/settings/ai/models", json={"ai_model": None}).json()
    assert (body["ai_model"], body["model_source"]) == ("claude-opus-5-5", "env")


def test_known_models_show_prices_and_estimates_from_usage(env, checker):
    for _ in range(2):
        env.db.add(AIUsage(created_at=datetime.utcnow(), purpose="extract", model="claude-sonnet-5-5",
                           input_tokens=5000, output_tokens=1000, status="ok",
                           cost_usd=cost_usd("claude-sonnet-5-5", TokenUsage(5000, 1000))))
    env.db.commit()
    models = {m["id"]: m for m in env.client.get("/settings/ai").json()["known_models"]}
    haiku = models["claude-haiku-5-5"]
    assert haiku["label"] == "Claude Haiku 5.5" and haiku["price_per_mtok"] == {"input": 0.10, "output": 0.50}
    assert haiku["estimate_usd"]["extract"] == 0.001 and models["claude-sonnet-5-5"]["estimate_usd"]["extract"] == 0.02


def test_reread_estimate_follows_the_receipt_reading_model(env, checker):
    receipt = Receipt(content_hash="h1", status="candidate", items_json="[]")
    env.db.add(receipt)
    env.db.commit()
    estimate = env.client.post(f"/receipts/{receipt.id}/reread", json={"estimate_only": True}).json()
    assert estimate["model"] == "claude-sonnet-5-5" and estimate["estimate_usd"] == pytest.approx(0.012)
    env.client.put("/settings/ai/models", json={"ai_extraction_model": "claude-haiku-5-5"})
    estimate = env.client.post(f"/receipts/{receipt.id}/reread", json={"estimate_only": True}).json()
    assert estimate["model"] == "claude-haiku-5-5" and estimate["estimate_usd"] == pytest.approx(0.0006)
    assert estimate["price_known"] is True


def test_item_model_is_saved_checked_and_can_follow_suggestions(env, checker, monkeypatch):
    env.client.put("/settings/ai/key", json={"api_key": KEY})
    checker.calls.clear()
    body = env.client.get("/settings/ai").json()
    assert (body["ai_items_model"], body["items_model_source"]) == ("claude-sonnet-5-5", "default")
    assert body["price_known"]["ai_items_model"] is True
    assert "categorize_items" in body["known_models"][0]["estimate_usd"]
    body = env.client.put("/settings/ai/models", json={"ai_model": "claude-haiku-5-5",
                                                       "ai_items_model": "claude-opus-5-5"}).json()
    assert (body["ai_items_model"], body["items_model_source"]) == ("claude-opus-5-5", "app")
    assert body["ai_model"] == "claude-haiku-5-5" and checker.calls == []
    body = env.client.put("/settings/ai/models", json={"ai_model": "claude-haiku-5-5", "ai_items_model": "same"}).json()
    assert (body["ai_items_model"], body["items_model_source"]) == ("claude-haiku-5-5", "app-same")
    assert checker.calls == []                                        # "same" is not a model ID to check
    checker.outcome = AIMisconfigured("Anthropic does not know the model 'claude-nope-1'.")
    response = env.client.put("/settings/ai/models", json={"ai_items_model": "claude-nope-1"})
    assert response.status_code == 422 and settings.current(env.db).ai_items_model == "claude-haiku-5-5"
    checker.outcome = None
    monkeypatch.setenv("AI_ITEMS_MODEL", "claude-opus-5-5")
    body = env.client.put("/settings/ai/models", json={"ai_model": "claude-haiku-5-5", "ai_items_model": None}).json()
    assert (body["ai_items_model"], body["items_model_source"]) == ("claude-opus-5-5", "env")
    assert body["fallback"]["ai_items_model"] == "claude-opus-5-5"
