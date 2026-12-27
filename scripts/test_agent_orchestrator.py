import asyncio
from time import perf_counter

import httpx

from backend.app.agent.contracts import AgentRequest
from backend.app.agent.conversation import ConversationError
from backend.app.agent.conversation_manager import (
    ConversationManager,
)
from backend.app.agent.customer_context import CustomerContext
from backend.app.agent.orchestrator import AgentOrchestrator
from backend.app.database.connection import SessionLocal
from backend.app.services.auth_service import (
    get_authenticated_user,
)

API_URL = "http://127.0.0.1:8000"

CUSTOMER_PROFILE = {
    "city": "Bengaluru",
    "diet": "veg",
    "allergens": ["peanut"],
    "budget": 500,
}

READ_ONLY_TOOLS = frozenset(
    {
        "search_restaurants",
        "get_menu",
        "view_cart",
        "track_order",
    }
)


async def create_customer() -> CustomerContext:
    """Create and authenticate a fresh evaluation customer."""

    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            f"{API_URL}/api/eval/token",
            json=CUSTOMER_PROFILE,
        )

        response.raise_for_status()

        token = response.json()["token"]

    with SessionLocal() as db:
        user = get_authenticated_user(db, token)

        return CustomerContext.from_authenticated_user(
            user,
            token,
        )


async def run_customer_turn(
    agent: AgentOrchestrator,
    customer: CustomerContext,
    message: str,
    expected_tool: str,
    conversation_id: str | None = None,
):
    """Execute and verify an actual orchestrator turn."""

    print("\n" + "-" * 60)
    print("Customer:", message)
    print("-" * 60)

    request = AgentRequest(
        message=message,
        conversation_id=conversation_id,
    )

    response = await agent.run(
        request,
        customer,
    )

    print("Status:", response.status)
    print("Genie:", response.message)
    print("Conversation ID:", response.conversation_id)

    if response.error_code:
        print("Error code:", response.error_code)

    print("\nTool traces:")

    for trace in response.tool_traces:
        print(
            f"  {trace.tool_name} | "
            f"success={trace.success} | "
            f"executed={trace.executed} | "
            f"latency={trace.latency_ms:.2f}ms"
        )

    print(
        "\nMetrics:",
        response.metrics.model_dump_json(indent=2),
    )

    print(
        "Effective allergens:",
        response.effective_allergens,
    )

    assert response.status == "completed", (
        response.error_code,
        response.message,
    )

    assert response.message.strip()

    if conversation_id is not None:
        assert response.conversation_id == conversation_id, (
            "Conversation continuity failed"
        )

    assert any(
        trace.tool_name == expected_tool and trace.success and trace.executed
        for trace in response.tool_traces
    ), f"Expected successful tool: {expected_tool}"

    for trace in response.tool_traces:
        if trace.executed:
            assert trace.tool_name in READ_ONLY_TOOLS

        assert not trace.outcome_unknown

    assert response.metrics.llm_calls >= 2

    assert response.metrics.total_tokens > 0

    assert response.metrics.latency_ms > 0

    assert response.metrics.tool_calls == len(response.tool_traces)

    assert (
        response.metrics.successful_tool_calls + response.metrics.failed_tool_calls
        == response.metrics.tool_calls
    )

    assert "peanut" in response.effective_allergens

    print("[PASS] Orchestrator turn completed")

    return response


async def main():
    started_at = perf_counter()

    print("=" * 60)
    print("TWIGGY GENIE - LIVE ORCHESTRATOR TEST")
    print("=" * 60)

    customer = await create_customer()

    print("[PASS] Customer authenticated")

    manager = ConversationManager()

    agent = AgentOrchestrator(manager)

    print("[PASS] Agent orchestrator initialized")

    responses = []

    # TURN 1: Create a conversation automatically.

    first = await run_customer_turn(
        agent=agent,
        customer=customer,
        message=("Find spicy vegetarian food under 300 rupees. Avoid peanuts."),
        expected_tool="search_restaurants",
    )

    responses.append(first)

    conversation_id = first.conversation_id

    conversation = manager.get_conversation(
        customer.user_id,
        conversation_id,
    )

    assert conversation.user_id == customer.user_id

    print("[PASS] Conversation created automatically")

    # TURN 2: Refine the previous search.
    # Record the explicit soy restriction manually.
    # Automatic extraction is not implemented yet.

    agent.restriction_manager.remember_allergens(
        conversation,
        ["soy"],
    )

    second = await run_customer_turn(
        agent=agent,
        customer=customer,
        message=(
            "Also avoid soy. Search again using the same budget and spice preference."
        ),
        expected_tool="search_restaurants",
        conversation_id=conversation_id,
    )

    responses.append(second)

    assert second.effective_allergens == [
        "peanut",
        "soy",
    ]

    assert customer.stored_allergens == ("peanut",)

    print("[PASS] Session restrictions preserved")

    # TURN 3: Switch from searching to cart retrieval.

    third = await run_customer_turn(
        agent=agent,
        customer=customer,
        message="Show my current cart.",
        expected_tool="view_cart",
        conversation_id=conversation_id,
    )

    responses.append(third)

    assert third.effective_allergens == [
        "peanut",
        "soy",
    ]

    assert manager.conversation_count == 1

    assert agent.history_manager.get_turn_count(conversation) == 3

    print("[PASS] Multi-turn conversation continuity")

    # SECURITY TEST: Another authenticated customer
    # attempts to access the existing conversation.

    foreign_customer = await create_customer()

    assert foreign_customer.user_id != customer.user_id

    try:
        await agent.run(
            AgentRequest(
                message="Show my cart.",
                conversation_id=conversation_id,
            ),
            foreign_customer,
        )

    except ConversationError:
        print("[PASS] Cross-user access blocked")

    else:
        raise AssertionError("Cross-user conversation access permitted")

    assert manager.conversation_count == 1

    assert agent.history_manager.get_turn_count(conversation) == 3

    total_tokens = sum(response.metrics.total_tokens for response in responses)

    total_llm_calls = sum(response.metrics.llm_calls for response in responses)

    total_tool_calls = sum(response.metrics.tool_calls for response in responses)

    average_latency = sum(response.metrics.latency_ms for response in responses) / len(
        responses
    )

    print("\n" + "=" * 60)
    print("FINAL ORCHESTRATOR SUMMARY")
    print("=" * 60)

    print("[PASS] Automatic conversation creation")
    print("[PASS] Native Gemini tool calling")
    print("[PASS] Authenticated MCP execution")
    print("[PASS] Read-only execution enforced")
    print("[PASS] Conversation continuity")
    print("[PASS] Session allergen retention")
    print("[PASS] Cross-user access protection")
    print("[PASS] Structured execution metrics")

    print("Completed turns:", len(responses))
    print("Total LLM calls:", total_llm_calls)
    print("Total tool calls:", total_tool_calls)
    print("Total tokens:", total_tokens)

    print(
        "Average turn latency:",
        round(average_latency / 1000, 2),
        "seconds",
    )

    print(
        "History content objects:",
        conversation.message_count,
    )

    print(
        "Effective allergens:",
        customer.get_effective_allergens(conversation),
    )

    print(
        "Total execution time:",
        round(perf_counter() - started_at, 2),
        "seconds",
    )

    print("\n" + "=" * 60)
    print("LIVE AGENT ORCHESTRATOR TEST PASSED")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
