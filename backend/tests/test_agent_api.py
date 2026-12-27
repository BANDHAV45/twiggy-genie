"""API-level regression tests without Gemini or a running MCP server."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.agent.contracts import AgentResponse, ToolTrace
from backend.app.agent.conversation import ConversationError
from backend.app.agent.orchestrator import wants_checkout
from backend.app.agent.trace_events import emit_tool_trace
from backend.app.api import agent as agent_api
from backend.app.database.connection import get_db


@pytest.fixture
def api_client():
    application = FastAPI()
    application.include_router(agent_api.router)
    application.dependency_overrides[get_db] = lambda: None
    with TestClient(application) as client:
        yield client, application


def test_chat_requires_bearer(api_client):
    client, _ = api_client
    response = client.post("/api/agent/chat", json={"message": "Show my cart"})
    assert response.status_code == 401


def test_stream_requires_bearer(api_client):
    client, _ = api_client
    response = client.post("/api/agent/chat/stream", json={"message": "Show my cart"})
    assert response.status_code == 401


def authorize(application):
    application.dependency_overrides[agent_api.authenticated_customer] = (
        lambda: SimpleNamespace(user_id="customer-a")
    )


def test_shared_agent_json_response(api_client, monkeypatch):
    client, application = api_client
    authorize(application)
    mock = AsyncMock(return_value=AgentResponse(
        conversation_id="conversation-a", status="approval_required",
        message="Review your order.", preview={"total": "92.00"},
        approval_stage="first",
    ))
    monkeypatch.setattr(agent_api.agent, "run", mock)
    result = client.post("/api/agent/chat", json={"message": "Order dosa"})
    assert result.status_code == 200
    assert result.json()["status"] == "approval_required"
    assert result.json()["preview"]["total"] == "92.00"
    mock.assert_awaited_once()


def test_cross_user_conversation_rejected(api_client, monkeypatch):
    client, application = api_client
    authorize(application)
    monkeypatch.setattr(agent_api.agent, "run", AsyncMock(side_effect=ConversationError("not found")))
    result = client.post("/api/agent/chat", json={"message": "yes", "conversation_id": "other-user"})
    assert result.status_code == 404


def test_sse_emits_tool_then_result(api_client, monkeypatch):
    client, application = api_client
    authorize(application)

    async def fake_run(request, customer):
        emit_tool_trace(ToolTrace(
            tool_name="view_cart", arguments={}, success=True,
            executed=True, latency_ms=10,
        ))
        return AgentResponse(
            conversation_id="conversation-a", status="completed",
            message="Your cart is empty.",
        )

    monkeypatch.setattr(agent_api.agent, "run", fake_run)
    result = client.post("/api/agent/chat/stream", json={"message": "Show my cart"})
    assert result.status_code == 200
    assert result.headers["content-type"].startswith("text/event-stream")
    assert result.text.index("event: start") < result.text.index("event: tool")
    assert result.text.index("event: tool") < result.text.index("event: result")
    assert "view_cart" in result.text
    assert "Your cart is empty." in result.text


def test_sse_cross_user_is_error(api_client, monkeypatch):
    client, application = api_client
    authorize(application)
    monkeypatch.setattr(agent_api.agent, "run", AsyncMock(side_effect=ConversationError("not found")))
    result = client.post("/api/agent/chat/stream", json={"message": "yes", "conversation_id": "other-user"})
    assert "event: error" in result.text
    assert "CONVERSATION_NOT_FOUND" in result.text
    assert "event: result" not in result.text


def test_live_cart_reads_only_mcp(api_client, monkeypatch):
    client, application = api_client
    authorize(application)
    read = AsyncMock(return_value={"items": [], "total": "0"})
    monkeypatch.setattr(agent_api, "read_mcp", read)
    result = client.get("/api/agent/cart")
    assert result.status_code == 200
    assert result.json()["items"] == []
    assert read.await_args.args[1:] == ("view_cart", {})


def test_delivered_order_stream_terminates(api_client, monkeypatch):
    client, application = api_client
    authorize(application)
    read = AsyncMock(return_value={"id": "order-a", "status": "DELIVERED"})
    monkeypatch.setattr(agent_api, "read_mcp", read)
    result = client.get("/api/agent/orders/order-a/stream")
    assert result.status_code == 200
    assert "event: order" in result.text
    assert "event: done" in result.text
    assert "DELIVERED" in result.text
    assert read.await_args.args[1:] == ("track_order", {"order_id": "order-a"})


@pytest.mark.parametrize("message,expected", [
    ("order one pani puri and show the checkout preview", True),
    ("checkout", True),
    ("check out", True),
    ("don't order anything", False),
    ("show my order status", False),
])
def test_checkout_intent_regression(message, expected):
    assert wants_checkout(message) is expected
