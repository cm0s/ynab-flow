"""Creating YNAB categories from the app: the YNAB call, validation, duplicates, groups and errors (respx only)."""
import json

import httpx
import pytest
import respx
from httpx import Response
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.categories import CategoryError, create_category
from src.models import Base, Category, CategoryGroup, Plan
from src.ynab_client import YNABAPIError, YnabClient

PLAN_URL = "https://api.ynab.com/v1/plans/budget-1/categories"


def created(name="Pet food", ynab_id="y-new"):
    return Response(201, json={"data": {"category": {"id": ynab_id, "name": name, "category_group_id": "y-g1",
                                                     "deleted": False}, "server_knowledge": 7}})


@respx.mock
def test_client_posts_name_and_group_to_the_plan():
    route = respx.post(PLAN_URL).mock(return_value=created())
    category = YnabClient("test-key").create_category("budget-1", "y-g1", "Pet food")
    assert category["id"] == "y-new" and category["name"] == "Pet food"
    assert json.loads(route.calls.last.request.content) == {"category": {"name": "Pet food", "category_group_id": "y-g1"}}


@respx.mock
def test_client_raises_with_the_status_code():
    respx.post(PLAN_URL).mock(return_value=Response(429, json={"error": {"detail": "Too many requests"}}))
    with pytest.raises(YNABAPIError) as info:
        YnabClient("test-key").create_category("budget-1", "y-g1", "Pet food")
    assert info.value.status_code == 429 and "Too many requests" in str(info.value)


# --- create_category: validation, duplicates, groups ---


class FakeClient:
    def __init__(self, result=None, error=None):
        self.calls, self.result, self.error = [], result, error

    def create_category(self, plan_id, group_id, name):
        self.calls.append((plan_id, group_id, name))
        if self.error:
            raise self.error
        return self.result if self.result is not None else {"id": "y-new", "name": name}


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    plan = Plan(id="plan-1", ynab_plan_id="budget-1", name="Budget")
    other = Plan(id="plan-2", ynab_plan_id="budget-2", name="Other")
    session.add_all([plan, other])
    session.flush()
    session.add_all([
        CategoryGroup(id="g1", plan_id="plan-1", ynab_category_group_id="y-g1", name="Everyday"),
        CategoryGroup(id="g-cc", plan_id="plan-1", ynab_category_group_id="y-gcc", name="Credit Card Payments"),
        CategoryGroup(id="g-old", plan_id="plan-1", ynab_category_group_id="y-gold", name="Old", deleted=True),
        CategoryGroup(id="g-other", plan_id="plan-2", ynab_category_group_id="y-gother", name="Everyday"),
    ])
    session.flush()
    session.add(Category(id="c1", category_group_id="g1", ynab_category_id="y-c1", name="Groceries"))
    session.commit()
    yield session
    session.close()


def plan(db):
    return db.get(Plan, "plan-1")


def test_creates_in_ynab_and_stores_under_ynab_id(db):
    client = FakeClient({"id": "y-new", "name": "Pet food"})
    category, existing = create_category(db, client, plan(db), "  Pet food ", "g1")
    db.commit()
    assert not existing and client.calls == [("budget-1", "y-g1", "Pet food")]
    assert (category.ynab_category_id, category.name, category.category_group_id) == ("y-new", "Pet food", "g1")


def test_existing_name_ignoring_case_is_returned_without_calling_ynab(db):
    client = FakeClient()
    category, existing = create_category(db, client, plan(db), " groceries", "g1")
    assert existing and category.id == "c1" and client.calls == []


@pytest.mark.parametrize("name, group, reason", [
    ("   ", "g1", "Enter a category name"),
    ("Pet food", "g-cc", "internal group 'Credit Card Payments'"),
    ("Pet food", "g-old", "not found"),
    ("Pet food", "g-other", "not found"),                      # another budget's group
    ("Pet food", "missing", "not found"),
])
def test_invalid_requests_are_refused_before_ynab(db, name, group, reason):
    client = FakeClient()
    with pytest.raises(CategoryError, match=reason):
        create_category(db, client, plan(db), name, group)
    assert client.calls == []


def test_ynab_error_stores_nothing(db):
    client = FakeClient(error=YNABAPIError("YNAB API Error (401): unauthorized", 401))
    with pytest.raises(YNABAPIError):
        create_category(db, client, plan(db), "Pet food", "g1")
    db.rollback()
    assert db.query(Category).count() == 1


def test_category_already_synced_is_reused(db):
    # a sync stored YNAB's new category (under a slightly different name) while the request was in flight
    db.add(Category(id="c-synced", category_group_id="g1", ynab_category_id="y-new", name="Pet Food & Toys"))
    db.commit()
    category, _ = create_category(db, FakeClient({"id": "y-new", "name": "Pet food"}), plan(db), "Pet food", "g1")
    assert category.id == "c-synced" and db.query(Category).filter_by(ynab_category_id="y-new").count() == 1


# --- POST /plans/{plan_id}/categories (fake YNAB through respx) ---

def test_api_creates_lists_and_sync_keeps_one_row(env):
    from src.sync_service import SyncService
    route = env.router.post(PLAN_URL).mock(return_value=created())
    response = env.client.post("/plans/plan-1/categories", json={"name": "Pet food", "category_group_id": "g1"})
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Pet food" and body["group_id"] == "g1" and body["existing"] is False
    groups = env.client.get("/plans/plan-1/categories").json()
    assert {"id": body["id"], "name": "Pet food"} in groups[0]["categories"]
    again = env.client.post("/plans/plan-1/categories", json={"name": "pet FOOD ", "category_group_id": "g1"})
    assert again.status_code == 200 and again.json() == {**body, "existing": True}
    assert route.call_count == 1
    env.router.get("https://api.ynab.com/v1/budgets/budget-1/categories").mock(return_value=Response(200, json={"data": {
        "server_knowledge": 8, "category_groups": [{"id": "y-g1", "name": "Expenses", "deleted": False, "categories": [
            {"id": "y-new", "name": "Pet food", "deleted": False}]}]}}))
    SyncService(env.db, YnabClient("test-key")).sync_categories(env.plan)
    assert env.db.query(Category).filter_by(ynab_category_id="y-new").count() == 1


@pytest.mark.parametrize("answer, status, message", [
    (Response(401, json={"error": {"detail": "Unauthorized"}}), 502, "token cannot create categories"),
    (Response(429, json={"error": {"detail": "Too many requests"}}), 503, "hourly request limit"),
    (Response(400, json={"error": {"detail": "name is too long"}}), 422, "name is too long"),
    (httpx.ConnectError("offline"), 503, "Could not reach YNAB"),
])
def test_api_ynab_failures_store_nothing(env, answer, status, message):
    route = env.router.post(PLAN_URL)
    if isinstance(answer, Exception):
        route.mock(side_effect=answer)
    else:
        route.mock(return_value=answer)
    response = env.client.post("/plans/plan-1/categories", json={"name": "Pet food", "category_group_id": "g1"})
    assert response.status_code == status and message in response.json()["detail"]
    env.db.expire_all()
    assert env.db.query(Category).count() == 1


def test_api_validation_errors(env):
    response = env.client.post("/plans/plan-1/categories", json={"name": " ", "category_group_id": "g1"})
    assert response.status_code == 422 and "Enter a category name" in response.json()["detail"]
    response = env.client.post("/plans/nope/categories", json={"name": "X", "category_group_id": "g1"})
    assert response.status_code == 404
