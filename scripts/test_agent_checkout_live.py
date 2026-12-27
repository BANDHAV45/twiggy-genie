"""Exercise Genie with real Gemini, the authenticated MCP server and simulated orders."""

import asyncio
from decimal import Decimal

import httpx

from backend.app.agent.contracts import AgentRequest
from backend.app.agent.conversation_manager import ConversationManager
from backend.app.agent.customer_context import CustomerContext
from backend.app.agent.mcp_client import GenieMCPClient
from backend.app.agent.orchestrator import AgentOrchestrator
from backend.app.core.config import settings


async def main():
    base_url = settings.MCP_SERVER_URL.removesuffix("/mcp")
    profile = {"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500}
    async with httpx.AsyncClient(base_url=base_url, timeout=30) as http:
        response = await http.post("/api/eval/token", json=profile)
        response.raise_for_status()
        token = response.json()["token"]
        response = await http.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        response.raise_for_status()
        user_id = response.json()["id"]

    customer = CustomerContext(
        user_id=user_id, access_token=token, city="Bengaluru",
        diet="veg", stored_allergens=("peanut",), budget=Decimal(500),
    )
    client = GenieMCPClient(token)
    async with client.connect():
        raw = await client.call_tool("search_restaurants", {
            "max_price": 300, "additional_allergens": ["peanut"], "limit": 10,
        })
        search = client.extract_result(raw)
        assert search["success"], "MCP search failed"
        candidates = search["data"]["results"]
        if not candidates:
            raise RuntimeError("No eligible dishes are open right now; positive checkout not tested.")
        dish = candidates[0]

    agent = AgentOrchestrator(ConversationManager())
    text = (
        f"Order one {dish['dish_name']} from {dish['restaurant_name']} under 300 rupees. "
        "Add it to my cart and show the checkout preview."
    )
    result = await agent.run(AgentRequest(message=text), customer)
    print("Customer:", text)
    print("Genie:", result.message)
    print("Status:", result.status)
    print("Metrics:", result.metrics.model_dump())
    print("Tools:", [trace.tool_name for trace in result.tool_traces])
    assert result.status == "approval_required", result.error_code
    assert result.preview is not None
    assert result.order is None
    assert "confirmation_id" not in result.preview
    assert all(trace.tool_name != "place_order" for trace in result.tool_traces)
    assert Decimal(str(result.preview["total"])) <= 300
    assert result.preview["total_quantity"] == 1
    print("[PASS] Before approval: safe preview, no placed order")

    approved = await agent.run(AgentRequest(
        conversation_id=result.conversation_id, message="yes",
    ), customer)
    print("Genie:", approved.message)
    print("Status:", approved.status)
    assert approved.status == "completed", approved.error_code
    assert approved.order is not None
    assert approved.order["status"] == "PLACED"
    assert Decimal(str(approved.order["total"])) <= 300
    print("[PASS] After approval: simulated order placed")

    replay = await agent.run(AgentRequest(
        conversation_id=result.conversation_id, message="yes",
    ), customer)
    assert replay.order is None
    assert all(trace.tool_name != "place_order" for trace in replay.tool_traces)
    print("[PASS] Approval cannot be replayed")
    print("LIVE AGENT CHECKOUT TEST PASSED")


if __name__ == "__main__":
    asyncio.run(main())
