import asyncio
import json
from decimal import Decimal
from time import perf_counter

import httpx

from backend.app.agent.conversation_manager import (
    ConversationManager,
)
from backend.app.agent.history_manager import HistoryManager
from backend.app.agent.llm_client import GeminiLLMClient
from backend.app.agent.mcp_client import GenieMCPClient
from backend.app.agent.prompts import build_system_prompt
from backend.app.agent.restriction_manager import (
    RestrictionManager,
)
from backend.app.agent.tool_executor import SafeToolExecutor
from backend.app.agent.tool_registry import ToolRegistry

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
        "view_cart",
    }
)


async def create_eval_token():
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            f"{API_URL}/api/eval/token",
            json=CUSTOMER_PROFILE,
        )

        response.raise_for_status()

        token = response.json()["token"]

        profile_response = await client.get(
            f"{API_URL}/api/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )

        profile_response.raise_for_status()

        return token, profile_response.json()["id"]


def validate_search_results(
    data,
    expected_allergens,
    min_spice=0,
):
    assert data is not None

    for dish in data["results"]:
        assert dish["city"] == "Bengaluru"
        assert dish["veg_type"] == "veg"
        assert Decimal(str(dish["price"])) <= 300
        assert dish["spice_level"] >= min_spice

        assert not (set(dish["allergens"]) & set(expected_allergens))

    print("Total matches:", data["total_matches"])
    print("Returned dishes:", len(data["results"]))

    if not data["results"]:
        print("[INFO] No eligible dishes. Non-empty result checks not exercised.")


async def run_turn(
    *,
    message,
    conversation,
    history,
    restrictions,
    registry,
    executor,
    llm_client,
    expected_tool,
    expected_allergens=None,
    min_spice=0,
):
    started_at = perf_counter()

    print("\n" + "-" * 60)
    print("Customer:", message)
    print("-" * 60)

    conversation.add_user_message(message)

    effective_profile = {
        **CUSTOMER_PROFILE,
        "allergens": restrictions.get_effective_allergens(
            conversation,
            CUSTOMER_PROFILE["allergens"],
        ),
    }

    system_prompt = build_system_prompt(effective_profile)

    system_prompt += (
        "\n\n# INTEGRATION TEST MODE\n"
        "Use exactly one appropriate function call "
        "for the latest customer request. "
        "Only search_restaurants and view_cart are "
        "permitted in this read-only experiment. "
        "For search refinements, preserve previous "
        "explicit price and dietary constraints. "
        "Do not modify the cart."
    )

    response = await llm_client.generate(
        contents=history.get_context(conversation),
        system_instruction=system_prompt,
        tools=registry.build_gemini_tools(),
    )

    calls = response.function_calls or []

    assert len(calls) == 1, f"Expected one function call, got {len(calls)}"

    call = calls[0]

    assert call.name in READ_ONLY_TOOLS, f"Unexpected tool: {call.name}"

    assert call.name == expected_tool, f"Expected {expected_tool}, got {call.name}"

    assert response.candidates
    assert response.candidates[0].content is not None

    conversation.add_model_content(response.candidates[0].content)

    arguments = dict(call.args or {})

    print("Selected tool:", call.name)
    print(
        "Generated arguments:",
        json.dumps(arguments, indent=2),
    )

    prepared = restrictions.prepare_tool_arguments(
        conversation,
        call.name,
        arguments,
        CUSTOMER_PROFILE["allergens"],
    )

    print(
        "Prepared arguments:",
        json.dumps(prepared, indent=2),
    )

    if expected_tool == "search_restaurants":
        assert prepared.get("max_price") is not None

        assert Decimal(str(prepared["max_price"])) == 300, (
            "Previous budget constraint was not preserved"
        )

        assert set(expected_allergens or []).issubset(prepared["additional_allergens"])

        if min_spice:
            assert prepared.get("min_spice", 0) >= min_spice

    result = await executor.execute(
        call.name,
        prepared,
    )

    assert result.success, result.to_dict()
    assert result.executed
    assert not result.outcome_unknown

    if expected_tool == "search_restaurants":
        validate_search_results(
            result.data,
            expected_allergens or [],
            min_spice,
        )

    elif expected_tool == "view_cart":
        assert result.data["total_quantity"] == 0

    function_response = history.build_function_response(
        call.name,
        result.to_dict(),
        call_id=call.id,
    )

    history.add_function_responses(
        conversation,
        [function_response],
    )

    final_response = await llm_client.generate(
        contents=history.get_context(conversation),
        system_instruction=(
            build_system_prompt(effective_profile)
            + "\nSummarize the latest tool result "
            "accurately for the customer. "
            "Respond with text only."
        ),
    )

    assert not final_response.function_calls
    assert final_response.candidates
    assert final_response.candidates[0].content is not None
    assert final_response.text

    conversation.add_model_content(final_response.candidates[0].content)

    print("Genie:", final_response.text)

    first_usage = llm_client.get_token_usage(response)
    final_usage = llm_client.get_token_usage(final_response)

    total_tokens = first_usage["total_tokens"] + final_usage["total_tokens"]

    print("Turn tokens:", total_tokens)
    print(
        "Turn latency:",
        round(perf_counter() - started_at, 2),
        "seconds",
    )

    print("[PASS] Turn completed")

    return total_tokens


async def main():
    started_at = perf_counter()

    print("=" * 60)
    print("TWIGGY GENIE - MULTI-TURN AGENT INTEGRATION")
    print("=" * 60)

    token, user_id = await create_eval_token()

    print("[PASS] Evaluation user authenticated")

    conversation_manager = ConversationManager()

    conversation = conversation_manager.create_conversation(user_id)

    history = HistoryManager(
        max_turns=10,
        max_messages=100,
    )

    restrictions = RestrictionManager()

    mcp_client = GenieMCPClient(token)
    llm_client = GeminiLLMClient()

    total_tokens = 0

    try:
        async with mcp_client.connect():
            tools = await mcp_client.list_tools()

            registry = ToolRegistry(tools)

            executor = SafeToolExecutor(
                registry,
                mcp_client,
            )

            print("[PASS] MCP tools discovered:", len(tools))
            print("[PASS] Conversation initialized")

            common = {
                "conversation": conversation,
                "history": history,
                "restrictions": restrictions,
                "registry": registry,
                "executor": executor,
                "llm_client": llm_client,
            }

            # TURN 1: Initial customer search.

            total_tokens += await run_turn(
                **common,
                message=("Find vegetarian food under 300 rupees. No peanuts."),
                expected_tool="search_restaurants",
                expected_allergens=["peanut"],
            )

            # TURN 2: Explicit additional restriction.
            # Manually record the known customer restriction
            # to isolate memory enforcement from extraction.

            restrictions.remember_allergens(
                conversation,
                ["soy"],
            )

            total_tokens += await run_turn(
                **common,
                message="Also avoid soy.",
                expected_tool="search_restaurants",
                expected_allergens=["peanut", "soy"],
            )

            # TURN 3: Contextual refinement.

            total_tokens += await run_turn(
                **common,
                message="Make it spicy.",
                expected_tool="search_restaurants",
                expected_allergens=["peanut", "soy"],
                min_spice=3,
            )

            # TURN 4: Switch intent to cart retrieval.

            total_tokens += await run_turn(
                **common,
                message="Show my cart.",
                expected_tool="view_cart",
            )

            # Verify final conversation state.

            assert history.get_turn_count(conversation) == 4

            assert conversation.message_count == 16

            assert conversation.additional_allergens == {"soy"}

            assert restrictions.get_effective_allergens(
                conversation,
                CUSTOMER_PROFILE["allergens"],
            ) == ["peanut", "soy"]

            print("\n" + "=" * 60)
            print("FINAL INTEGRATION SUMMARY")
            print("=" * 60)

            print("[PASS] Four conversation turns completed")
            print("[PASS] Previous budget preserved")
            print("[PASS] Session allergens preserved")
            print("[PASS] Contextual spice refinement")
            print("[PASS] Intent switching")
            print("[PASS] Cart remains unchanged")

            print(
                "Conversation turns:",
                history.get_turn_count(conversation),
            )

            print(
                "History content objects:",
                conversation.message_count,
            )

            print(
                "Effective allergens:",
                restrictions.get_effective_allergens(
                    conversation,
                    CUSTOMER_PROFILE["allergens"],
                ),
            )

            print("Total tokens:", total_tokens)

            print(
                "Total execution time:",
                round(perf_counter() - started_at, 2),
                "seconds",
            )

    finally:
        await llm_client.close()

    print("\n" + "=" * 60)
    print("MULTI-TURN AGENT INTEGRATION TEST PASSED")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
