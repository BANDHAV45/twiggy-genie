import asyncio
import json
from time import perf_counter

import httpx

from backend.app.agent.mcp_client import (
    GenieMCPClient,
    MCPClientError,
)

BASE_URL = "http://127.0.0.1:8000"

EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "update_cart",
    "remove_from_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


async def create_eval_token() -> str:
    async with httpx.AsyncClient(
        timeout=15.0,
    ) as client:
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
    print("TWIGGY GENIE - AGENT MCP CLIENT TEST")
    print("=" * 60)

    token = await create_eval_token()

    print("\n[PASS] Evaluation user authenticated")

    client = GenieMCPClient(token)

    # Test 1: Disconnected session protection
    try:
        await client.list_tools()
    except MCPClientError:
        print("[PASS] Disconnected session protection")
    else:
        raise AssertionError("Disconnected client allowed tool discovery.")

    start = perf_counter()

    async with client.connect():
        print("[PASS] Authenticated MCP connection")

        # Test 2: Dynamic tool discovery
        tools = await client.list_tools()

        tool_names = {tool.name for tool in tools}

        assert EXPECTED_TOOLS.issubset(tool_names)

        print(f"\nDiscovered tools: {len(tools)}")

        for name in sorted(tool_names):
            print(f"  - {name}")

        print("[PASS] Dynamic tool discovery")

        # Test 3: Tool schema discovery
        search_tool = next(tool for tool in tools if tool.name == "search_restaurants")

        schema = search_tool.inputSchema

        assert schema["type"] == "object"

        assert {
            "max_price",
            "min_spice",
            "max_eta_minutes",
            "additional_allergens",
        }.issubset(schema["properties"])

        print("\nSearch tool schema:")
        print(json.dumps(schema, indent=4))

        print("[PASS] Tool schema discovery")

        # Test 4: Execute an actual MCP tool
        result = await client.call_tool("view_cart")

        envelope = client.extract_result(result)

        assert envelope["success"]
        assert envelope["data"] is not None
        assert envelope["data"]["total_quantity"] == 0

        print("\n[PASS] MCP tool execution")
        print("[PASS] Structured result extraction")
        print("[PASS] Fresh user cart is empty")

        # Test 5: Search with customer constraints
        result = await client.call_tool(
            "search_restaurants",
            {
                "max_price": 300,
                "min_spice": 3,
                "max_eta_minutes": 30,
                "additional_allergens": ["peanut"],
                "limit": 5,
            },
        )

        envelope = client.extract_result(result)

        assert envelope["success"]

        data = envelope["data"]

        assert data is not None

        results = data["results"]

        print(f"\nTotal matches: {data['total_matches']}")
        print(f"Returned results: {len(results)}")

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

        print("[PASS] Search tool execution")

        if results:
            print("[PASS] All returned dishes satisfy constraints")
        else:
            print(
                "[INFO] No eligible dishes currently available. "
                "Non-empty result validation not exercised."
            )

    # Test 6: Connection cleanup
    try:
        await client.list_tools()
    except MCPClientError:
        print("[PASS] Connection cleanup")
    else:
        raise AssertionError("Client remained connected after context exit.")

    elapsed = perf_counter() - start

    print(f"\nTotal execution time: {elapsed:.2f}s")

    print("\n" + "=" * 60)
    print("AGENT MCP CLIENT TEST PASSED")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
