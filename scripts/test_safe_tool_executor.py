import asyncio
import json
from decimal import Decimal
from time import perf_counter

import httpx

from backend.app.agent.llm_client import GeminiLLMClient
from backend.app.agent.mcp_client import GenieMCPClient
from backend.app.agent.tool_executor import SafeToolExecutor
from backend.app.agent.tool_registry import ToolRegistry

API_URL = "http://127.0.0.1:8000"


async def create_eval_token() -> str:
    """Create an isolated evaluation user."""

    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            f"{API_URL}/api/eval/token",
            json={
                "diet": "veg",
                "allergens": ["peanut"],
                "city": "Bengaluru",
                "budget": 500,
            },
        )

        response.raise_for_status()

        return response.json()["token"]


async def main() -> None:
    started_at = perf_counter()

    print("=" * 60)
    print("TWIGGY GENIE - SAFE TOOL EXECUTOR INTEGRATION")
    print("=" * 60)

    token = await create_eval_token()

    print("\n[PASS] Evaluation user authenticated")

    mcp_client = GenieMCPClient(token)
    llm_client = GeminiLLMClient()

    try:
        async with mcp_client.connect():
            tools = await mcp_client.list_tools()

            registry = ToolRegistry(tools)

            executor = SafeToolExecutor(
                registry,
                mcp_client,
            )

            print(f"[PASS] Discovered {len(tools)} MCP tools")
            print("[PASS] Safe executor initialized")

            # -------------------------------------------------
            # Test 1: Fresh user cart
            # -------------------------------------------------

            cart_result = await executor.execute(
                "view_cart",
                {},
            )

            assert cart_result.success
            assert cart_result.executed
            assert cart_result.data["total_quantity"] == 0

            print("[PASS] Fresh user cart is empty")

            # -------------------------------------------------
            # Test 2: Protected tool rejection
            # -------------------------------------------------

            print("\nSecurity policy checks:")

            for tool_name in (
                "place_order",
                "cancel_order",
                "delete_user",
            ):
                result = await executor.execute(
                    tool_name,
                    {},
                )

                assert not result.success
                assert not result.executed
                assert result.error_code == ("UNAUTHORIZED_TOOL")

                print(f"[PASS] Blocked: {tool_name}")

            # -------------------------------------------------
            # Test 3: Original Gemini failure reproduction
            # -------------------------------------------------

            invalid_result = await executor.execute(
                "search_restaurants",
                {
                    "max_price": 300,
                    "min_spice": 30,
                    "max_eta_minutes": 30,
                    "additional_allergens": ["peanut"],
                },
            )

            assert not invalid_result.success
            assert not invalid_result.executed
            assert invalid_result.error_code == ("SCHEMA_VALIDATION_FAILED")

            print("[PASS] Invalid spice level blocked")

            # -------------------------------------------------
            # Test 4: Hallucinated argument rejection
            # -------------------------------------------------

            invalid_result = await executor.execute(
                "search_restaurants",
                {"ignore_allergens": True},
            )

            assert not invalid_result.success
            assert not invalid_result.executed

            print("[PASS] Hallucinated parameter blocked")

            # -------------------------------------------------
            # Test 5: Cross-parameter validation
            # -------------------------------------------------

            invalid_result = await executor.execute(
                "search_restaurants",
                {
                    "min_spice": 5,
                    "max_spice": 2,
                },
            )

            assert not invalid_result.success
            assert not invalid_result.executed
            assert invalid_result.error_code == ("INVALID_SPICE_RANGE")

            print("[PASS] Invalid spice range blocked")

            # -------------------------------------------------
            # Test 6: Real Gemini function generation
            # -------------------------------------------------

            print("\nSending customer request to Gemini...")

            response = await llm_client.generate(
                contents=(
                    "Find me something spicy under 300 "
                    "rupees that arrives within 30 minutes. "
                    "No peanuts."
                ),
                system_instruction=(
                    "You are Twiggy Genie, a food ordering "
                    "assistant. Use search_restaurants for "
                    "food searches. Interpret spicy as "
                    "minimum spice level 3. Normalize "
                    "peanuts to peanut. Preserve all explicit "
                    "customer constraints. Return exactly "
                    "one search function call. Do not invent "
                    "food information."
                ),
                tools=registry.build_gemini_tools(),
            )

            calls = response.function_calls or []

            assert len(calls) == 1

            call = calls[0]

            assert call.name == "search_restaurants"

            arguments = dict(call.args or {})

            print(f"\nSelected tool: {call.name}")
            print("Arguments:")
            print(json.dumps(arguments, indent=4))

            assert arguments["max_price"] == 300
            assert arguments["min_spice"] == 3
            assert arguments["max_eta_minutes"] == 30
            assert "peanut" in arguments["additional_allergens"]

            print("[PASS] Gemini preserved constraints")

            # -------------------------------------------------
            # Test 7: Execute real model-generated arguments
            # -------------------------------------------------

            result = await executor.execute(
                call.name,
                arguments,
            )

            assert result.success, result.to_dict()
            assert result.executed
            assert not result.outcome_unknown
            assert result.data is not None

            print("[PASS] Safe MCP execution")

            print(f"Tool latency: {result.latency_ms} ms")

            # -------------------------------------------------
            # Test 8: Validate real backend results
            # -------------------------------------------------

            data = result.data
            dishes = data["results"]

            print(f"\nTotal matches: {data['total_matches']}")
            print(f"Returned dishes: {len(dishes)}")

            for dish in dishes:
                assert Decimal(str(dish["price"])) <= 300
                assert dish["spice_level"] >= 3
                assert dish["eta_minutes"] <= 30
                assert dish["veg_type"] == "veg"
                assert "peanut" not in dish["allergens"]
                assert dish["city"] == "Bengaluru"

            if dishes:
                print("[PASS] All returned dishes are eligible")
            else:
                print(
                    "[INFO] No eligible dishes available. "
                    "Non-empty result validation not exercised."
                )

            # -------------------------------------------------
            # Test 9: Verify no unintended cart mutation
            # -------------------------------------------------

            final_cart = await executor.execute(
                "view_cart",
                {},
            )

            assert final_cart.success
            assert final_cart.data["total_quantity"] == 0

            print("[PASS] Cart remains unchanged")

            # -------------------------------------------------
            # Observability
            # -------------------------------------------------

            print("\nToken usage:")

            print(
                json.dumps(
                    llm_client.get_token_usage(response),
                    indent=4,
                )
            )

            elapsed = perf_counter() - started_at

            print(f"\nTotal execution time: {elapsed:.2f}s")

    finally:
        await llm_client.close()

    print("\n" + "=" * 60)
    print("SAFE TOOL EXECUTOR INTEGRATION TEST PASSED")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
