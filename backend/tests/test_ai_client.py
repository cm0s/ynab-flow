"""Claude wrapper: budget, no key, refusal, authentication errors, cost accounting, SDK request shape."""
from datetime import datetime

import anthropic
import httpx
import pytest
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.ai.client import (
    AIClient, AIDisabled, AIError, AIMisconfigured, AIRefused, AnthropicTransport, BudgetExceeded, TokenUsage,
    DEFAULT_REQUEST_USAGE, TransportResult, average_usage, check_access, cost_usd, estimate_request_cost,
    month_to_date_cost, price_known, text_block, usage_summary,
)
from src.models import AIUsage, Base
from src.settings import load_settings
from tests.ai_fakes import FakeTransport, refusal


class Answer(BaseModel):
    value: str


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


SETTINGS = load_settings({"ANTHROPIC_API_KEY": "sk-test", "AI_MONTHLY_BUDGET_USD": "1"})


def call(client, model="claude-sonnet-5-5"):
    return client.call("categorize", model, [text_block("system", cache=True)], [text_block("row")], Answer)


def test_no_key_means_ai_is_off(db):
    with pytest.raises(AIDisabled, match="ANTHROPIC_API_KEY"):
        AIClient(db, load_settings({}))


def test_cost_accounting_and_usage_rows(db):
    usage = TokenUsage(input_tokens=1000, output_tokens=500, cache_read_tokens=2000, cache_write_tokens=400)
    assert cost_usd("claude-sonnet-5-5", usage) == pytest.approx((2000 + 5000 + 400 + 1000) / 1e6)
    transport = FakeTransport(TransportResult(parsed=Answer(value="ok"), stop_reason="end_turn", usage=usage))
    client = AIClient(db, SETTINGS, transport)
    assert call(client).value == "ok"
    client.flush_usage(db)
    db.commit()
    row = db.query(AIUsage).one()
    assert (row.purpose, row.model, row.status, row.input_tokens, row.cache_read_tokens) == \
        ("categorize", "claude-sonnet-5-5", "ok", 1000, 2000)
    assert row.cost_usd == pytest.approx(0.0084)
    assert month_to_date_cost(db) == pytest.approx(0.0084)
    request, output_type = transport.requests[0]
    assert request["thinking"] == {"type": "adaptive"} and request["output_config"] == {"effort": "medium"}
    assert request["system"][0]["cache_control"] == {"type": "ephemeral"} and output_type is Answer


def test_budget_reached_makes_no_call(db):
    db.add(AIUsage(created_at=datetime.utcnow(), purpose="categorize", model="claude-sonnet-5-5", cost_usd=0.995,
                   status="ok"))
    db.commit()
    transport = FakeTransport(Answer(value="never"))
    client = AIClient(db, SETTINGS, transport)
    with pytest.raises(BudgetExceeded, match=r"\$0\.99 used of \$1\.00"):
        call(client)
    assert transport.requests == []
    assert usage_summary(db, SETTINGS)["remaining_usd"] == pytest.approx(0.005)


def test_last_month_usage_does_not_count(db):
    db.add(AIUsage(created_at=datetime(2020, 1, 5), purpose="extract", model="m", cost_usd=50, status="ok"))
    db.commit()
    assert call(AIClient(db, SETTINGS, FakeTransport(Answer(value="ok")))).value == "ok"


def test_refusal_is_recorded_and_raised(db):
    client = AIClient(db, SETTINGS, FakeTransport(refusal()))
    with pytest.raises(AIRefused):
        call(client)
    client.flush_usage(db)
    assert db.query(AIUsage).one().status == "refused"


def test_authentication_error_is_misconfiguration(db):
    client = AIClient(db, SETTINGS, FakeTransport(AIMisconfigured("Anthropic rejected the API key.")))
    with pytest.raises(AIMisconfigured):
        call(client)
    client.flush_usage(db)
    row = db.query(AIUsage).one()
    assert row.status == "error" and row.cost_usd == 0


def _sdk_error(cls, status, body=None):
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom", response=httpx.Response(status, request=request), body=body)


def test_sdk_transport_request_shape_and_error_mapping(monkeypatch):
    transport = AnthropicTransport("sk-test")
    seen = {}

    class Usage:
        input_tokens, output_tokens, cache_read_input_tokens, cache_creation_input_tokens = 10, 5, 0, 0
        iterations = [type("It", (), {"type": "fallback_message"})()]

    class Response:
        stop_reason, usage, parsed_output = "end_turn", Usage(), Answer(value="ok")

    def fake_parse(**kwargs):
        seen.update(kwargs)
        return Response()
    monkeypatch.setattr(transport._client.beta.messages, "parse", fake_parse)
    result = transport({"model": "claude-sonnet-5-5", "max_tokens": 10, "messages": []}, Answer)
    assert seen["fallbacks"] == "default" and seen["betas"] == ["server-side-fallback-2026-07-01"]
    assert seen["output_format"] is Answer and result.fallback_used and result.parsed.value == "ok"

    seen.clear()
    transport({"model": "claude-haiku-5-5", "max_tokens": 10, "messages": []}, Answer)
    assert "fallbacks" not in seen                     # no server-side fallback for this model

    def failing(**kwargs):
        raise _sdk_error(anthropic.AuthenticationError, 401)
    monkeypatch.setattr(transport._client.beta.messages, "parse", failing)
    with pytest.raises(AIMisconfigured, match="ANTHROPIC_API_KEY"):
        transport({"model": "claude-sonnet-5-5", "max_tokens": 10, "messages": []}, Answer)

    def bad_request(**kwargs):                         # Anthropic's own reason is kept, not just the class name
        raise _sdk_error(anthropic.BadRequestError, 400, {"type": "error", "error": {
            "type": "invalid_request_error", "message": "Schema is too complex for compilation."}})
    monkeypatch.setattr(transport._client.beta.messages, "parse", bad_request)
    with pytest.raises(AIMisconfigured, match="Schema is too complex"):
        transport({"model": "claude-sonnet-5-5", "max_tokens": 10, "messages": []}, Answer)


def test_check_access_maps_errors_without_calling_the_network(monkeypatch):
    seen, outcome = [], {}

    class FakeModels:
        def retrieve(self, model):
            seen.append(model)
            if "error" in outcome:
                raise outcome["error"]

    class FakeSDK:
        def __init__(self, api_key, **kwargs):
            self.models, self.api_key = FakeModels(), api_key

        def close(self):
            seen.append("closed")
    monkeypatch.setattr(anthropic, "Anthropic", FakeSDK)
    check_access("sk-test", "claude-haiku-5-5")
    assert seen == ["claude-haiku-5-5", "closed"]

    outcome["error"] = _sdk_error(anthropic.AuthenticationError, 401)
    with pytest.raises(AIMisconfigured, match="rejected the API key") as info:
        check_access("sk-secret-key", "claude-haiku-5-5")
    assert "sk-secret-key" not in str(info.value)
    outcome["error"] = _sdk_error(anthropic.NotFoundError, 404)
    with pytest.raises(AIMisconfigured, match="does not know the model 'claude-nope'"):
        check_access("sk-test", "claude-nope")
    request = httpx.Request("GET", "https://api.anthropic.com/v1/models/x")
    outcome["error"] = anthropic.APIConnectionError(request=request)
    with pytest.raises(AIError, match="try again") as info:
        check_access("sk-test", "claude-haiku-5-5")
    assert not isinstance(info.value, AIMisconfigured)


def _usage_row(db, purpose, model, input_tokens, output_tokens, status="ok"):
    db.add(AIUsage(created_at=datetime.utcnow(), purpose=purpose, model=model, input_tokens=input_tokens,
                   output_tokens=output_tokens, cost_usd=cost_usd(model, TokenUsage(input_tokens, output_tokens)),
                   status=status))
    db.commit()


def test_estimate_is_priced_for_the_chosen_model(db):
    _usage_row(db, "extract", "claude-sonnet-5-5", 4000, 1000)
    _usage_row(db, "extract", "claude-sonnet-5-5", 6000, 1000)
    _usage_row(db, "extract", "claude-sonnet-5-5", 90000, 9000, status="error")     # failures are not averaged
    _usage_row(db, "categorize", "claude-sonnet-5-5", 100, 10)                      # other purpose
    assert average_usage(db, "extract") == TokenUsage(5000, 1000)
    sonnet = estimate_request_cost(db, "extract", "claude-sonnet-5-5")
    haiku = estimate_request_cost(db, "extract", "claude-haiku-5-5")
    assert sonnet == cost_usd("claude-sonnet-5-5", TokenUsage(5000, 1000)) == 0.02
    assert haiku == cost_usd("claude-haiku-5-5", TokenUsage(5000, 1000)) == 0.001     # Sonnet history, Haiku prices


def test_estimate_without_history_and_for_unknown_models(db):
    assert average_usage(db, "extract") == DEFAULT_REQUEST_USAGE
    assert round(estimate_request_cost(db, "extract", "claude-sonnet-5-5"), 3) == 0.012
    assert price_known("claude-haiku-5-5") and not price_known("claude-custom-1")
    assert estimate_request_cost(db, "extract", "claude-custom-1") == cost_usd("claude-opus-5-5", DEFAULT_REQUEST_USAGE)


def test_budget_reservation_uses_the_requested_models_price(db):
    _usage_row(db, "extract", "claude-sonnet-5-5", 300_000, 60_000)            # $1.20 per request with Sonnet 5.5
    db.query(AIUsage).update({"created_at": datetime(2020, 1, 1)})             # history only, nothing spent this month
    db.commit()
    settings = load_settings({"ANTHROPIC_API_KEY": "sk-test", "AI_MONTHLY_BUDGET_USD": "1"})
    client = AIClient(db, settings, FakeTransport(Answer(value="ok")))
    with pytest.raises(BudgetExceeded):
        call(client, model="claude-sonnet-5-5")                                 # $1.20 does not fit in $1
    assert call(client, model="claude-haiku-5-5").value == "ok"                 # $0.06 does
