"""Live smoke test of auth, real SSE tool traces, shared conversation and cart."""

import asyncio
import json

import httpx

from backend.app.core.config import settings


async def main():
    base_url = settings.MCP_SERVER_URL.removesuffix("/mcp")
    profile = {"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 500}
    async with httpx.AsyncClient(base_url=base_url, timeout=120) as client:
        rejected = await client.post("/api/agent/chat/stream", json={"message": "Show my cart"})
        assert rejected.status_code == 401
        print("[PASS] Unauthenticated chat rejected")

        response = await client.post("/api/eval/token", json=profile)
        response.raise_for_status()
        headers = {"Authorization": f"Bearer {response.json()['token']}"}
        cart = await client.get("/api/agent/cart", headers=headers)
        cart.raise_for_status()
        assert cart.json()["items"] == []
        print("[PASS] Live cart endpoint uses authenticated MCP")

        event = None
        final = None
        tools = []
        async with client.stream(
            "POST", "/api/agent/chat/stream", headers=headers,
            json={"message": "Show my current cart."},
        ) as stream:
            stream.raise_for_status()
            assert stream.headers["content-type"].startswith("text/event-stream")
            async for line in stream.aiter_lines():
                if line.startswith("event: "):
                    event = line.removeprefix("event: ")
                elif line.startswith("data: "):
                    payload = json.loads(line.removeprefix("data: "))
                    if event == "tool":
                        tools.append(payload["tool_name"])
                        print("TOOL:", payload["tool_name"], payload["success"])
                    elif event == "result":
                        final = payload
                        print("GENIE:", payload["message"])
                    elif event == "error":
                        raise RuntimeError(payload["message"])

        assert final is not None
        assert final["status"] == "completed", final.get("error_code")
        assert "view_cart" in tools, tools
        assert final["cart"]["items"] == []
        print("[PASS] Real SSE tool traces and final response")

        followup = await client.post("/api/agent/chat", headers=headers, json={
            "conversation_id": final["conversation_id"], "message": "Show my cart again.",
        })
        followup.raise_for_status()
        assert followup.json()["conversation_id"] == final["conversation_id"]
        print("[PASS] JSON and SSE share conversation state")

        response = await client.post("/api/eval/token", json=profile)
        response.raise_for_status()
        other_headers = {"Authorization": f"Bearer {response.json()['token']}"}
        forbidden = await client.post("/api/agent/chat", headers=other_headers, json={
            "conversation_id": final["conversation_id"], "message": "yes",
        })
        assert forbidden.status_code == 404, forbidden.text
        print("[PASS] Cross-user conversation access blocked")
        print("LIVE AGENT API TEST PASSED")


if __name__ == "__main__":
    asyncio.run(main())
