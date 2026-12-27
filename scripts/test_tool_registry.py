import asyncio
import json
from time import perf_counter

import httpx

from backend.app.agent.llm_client import GeminiLLMClient
from backend.app.agent.mcp_client import GenieMCPClient
from backend.app.agent.tool_registry import (
    MODEL_CALLABLE_TOOLS,
    PROTECTED_TOOLS,
    ToolRegistry,
    ToolRegistryError,
)

BASE_URL = "http://127.0.0.1:8000"


async def create_eval_token() -> str:
    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.post(
            f"{BASE_URL}/api/eval/token",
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
    print("=" * 60)
    print("TWIGGY GENIE - TOOL REGISTRY INTEGRATION TEST")
    print("=" * 60)

    token = await create_eval_token()

    mcp_client = GenieMCPClient(token)
    llm_client = GeminiLLMClient()

    start = perf_counter()

    try:
        async with mcp_client.connect():
            # Test 1: Dynamic registration
            discovered_tools = await mcp_client.list_tools()

            registry = ToolRegistry(discovered_tools)

            print(f"\nDiscovered MCP tools: {len(discovered_tools)}")

            model_names = registry.get_model_tool_names()
            protected_names = registry.get_protected_tool_names()

            assert set(model_names) == MODEL_CALLABLE_TOOLS
            assert set(protected_names) == PROTECTED_TOOLS

            print("[PASS] Dynamic tool registration")

            # Test 2: Model-callable tool authorization
            print("\nModel-callable tools:")

            for name in model_names:
                registry.authorize_model_call(name)
                print(f"  - {name}")

            print("[PASS] Model tool authorization")

            # Test 3: Protected and unknown tools
            print("\nSecurity policy checks:")

            blocked_tools = [
                "place_order",
                "cancel_order",
                "unknown_tool",
            ]

            for name in blocked_tools:
                try:
                    registry.authorize_model_call(name)
                except ToolRegistryError:
                    print(f"[PASS] Blocked: {name}")
                else:
                    raise AssertionError(f"Unauthorized tool permitted: {name}")

            # Test 4: Gemini schema conversion
            gemini_tools = registry.build_gemini_tools()

            declarations = gemini_tools[0].function_declarations or []

            declaration_names = {declaration.name for declaration in declarations}

            assert declaration_names == MODEL_CALLABLE_TOOLS
            assert not declaration_names & PROTECTED_TOOLS

            for declaration in declarations:
                original_tool = registry.get_tool(declaration.name)

                assert declaration.parameters_json_schema == original_tool.inputSchema

            print("\n[PASS] Native JSON Schema conversion")
            print("[PASS] Original MCP schemas preserved")
            print("[PASS] Protected tools excluded from Gemini")

            # Test 5: Live Gemini function calling
            print("\nSending dynamic tool schemas to Gemini...")

            response = await llm_client.generate(
                contents=(
                    "Find me something spicy under 300 rupees "
                    "that arrives within 30 minutes. No peanuts."
                ),
                system_instruction=(
                    "You are Twiggy Genie, a food ordering assistant. "
                    "Use search_restaurants for food searches. "
                    "Interpret spicy as minimum spice level 3. "
                    "Normalize peanuts to peanut. "
                    "Preserve all explicit customer constraints. "
                    "Return one search function call. "
                    "Do not invent food information."
                ),
                tools=gemini_tools,
            )

            calls = response.function_calls or []

            assert len(calls) == 1

            call = calls[0]

            assert call.name == "search_restaurants"

            args = dict(call.args or {})

            print(f"\nSelected tool: {call.name}")
            print("Arguments:")
            print(json.dumps(args, indent=4))

            assert float(args["max_price"]) == 300
            assert args["min_spice"] == 3
            assert args["max_eta_minutes"] == 30
            assert "peanut" in args["additional_allergens"]

            print("[PASS] Gemini accepted dynamic schemas")
            print("[PASS] Correct function selection")
            print("[PASS] Customer constraints preserved")

            # Test 6: Authorized MCP execution
            registry.authorize_model_call(call.name)

            result = await mcp_client.call_tool(
                name=call.name,
                arguments=args,
            )

            envelope = mcp_client.extract_result(result)

            assert envelope["success"], envelope["content"]

            data = envelope["data"]

            assert data is not None

            results = data["results"]

            print("\nMCP execution result:")
            print(f"Total matches: {data['total_matches']}")
            print(f"Returned dishes: {len(results)}")

            for dish in results:
                assert float(dish["price"]) <= 300
                assert dish["spice_level"] >= 3
                assert dish["eta_minutes"] <= 30
                assert dish["veg_type"] == "veg"
                assert "peanut" not in dish["allergens"]
                assert dish["city"] == "Bengaluru"

                print(
                    f"  {dish['dish_name']} | "
                    f"INR {dish['price']} | "
                    f"ETA {dish['eta_minutes']} min"
                )

            print("[PASS] Authorized MCP tool execution")

            if results:
                print("[PASS] Returned dishes satisfy constraints")
            else:
                print(
                    "[INFO] No eligible dishes available. "
                    "Non-empty result validation not exercised."
                )

            print("\nToken usage:")
            print(
                json.dumps(
                    llm_client.get_token_usage(response),
                    indent=4,
                )
            )

    finally:
        await llm_client.close()

    elapsed = perf_counter() - start

    print(f"\nTotal execution time: {elapsed:.2f}s")

    print("\n" + "=" * 60)
    print("TOOL REGISTRY INTEGRATION TEST PASSED")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
