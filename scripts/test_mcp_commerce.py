import asyncio
from contextlib import asynccontextmanager
from decimal import Decimal

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

BASE_URL = "http://127.0.0.1:8000"
MCP_URL = f"{BASE_URL}/mcp"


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


@asynccontextmanager
async def connect_mcp(token: str):
    headers = {"Authorization": f"Bearer {token}"}

    async with (
        streamablehttp_client(
            MCP_URL,
            headers=headers,
        ) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        yield session


async def call_tool(
    session: ClientSession,
    name: str,
    arguments: dict | None = None,
) -> dict:
    result = await session.call_tool(
        name,
        arguments=arguments or {},
    )

    if result.isError:
        raise AssertionError(f"{name} failed: {result.content}")

    if result.structuredContent is None:
        raise AssertionError(f"{name} returned no structured content")

    return result.structuredContent


async def expect_rejection(
    session: ClientSession,
    name: str,
    arguments: dict,
    expected_code: str,
) -> None:
    result = await session.call_tool(
        name,
        arguments=arguments,
    )

    assert result.isError, f"{name} unexpectedly succeeded"

    assert expected_code in str(result.content), (
        f"Expected {expected_code}, received {result.content}"
    )

    print(f"[PASS] Rejected: {expected_code}")


async def main():
    print("=" * 60)
    print("TWIGGY GENIE - MCP COMMERCE INTEGRATION")
    print("=" * 60)

    token_a = await create_eval_token()
    token_b = await create_eval_token()

    assert token_a != token_b

    print("[PASS] Two independent evaluation users created")

    async with (
        connect_mcp(token_a) as user_a,
        connect_mcp(token_b) as user_b,
    ):
        print("[PASS] Both MCP sessions authenticated")

        cart_a = await call_tool(user_a, "view_cart")
        cart_b = await call_tool(user_b, "view_cart")

        assert cart_a["total_quantity"] == 0
        assert cart_b["total_quantity"] == 0

        print("[PASS] Both users have empty carts")

        search = await call_tool(
            user_a,
            "search_restaurants",
            {
                "max_price": 250,
                "limit": 10,
            },
        )

        candidates = search["results"]

        if not candidates:
            raise RuntimeError(
                "No eligible dishes currently available. "
                "Commerce integration cannot continue."
            )

        dish = candidates[0]

        dish_id = dish["dish_id"]
        restaurant_id = dish["restaurant_id"]
        price = Decimal(str(dish["price"]))

        assert dish["veg_type"] == "veg"
        assert "peanut" not in dish["allergens"]
        assert dish["city"] == "Bengaluru"
        assert price <= 250

        print("[PASS] Eligible dish discovered")
        print(f"       Dish: {dish['dish_name']}")
        print(f"       Price: INR {price}")
        print(f"       Restaurant: {dish['restaurant_name']}")

        menu = await call_tool(
            user_a,
            "get_menu",
            {
                "restaurant_id": restaurant_id,
                "max_price": 250,
            },
        )

        assert menu["results"]

        assert all(item["restaurant_id"] == restaurant_id for item in menu["results"])

        print("[PASS] Restaurant menu retrieved")

        cart = await call_tool(
            user_a,
            "add_to_cart",
            {
                "dish_id": dish_id,
                "quantity": 1,
            },
        )

        assert cart["total_quantity"] == 1
        assert Decimal(str(cart["total"])) == price

        print("[PASS] Dish added to cart")

        cart_b = await call_tool(user_b, "view_cart")

        assert cart_b["total_quantity"] == 0

        print("[PASS] Cross-user cart isolation")

        cart = await call_tool(
            user_a,
            "update_cart",
            {
                "dish_id": dish_id,
                "quantity": 2,
            },
        )

        assert cart["total_quantity"] == 2
        assert Decimal(str(cart["total"])) == price * 2

        print("[PASS] Cart quantity updated")

        cart = await call_tool(
            user_a,
            "remove_from_cart",
            {"dish_id": dish_id},
        )

        assert cart["total_quantity"] == 0

        print("[PASS] Dish removed from cart")

        await call_tool(
            user_a,
            "add_to_cart",
            {
                "dish_id": dish_id,
                "quantity": 1,
            },
        )

        preview = await call_tool(
            user_a,
            "preview_order",
            {"max_total": 500},
        )

        confirmation_id = preview["confirmation_id"]

        assert confirmation_id
        assert Decimal(str(preview["total"])) == price
        assert preview["requires_reconfirmation"] is False

        print("[PASS] Secure order preview generated")

        await expect_rejection(
            user_a,
            "place_order",
            {
                "confirmation_id": confirmation_id,
                "confirmed": False,
            },
            "CONFIRMATION_REQUIRED",
        )

        await expect_rejection(
            user_b,
            "place_order",
            {
                "confirmation_id": confirmation_id,
                "confirmed": True,
            },
            "INVALID_CONFIRMATION",
        )

        order = await call_tool(
            user_a,
            "place_order",
            {
                "confirmation_id": confirmation_id,
                "confirmed": True,
            },
        )

        order_id = order["id"]

        assert order["status"] == "PLACED"
        assert Decimal(str(order["total"])) == price

        print("[PASS] Confirmed order placed")

        tracked = await call_tool(
            user_a,
            "track_order",
            {"order_id": order_id},
        )

        assert tracked["id"] == order_id

        print("[PASS] Order tracking successful")

        cancelled = await call_tool(
            user_a,
            "cancel_order",
            {"order_id": order_id},
        )

        assert cancelled["status"] == "CANCELLED"

        print("[PASS] Order cancelled")

        await expect_rejection(
            user_a,
            "place_order",
            {
                "confirmation_id": confirmation_id,
                "confirmed": True,
            },
            "CONFIRMATION_USED",
        )

        await expect_rejection(
            user_b,
            "track_order",
            {"order_id": order_id},
            "ORDER_NOT_FOUND",
        )

        await expect_rejection(
            user_b,
            "cancel_order",
            {"order_id": order_id},
            "ORDER_NOT_FOUND",
        )

        cart_a = await call_tool(user_a, "view_cart")

        assert cart_a["total_quantity"] == 0

        print("[PASS] Cart cleared after checkout")

    print("\n" + "=" * 60)
    print("MCP COMMERCE INTEGRATION TEST PASSED")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
