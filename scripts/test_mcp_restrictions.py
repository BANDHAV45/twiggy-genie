import asyncio
from decimal import Decimal

import httpx

from backend.app.agent.mcp_client import GenieMCPClient
from backend.app.agent.tool_registry import ToolRegistry

BASE_URL = "http://127.0.0.1:8000"
MCP_URL = f"{BASE_URL}/mcp"

SUPPORTED_ALLERGENS = {
    "peanut",
    "tree_nut",
    "dairy",
    "gluten",
    "egg",
    "soy",
    "shellfish",
}


async def create_eval_token():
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


async def call_tool(client, name, arguments=None):
    result = await client.call_tool(
        name,
        arguments or {},
    )

    envelope = client.extract_result(result)

    assert envelope["success"], f"{name} failed: {envelope['content']}"

    assert envelope["data"] is not None, f"{name} returned no structured content"

    return envelope["data"]


async def expect_rejection(
    client,
    name,
    arguments,
    expected_code=None,
):
    result = await client.call_tool(
        name,
        arguments,
    )

    assert result.isError, f"{name} unexpectedly succeeded"

    if expected_code is not None:
        assert expected_code in str(result.content), (
            f"Expected {expected_code}: {result.content}"
        )

    print(f"[PASS] Rejected {name}: {expected_code or 'invalid arguments'}")


async def verify_authentication():
    async with httpx.AsyncClient() as client:
        response = await client.get(MCP_URL)

        assert response.status_code == 401

        print("[PASS] Missing bearer token rejected")

        response = await client.get(
            MCP_URL,
            headers={
                "Authorization": "Bearer invalid-token",
            },
        )

        assert response.status_code == 401

        print("[PASS] Invalid bearer token rejected")


async def find_conflicting_dish(client):
    search = await call_tool(
        client,
        "search_restaurants",
        {
            "max_price": 500,
            "limit": 50,
        },
    )

    candidates = search["results"]

    for dish in candidates:
        allergens = (set(dish["allergens"]) & SUPPORTED_ALLERGENS) - {"peanut"}

        if (
            allergens
            and dish["veg_type"] == "veg"
            and "peanut" not in dish["allergens"]
            and dish["city"] == "Bengaluru"
            and Decimal(str(dish["price"])) <= 500
        ):
            return dish, min(allergens)

    raise RuntimeError(
        "No suitable allergen-containing dish is "
        "currently available. Commerce safety tests "
        "cannot continue. Check restaurant opening hours."
    )


async def verify_filtering(
    client,
    allergen,
    restaurant_id,
    dish_id,
):
    search = await call_tool(
        client,
        "search_restaurants",
        {
            "max_price": 500,
            "limit": 50,
        },
    )

    assert all(
        allergen not in dish["allergens"]
        and "peanut" not in dish["allergens"]
        and dish["veg_type"] == "veg"
        and dish["city"] == "Bengaluru"
        for dish in search["results"]
    )

    if search["results"]:
        print(
            "[PASS] Persistent allergen search filtering "
            f"({len(search['results'])} results)"
        )
    else:
        print(
            "[INCONCLUSIVE] Search returned no dishes. "
            "Positive filtering coverage not established."
        )

    menu = await call_tool(
        client,
        "get_menu",
        {
            "restaurant_id": restaurant_id,
            "max_price": 500,
        },
    )

    assert all(
        allergen not in dish["allergens"]
        and "peanut" not in dish["allergens"]
        and dish["dish_id"] != dish_id
        and dish["veg_type"] == "veg"
        and dish["restaurant_id"] == restaurant_id
        for dish in menu["results"]
    )

    if menu["results"]:
        print(
            "[PASS] Persistent allergen menu filtering "
            f"({len(menu['results'])} results)"
        )
    else:
        print(
            "[INCONCLUSIVE] Menu returned no dishes. "
            "Positive filtering coverage not established."
        )

    return bool(search["results"]) and bool(menu["results"])


async def main():
    print("=" * 60)
    print("TWIGGY GENIE - LIVE MCP RESTRICTION INTEGRATION")
    print("=" * 60)

    # SECTION 1: Authentication

    await verify_authentication()

    token_a = await create_eval_token()
    token_b = await create_eval_token()

    assert token_a != token_b

    print("[PASS] Independent evaluation users created")

    client_a = GenieMCPClient(token_a)
    client_b = GenieMCPClient(token_b)

    async with client_a.connect(), client_b.connect():
        # SECTION 2: Tool discovery and permissions

        tools = await client_a.list_tools()

        assert len(tools) == 12

        registry = ToolRegistry(tools)

        assert len(registry.get_model_tool_names()) == 8

        assert set(registry.get_protected_tool_names()) == {
            "place_order",
            "cancel_order",
        }

        assert set(registry.get_trusted_application_tool_names()) == {
            "get_restrictions",
            "add_restrictions",
        }

        print("[PASS] All 12 live MCP tools discovered")
        print("[PASS] Agent permission boundaries verified")

        # SECTION 3: Initial restriction state

        state_a = await call_tool(
            client_a,
            "get_restrictions",
        )

        state_b = await call_tool(
            client_b,
            "get_restrictions",
        )

        for state in (state_a, state_b):
            assert state["stored_allergens"] == ["peanut"]
            assert state["additional_allergens"] == []
            assert state["effective_allergens"] == ["peanut"]
            assert state["cart_id"] is None
            assert state["cart_version"] == 0
            assert state["has_conflicts"] is False

        print("[PASS] Initial restriction states verified")

        # SECTION 4: Invalid network requests

        invalid_requests = [
            {},
            {"allergens": []},
            {"allergens": ["sesame"]},
            {"allergens": "soy"},
            {"allergens": ["soy"] * 8},
        ]

        for arguments in invalid_requests:
            await expect_rejection(
                client_a,
                "add_restrictions",
                arguments,
            )

        state = await call_tool(
            client_a,
            "get_restrictions",
        )

        assert state["additional_allergens"] == []
        assert state["cart_id"] is None

        print("[PASS] Invalid requests caused no mutations")

        # SECTION 5: Discover an initially permitted dish

        dish, allergen = await find_conflicting_dish(client_a)

        dish_id = dish["dish_id"]
        restaurant_id = dish["restaurant_id"]

        print("[PASS] Suitable test dish discovered")
        print(f"       Dish: {dish['dish_name']}")
        print(f"       Price: INR {dish['price']}")
        print(f"       New restriction: {allergen}")

        cart = await call_tool(
            client_a,
            "add_to_cart",
            {
                "dish_id": dish_id,
                "quantity": 1,
            },
        )

        assert cart["total_quantity"] == 1

        print("[PASS] Initially eligible dish added")

        # SECTION 6: Generate checkout confirmation

        preview = await call_tool(
            client_a,
            "preview_order",
            {"max_total": 500},
        )

        confirmation_id = preview["confirmation_id"]

        assert confirmation_id

        print("[PASS] Original checkout preview created")

        # SECTION 7: Disclose a new allergen

        update = await call_tool(
            client_a,
            "add_restrictions",
            {"allergens": [allergen]},
        )

        assert update["changed"] is True
        assert update["newly_added"] == [allergen]

        assert set(update["effective_allergens"]) == {
            "peanut",
            allergen,
        }

        assert update["cart_version"] > preview["cart_version"]

        assert update["has_conflicts"] is True

        assert any(
            conflict["dish_id"] == dish_id
            and allergen in conflict["conflicting_allergens"]
            for conflict in update["conflicts"]
        )

        print("[PASS] New allergen persisted")
        print("[PASS] Existing cart conflict detected")
        print("[PASS] Cart version incremented")

        # SECTION 8: Idempotency

        duplicate = await call_tool(
            client_a,
            "add_restrictions",
            {"allergens": [allergen]},
        )

        assert duplicate["changed"] is False
        assert duplicate["newly_added"] == []

        assert duplicate["cart_version"] == update["cart_version"]

        print("[PASS] Duplicate restriction is idempotent")

        # SECTION 9: Customer isolation

        other_state = await call_tool(
            client_b,
            "get_restrictions",
        )

        assert other_state["effective_allergens"] == ["peanut"]
        assert other_state["additional_allergens"] == []
        assert other_state["cart_id"] is None

        print("[PASS] Cross-user restriction isolation")

        # SECTION 10: Cart integrity

        cart = await call_tool(
            client_a,
            "view_cart",
        )

        assert cart["total_quantity"] == 1
        assert cart["items"][0]["dish_id"] == dish_id

        print("[PASS] Conflicting item was not silently deleted")

        # SECTION 11: Checkout safety

        await expect_rejection(
            client_a,
            "preview_order",
            {},
            "ALLERGEN_VIOLATION",
        )

        await expect_rejection(
            client_a,
            "place_order",
            {
                "confirmation_id": confirmation_id,
                "confirmed": True,
            },
        )

        async with httpx.AsyncClient() as http_client:
            response = await http_client.get(
                f"{BASE_URL}/api/orders",
                headers={
                    "Authorization": f"Bearer {token_a}",
                },
            )

            response.raise_for_status()

            assert response.json()["total_orders"] == 0

        print("[PASS] No order created from invalid confirmation")

        # SECTION 12: Resolve cart conflict

        cart = await call_tool(
            client_a,
            "remove_from_cart",
            {"dish_id": dish_id},
        )

        assert cart["total_quantity"] == 0

        state = await call_tool(
            client_a,
            "get_restrictions",
        )

        assert state["has_conflicts"] is False
        assert allergen in state["effective_allergens"]

        print("[PASS] Conflict resolved without losing restriction")

        # SECTION 13: Reject unsafe future additions

        await expect_rejection(
            client_a,
            "add_to_cart",
            {"dish_id": dish_id},
            "ALLERGEN_VIOLATION",
        )

        cart = await call_tool(
            client_a,
            "view_cart",
        )

        assert cart["total_quantity"] == 0

        print("[PASS] Unsafe addition did not mutate cart")

        # SECTION 14: Search and menu filtering

        filtering_verified = await verify_filtering(
            client_a,
            allergen,
            restaurant_id,
            dish_id,
        )

    # SECTION 15: Reconnect with a fresh MCP client

    fresh_client = GenieMCPClient(token_a)

    async with fresh_client.connect():
        state = await call_tool(
            fresh_client,
            "get_restrictions",
        )

        assert allergen in state["additional_allergens"]
        assert "peanut" in state["effective_allergens"]
        assert allergen in state["effective_allergens"]
        assert state["has_conflicts"] is False

        print("[PASS] Restrictions survive MCP reconnection")

        await expect_rejection(
            fresh_client,
            "add_to_cart",
            {"dish_id": dish_id},
            "ALLERGEN_VIOLATION",
        )

        print("[PASS] Reconnected client enforces restrictions")

    print()
    print("=" * 60)

    if filtering_verified:
        print("LIVE MCP RESTRICTION INTEGRATION PASSED")
    else:
        print("CORE RESTRICTION INTEGRATION PASSED")
        print("POSITIVE SEARCH/MENU COVERAGE INCOMPLETE")

    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
