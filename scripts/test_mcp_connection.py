import asyncio
import json

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

BASE_URL = "http://127.0.0.1:8000"
MCP_URL = f"{BASE_URL}/mcp"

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
    async with httpx.AsyncClient() as client:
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


async def main():
    print("=" * 60)
    print("TWIGGY GENIE - MCP INTEGRATION TEST")
    print("=" * 60)

    async with httpx.AsyncClient() as client:
        response = await client.get(
            MCP_URL,
            headers={
                "Authorization": "Bearer invalid-token",
            },
        )

        assert response.status_code == 401
        print("[PASS] Invalid token rejected")

    token = await create_eval_token()

    print("[PASS] Evaluation token generated")

    headers = {
        "Authorization": f"Bearer {token}",
    }

    async with (
        streamablehttp_client(
            MCP_URL,
            headers=headers,
        ) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        initialization = await session.initialize()

        print("[PASS] MCP connection established")
        print(
            "Protocol version:",
            initialization.protocolVersion,
        )

        tools = await session.list_tools()

        actual_tools = {tool.name for tool in tools.tools}

        assert actual_tools == EXPECTED_TOOLS, (
            f"Missing: {EXPECTED_TOOLS - actual_tools}; "
            f"Unexpected: {actual_tools - EXPECTED_TOOLS}"
        )

        print("[PASS] All 10 tools discovered")

        for index, name in enumerate(
            sorted(actual_tools),
            start=1,
        ):
            print(f"  {index}. {name}")

        print("\nTesting view_cart...")

        cart = await session.call_tool(
            "view_cart",
            arguments={},
        )

        assert not cart.isError, str(cart.content)

        cart_data = cart.structuredContent

        assert cart_data is not None
        assert cart_data["total_quantity"] == 0

        print("[PASS] Fresh user cart is empty")
        print(
            json.dumps(
                cart_data,
                indent=2,
                default=str,
            )
        )

        print("\nTesting search_restaurants...")

        search = await session.call_tool(
            "search_restaurants",
            arguments={
                "max_price": 300,
                "min_spice": 3,
                "max_eta_minutes": 30,
                "additional_allergens": ["peanut"],
                "limit": 5,
            },
        )

        assert not search.isError, str(search.content)

        data = search.structuredContent
        assert data is not None

        results = data["results"]

        for dish in results:
            assert dish["city"] == "Bengaluru"
            assert dish["veg_type"] == "veg"
            assert "peanut" not in dish["allergens"]
            assert float(dish["price"]) <= 300
            assert dish["eta_minutes"] <= 30
            assert dish["spice_level"] >= 3

        print("[PASS] Search tool executed")

        print(
            json.dumps(
                data,
                indent=2,
                default=str,
            )
        )

        if results:
            print("[PASS] Returned dishes satisfy constraints")
        else:
            print(
                "[INFO] No eligible dishes currently available. "
                "Non-empty recommendation safety not tested."
            )

    print("\n" + "=" * 60)
    print("MCP CONNECTION SMOKE TEST PASSED")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
