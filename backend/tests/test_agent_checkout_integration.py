"""Deterministic agent safety regression tests; no API key or live MCP required."""

from decimal import Decimal
from unittest.mock import AsyncMock, Mock

import pytest

from backend.app.agent.orchestrator import (
    AgentOrchestrator,
    Checkout,
    Turn,
    TurnState,
    explicit_budget,
    normalize_message,
    permits_mutation,
    public_payload,
)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("order food under 300 rupees", Decimal(300)),
        ("under ₹300, no peanuts", Decimal(300)),
        ("budget of Rs. 2,500", Decimal(2500)),
        ("under 30 minutes", None),
        ("under 30 minutes and under INR 300", Decimal(300)),
        ("under 300.50", Decimal("300.50")),
        ("under 0 rupees", Decimal(0)),
        ("show my cart", None),
    ],
)
def test_budget_parser(text, expected):
    assert explicit_budget(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("find spicy food", False),
        ("show my order status", False),
        ("what can I order", False),
        ("don't order anything", False),
        ("order vegetarian food", True),
        ("make it two", True),
        ("remove the dosa", True),
    ],
)
def test_mutation_intent(text, expected):
    assert permits_mutation(normalize_message(text)) is expected


def test_confirmation_and_address_redaction():
    source = {
        "confirmation_id": "secret",
        "delivery_address": "personal address",
        "items": [{"dish_id": "D1", "token": "hidden"}],
    }
    assert public_payload(source, for_model=True) == {"items": [{"dish_id": "D1"}]}
    assert public_payload(source)["delivery_address"] == "personal address"
    assert "confirmation_id" not in public_payload(source)
    assert source["confirmation_id"] == "secret"


def make_turn(total=150, version=1):
    preview = {
        "confirmation_id": "secret",
        "cart_id": "cart-1",
        "cart_version": version,
        "total": str(total),
        "requires_reconfirmation": total > 2000,
        "items": [],
    }
    return Turn(
        state=TurnState(pending=Checkout(preview)),
        text="yes",
    )


def make_agent(total=150, version=1):
    agent = AgentOrchestrator(Mock())
    agent._check_gate = Mock(return_value=True)
    agent._cart = AsyncMock(return_value={
        "cart_id": "cart-1", "version": version, "total": str(total), "items": [],
    })
    agent._trusted_call = AsyncMock(return_value={
        "id": "order-1", "status": "PLACED", "total": str(total),
    })
    return agent


@pytest.mark.asyncio
async def test_no_pending_preview_never_places_order():
    agent = make_agent()
    turn = Turn(state=TurnState(), text="yes")
    status, _, _ = await agent._approve(Mock(), Mock(), turn)
    assert status == "clarification_required"
    agent._trusted_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_normal_order_places_only_after_approval():
    agent = make_agent()
    turn = make_turn()
    status, _, _ = await agent._approve(Mock(), Mock(), turn)
    assert status == "completed"
    assert turn.state.pending is None
    assert turn.order["id"] == "order-1"
    args = agent._trusted_call.await_args.args
    assert args[2] == "place_order"
    assert args[3] == {
        "confirmation_id": "secret", "confirmed": True, "reconfirmed": False,
    }


@pytest.mark.asyncio
async def test_expensive_order_needs_two_distinct_approvals():
    agent = make_agent(total=2100)
    turn = make_turn(total=2100)
    status, _, _ = await agent._approve(Mock(), Mock(), turn)
    assert status == "approval_required"
    assert turn.state.pending.stage == 2
    agent._trusted_call.assert_not_awaited()

    # Second user turn: same pending preview, fresh approval.
    status, _, _ = await agent._approve(Mock(), Mock(), turn)
    assert status == "completed"
    assert agent._trusted_call.await_args.args[3]["reconfirmed"] is True
    assert turn.state.pending is None


@pytest.mark.asyncio
async def test_stale_cart_invalidates_preview():
    agent = make_agent(version=2)
    turn = make_turn(version=1)
    status, _, code = await agent._approve(Mock(), Mock(), turn)
    assert status == "clarification_required"
    assert code == "STALE_OR_UNSAFE_CART"
    assert turn.state.pending is None
    agent._trusted_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_unsafe_cart_invalidates_preview():
    agent = make_agent()
    agent._check_gate.return_value = False
    turn = make_turn()
    status, _, _ = await agent._approve(Mock(), Mock(), turn)
    assert status == "clarification_required"
    agent._trusted_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_unknown_order_outcome_never_retries_confirmation():
    agent = make_agent()
    agent._trusted_call.return_value = None
    turn = make_turn()
    status, _, _ = await agent._approve(Mock(), Mock(), turn)
    assert status == "failed"
    assert turn.state.pending is None
    status, _, _ = await agent._approve(Mock(), Mock(), turn)
    assert status == "clarification_required"
    assert agent._trusted_call.await_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", ["place_order", "cancel_order", "add_restrictions", "get_restrictions"])
async def test_model_cannot_call_application_tools(tool):
    agent = make_agent()
    turn = Turn(state=TurnState(), text="yes")
    result = await agent._execute_model_tool(
        Mock(), Mock(), turn, Mock(), Mock(), tool, {},
    )
    assert result["success"] is False
    assert result["error_code"] == "UNAUTHORIZED_TOOL"
    agent._trusted_call.assert_not_awaited()


@pytest.mark.asyncio
async def test_discovery_cannot_add_to_cart():
    agent = make_agent()
    turn = Turn(state=TurnState(), text="find me some dosa")
    result = await agent._execute_model_tool(
        Mock(), Mock(), turn, Mock(), Mock(), "add_to_cart",
        {"dish_id": "D1", "quantity": 1},
    )
    assert result["success"] is False
    assert turn.traces[-1].executed is False
