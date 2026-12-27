"""Run a non-ordering end-to-end REST/UI/MCP check against a deployment."""
import argparse
import asyncio
from decimal import Decimal
from urllib.parse import urlparse

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

TOOLS = {
    "search_restaurants", "get_menu", "view_cart", "add_to_cart",
    "update_cart", "remove_from_cart", "preview_order", "place_order",
    "track_order", "cancel_order", "get_restrictions", "add_restrictions",
}


def check(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


async def smoke(base_url: str) -> None:
    base = base_url.rstrip("/")
    parsed = urlparse(base)
    check(parsed.scheme == "https" or (
        parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    ), "Use HTTPS for a remote smoke test.")
    check(not parsed.path and not parsed.query and not parsed.fragment and not parsed.username,
          "Supply the base origin only, not an endpoint or credentials.")
    async with httpx.AsyncClient(base_url=base, timeout=90) as client:
        health = await client.get("/health")
        check(health.status_code == 200 and health.json().get("status") == "healthy",
              "Health endpoint failed.")
        print("[PASS] Health endpoint")
        ui = await client.get("/genie/")
        check(ui.status_code == 200 and "text/html" in ui.headers.get("content-type", ""),
              "Frontend missing; build frontend/dist before serving.")
        print("[PASS] Frontend served")
        unauthorized = await client.get("/mcp")
        check(unauthorized.status_code == 401, "Unauthenticated MCP request was not rejected.")
        print("[PASS] Unauthenticated MCP rejected")
        response = await client.post("/api/eval/token", json={
            "city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500,
        })
        response.raise_for_status()
        headers = {"Authorization": f"Bearer {response.json()['token']}"}
        me = await client.get("/api/auth/me", headers=headers)
        me.raise_for_status()
        print("[PASS] Fresh authenticated evaluation profile")

    async with streamablehttp_client(f"{base}/mcp", headers=headers) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            check({tool.name for tool in tools.tools} == TOOLS,
                  "MCP tool registration differs from expected 12 tools.")
            print("[PASS] Remote MCP initialized; all 12 tools discovered")
            cart = await session.call_tool("view_cart", arguments={})
            check(not cart.isError and cart.structuredContent is not None, "MCP cart failed.")
            check(cart.structuredContent["total_quantity"] == 0, "Fresh cart not empty.")
            print("[PASS] Authenticated MCP cart")
            search = await session.call_tool("search_restaurants", arguments={
                "max_price": 300, "min_spice": 3, "max_eta_minutes": 45,
                "additional_allergens": ["peanut"], "limit": 5,
            })
            check(not search.isError and search.structuredContent is not None, "MCP search failed.")
            results = search.structuredContent["results"]
            for dish in results:
                check(dish["city"] == "Bengaluru" and dish["veg_type"] == "veg"
                      and "peanut" not in dish["allergens"]
                      and Decimal(str(dish["price"])) <= 300
                      and dish["spice_level"] >= 3 and dish["eta_minutes"] <= 45,
                      "Returned dish violated requested constraints.")
            if results:
                print(f"[PASS] {len(results)} dishes respect catalogue constraints")
            else:
                print("[INCONCLUSIVE] No matches at current IST; positive search filtering not exercised.")
    print("REMOTE CONNECTIVITY SMOKE TEST PASSED (no order placed)")
    if not results:
        print("Re-run during restaurant hours for positive catalogue coverage.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    asyncio.run(smoke(parser.parse_args().base_url))
