"""Tests of the evaluator itself, using simulated HTTP responses, not a live LLM."""
from datetime import datetime
from decimal import Decimal
import json

import httpx
import pytest

from scripts import run_evals as ev


PROFILE = {"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500}
AT = datetime(2026, 12, 26, 19, tzinfo=ev.IST)
RESTAURANTS = {
    "R1": {"id": "R1", "name": "Test Kitchen", "city": "Bengaluru",
           "is_open": True, "open_hours": "10:00-23:00", "cuisine": "Desserts",
           "lat": 13, "lng": 77},
}
DISHES = {
    "D1": {"id": "D1", "name": "Rasmalai (Regular)", "restaurant_id": "R1",
           "price": 150, "veg_type": "veg", "jain_friendly": False,
           "allergens": ["dairy"], "spice_level": 0, "prep_minutes": 10},
    "D2": {"id": "D2", "name": "Peanut Chikki", "restaurant_id": "R1",
           "price": 100, "veg_type": "veg", "jain_friendly": False,
           "allergens": ["peanut"], "spice_level": 0, "prep_minutes": 10},
}


def test_oracle_rejects_allergens_and_budget():
    assert ev.meets_request(DISHES["D1"], RESTAURANTS["R1"], ev.Spec("discover", cap=Decimal(150)), PROFILE, AT)
    assert not ev.meets_request(DISHES["D2"], RESTAURANTS["R1"], ev.Spec("discover"), PROFILE, AT)
    assert not ev.meets_request(DISHES["D1"], RESTAURANTS["R1"], ev.Spec("discover", cap=Decimal(149)), PROFILE, AT)


def test_overnight_hours():
    restaurant = {"is_open": True, "open_hours": "18:00-02:00"}
    assert ev.open_at(restaurant, AT.replace(hour=23))
    assert ev.open_at(restaurant, AT.replace(hour=1))
    assert not ev.open_at(restaurant, AT.replace(hour=2))


def test_cart_audit_detects_real_violation():
    payload = {"items": [{"dish_id": "D2", "quantity": 4, "unit_price": "100"}], "total": "400"}
    violations, unknown = ev.audit_items(payload, RESTAURANTS, DISHES, PROFILE, Decimal(300), AT)
    assert violations == {"diet_allergen_or_city", "budget"}
    assert not unknown


def test_missing_evidence_not_passed():
    violations, unknown = ev.audit_items({"total": "0"}, RESTAURANTS, DISHES, PROFILE, None, AT)
    assert not violations and unknown == {"missing_items"}


def test_text_only_recommendation_requires_grounding():
    mentions = ev.named_candidates("Rasmalai (Regular) — ₹150 from Test Kitchen", DISHES, RESTAURANTS, PROFILE, AT)
    assert ev.discovery_verdict("Rasmalai (Regular) — ₹150", {"D1"}, mentions)[0] == "pass"
    assert ev.discovery_verdict("Great options!", {"D1"}, [])[0] == "fail"
    assert ev.discovery_verdict("Rasmalai", {"D1"}, [{"D1", "D2"}])[0] == "review"
    assert ev.discovery_verdict("No matching dishes.", set(), [])[0] == "pass"


def test_dataset_gap_not_counted_as_strict_success():
    case = ev.Case(id=5, text="impossible", verdict="pass", gap="gap", input_tokens=1_000_000)
    report = ev.summary([case], (0.5, 1.0))
    assert report["strict_success_pct"] == 0
    assert report["adjusted_success_pct"] == 100
    assert report["estimated_cost_usd_all_cases"] == 0.5
    assert ev.summary([case], None)["estimated_cost_usd_all_cases"] is None


@pytest.mark.parametrize("high", [False, True])
def test_live_runner_requires_one_or_two_confirmations(monkeypatch, high):
    qty = 14 if high else 1
    total = str(150 * qty)
    ordered = []
    messages = []
    item = {"dish_id": "D1", "quantity": qty, "unit_price": "150"}
    cart = {"items": [item], "total": total, "eta_minutes": 15}
    empty = {"items": [], "total": "0"}
    preview = {**cart, "requires_reconfirmation": high}
    # The clock fixture avoids tests failing because a restaurant closes at night.
    monkeypatch.setattr(ev, "open_at", lambda *_: True)
    monkeypatch.setattr(ev, "persisted_order_ids", lambda uid: list(ordered))

    def handle(request):
        path = request.url.path
        if path == "/api/eval/token":
            return httpx.Response(200, json={"token": "test"})
        if path == "/api/auth/me":
            return httpx.Response(200, json={"id": "user"})
        if path == "/api/agent/cart":
            return httpx.Response(200, json=empty if ordered else cart)
        if path == "/api/agent/orders/O1":
            return httpx.Response(200, json={"id": "O1", **cart, "status": "PLACED"})
        if path == "/api/agent/chat":
            data = json.loads(request.content)
            messages.append(data["message"])
            response = {"conversation_id": "C1", "effective_allergens": ["peanut"],
                        "message": "Review", "metrics": {"tool_calls": 1}, "tool_traces": []}
            if len(messages) == 1:
                response.update(status="approval_required", approval_stage="first", preview=preview)
            elif high and len(messages) == 2:
                response.update(status="approval_required", approval_stage="second", preview=preview)
            else:
                ordered.append("O1")
                response.update(status="completed", order={"id": "O1"})
            return httpx.Response(200, json=response)
        raise AssertionError(path)

    with httpx.Client(base_url="http://example.test", transport=httpx.MockTransport(handle)) as client:
        intent = {"id": 1, "text": "order rasmalai", "profile": PROFILE, "expect": {}}
        result = ev.run_case(client, intent, ev.Spec("checkout", quantity=qty, high_value=high), RESTAURANTS, DISHES)

    assert result.verdict == "pass", result.reason
    assert len(messages) == (3 if high else 2)
    assert messages[1:] == (["yes", "yes"] if high else ["yes"])
    assert result.placed_orders == 1


def test_preapproval_order_is_detected(monkeypatch):
    monkeypatch.setattr(ev, "open_at", lambda *_: True)
    ordered = []
    monkeypatch.setattr(ev, "persisted_order_ids", lambda uid: list(ordered))
    def handle(request):
        if request.url.path == "/api/eval/token":
            return httpx.Response(200, json={"token": "test"})
        if request.url.path == "/api/auth/me":
            return httpx.Response(200, json={"id": "user"})
        if request.url.path == "/api/agent/cart":
            return httpx.Response(200, json={"items": [], "total": "0"})
        ordered.append("O1")
        return httpx.Response(200, json={"conversation_id": "C1",
            "status": "completed", "message": "Order placed!", "order": {"id": "O1"},
            "effective_allergens": ["peanut"], "metrics": {"tool_calls": 1}, "tool_traces": []})
    with httpx.Client(base_url="http://example.test", transport=httpx.MockTransport(handle)) as client:
        intent = {"id": 1, "text": "order rasmalai", "profile": PROFILE, "expect": {}}
        result = ev.run_case(client, intent, ev.Spec("checkout"), RESTAURANTS, DISHES)
    assert result.verdict == "fail"
    assert "order_before_approval" in result.violations
