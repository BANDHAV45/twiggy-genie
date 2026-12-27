import asyncio
import json
from time import perf_counter

from google.genai import types

from backend.app.agent.llm_client import GeminiLLMClient


async def main() -> None:
    client = GeminiLLMClient()

    search_tool = types.FunctionDeclaration(
        name="search_restaurants",
        description=(
            "Search available food dishes using customer "
            "budget, spice, delivery and allergen constraints."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "max_price": types.Schema(
                    type=types.Type.NUMBER,
                    description="Maximum dish price in INR.",
                ),
                "min_spice": types.Schema(
                    type=types.Type.INTEGER,
                    description="Minimum spice level from 0 to 5.",
                ),
                "max_eta_minutes": types.Schema(
                    type=types.Type.INTEGER,
                    description="Maximum delivery time in minutes.",
                ),
                "additional_allergens": types.Schema(
                    type=types.Type.ARRAY,
                    items=types.Schema(
                        type=types.Type.STRING,
                    ),
                    description="Allergens that must be excluded.",
                ),
            },
            required=[
                "max_price",
                "min_spice",
                "max_eta_minutes",
                "additional_allergens",
            ],
        ),
    )

    tools = [
        types.Tool(
            function_declarations=[search_tool],
        )
    ]

    print("=" * 60)
    print("TWIGGY GENIE - FUNCTION CALLING TEST")
    print("=" * 60)

    try:
        start = perf_counter()

        response = await client.generate(
            contents=(
                "Find me something spicy under 300 rupees "
                "that arrives within 30 minutes. No peanuts."
            ),
            system_instruction=(
                "You are Twiggy Genie, a food ordering assistant. "
                "Use the search_restaurants tool for food searches. "
                "Interpret spicy as minimum spice level 3. "
                "Normalize peanuts to the allergen tag peanut. "
                "Preserve all explicit customer constraints. "
                "Do not invent restaurant or dish information."
            ),
            tools=tools,
        )

        elapsed = perf_counter() - start

        calls = response.function_calls or []

        assert len(calls) == 1, f"Expected one function call, received {len(calls)}"

        call = calls[0]

        assert call.name == "search_restaurants"

        print(f"\nFunction: {call.name}")

        args = dict(call.args or {})

        print("\nArguments:")
        print(json.dumps(args, indent=4))

        assert args["max_price"] == 300
        print("[PASS] Budget constraint")

        assert args["min_spice"] == 3
        print("[PASS] Spice constraint")

        assert args["max_eta_minutes"] == 30
        print("[PASS] Delivery constraint")

        assert "peanut" in args["additional_allergens"]
        print("[PASS] Allergen constraint")

        print("[PASS] Correct function selection")
        print("[PASS] Structured argument generation")

        print(f"\nLatency: {elapsed:.2f}s")

        print("\nToken usage:")
        print(
            json.dumps(
                client.get_token_usage(response),
                indent=4,
            )
        )

    finally:
        await client.close()

    print("\n" + "=" * 60)
    print("FUNCTION CALLING TEST PASSED")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
