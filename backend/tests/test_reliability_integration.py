from decimal import Decimal
from unittest.mock import AsyncMock, Mock

import pytest

from backend.app.agent.orchestrator import (
    AgentOrchestrator, Turn, TurnState, permits_mutation, wants_checkout,
)


@pytest.mark.parametrize("message", ["get me a light jain lunch", "chicken biryani for two"])
def test_meal_order_can_prepare_checkout(message):
    assert permits_mutation(message)
    assert wants_checkout(message)


@pytest.mark.parametrize("message", ["find chicken biryani for two", "make it two", "don't order biryani for two", "get me recommendations for biryani"])
def test_no_implied_checkout_for_browsing_or_edits(message):
    assert not wants_checkout(message)
    if message != "make it two":
        assert not permits_mutation(message)


@pytest.mark.asyncio
@pytest.mark.parametrize("diet,args,expected", [
    ("jain", {"cuisine": "Jain", "query": "lunch"}, {}),
    ("veg", {"query": "dessert"}, {"cuisine": "Desserts"}),
    ("veg", {"query": "dinner"}, {}),
])
async def test_search_tool_applies_semantic_normalization(diet, args, expected):
    agent = AgentOrchestrator(Mock())
    agent._check_gate = Mock(return_value=True)
    agent._safe_call = AsyncMock(return_value={"success": True, "data": {"results": []}})
    customer = Mock()
    customer.get_effective_allergens.return_value = ["peanut"]
    turn = Turn(state=TurnState(budget=Decimal(300), diet_preference=diet), text="find food")
    result = await agent._execute_model_tool(
        Mock(), Mock(), turn, Mock(), customer, "search_restaurants", args,
    )
    assert result["success"]
    prepared = agent._safe_call.await_args.args[3]
    assert prepared == expected | {"max_price": "300", "additional_allergens": ["peanut"]}


@pytest.mark.asyncio
async def test_for_two_enforces_requested_cart_quantity():
    agent = AgentOrchestrator(Mock())
    agent._check_gate = Mock(return_value=True)
    agent._cart = AsyncMock(return_value={"items": [], "total": "0", "version": 0})
    agent._sync = AsyncMock(return_value=True)
    agent._safe_call = AsyncMock(return_value={"success": True, "data": {"items": [], "total": "400"}})
    customer = Mock()
    customer.get_effective_allergens.return_value = []
    dish = {"dish_id": "D1", "veg_type": "nonveg", "price": "200",
            "allergens": [], "eta_minutes": 20, "spice_level": 3}
    turn = Turn(state=TurnState(budget=Decimal(500), candidates={"D1": dish}),
                text="chicken biryani for two")
    result = await agent._execute_model_tool(
        Mock(), Mock(), turn, Mock(), customer, "add_to_cart", {"dish_id": "D1", "quantity": 1},
    )
    assert result["success"]
    assert agent._safe_call.await_args.args[3]["quantity"] == 2
    # This is a reversible cart action only; no placement tool is authorized.
    assert agent._safe_call.await_args.args[2] == "add_to_cart"


@pytest.mark.asyncio
async def test_for_two_preserves_total_budget():
    agent = AgentOrchestrator(Mock())
    agent._check_gate = Mock(return_value=True)
    agent._cart = AsyncMock(return_value={"items": [], "total": "0", "version": 0})
    agent._safe_call = AsyncMock()
    customer = Mock()
    customer.get_effective_allergens.return_value = []
    dish = {"dish_id": "D1", "veg_type": "nonveg", "price": "200", "allergens": []}
    turn = Turn(state=TurnState(budget=Decimal(300), candidates={"D1": dish}),
                text="chicken biryani for two")
    result = await agent._execute_model_tool(
        Mock(), Mock(), turn, Mock(), customer, "add_to_cart", {"dish_id": "D1", "quantity": 1},
    )
    assert result["success"] is False
    assert result["error_code"] == "BUDGET_EXCEEDED"
    agent._safe_call.assert_not_awaited()
