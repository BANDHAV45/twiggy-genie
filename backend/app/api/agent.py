"""Authenticated web access to the same Genie agent and MCP tools."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import suppress
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.app.agent.contracts import AgentRequest, AgentResponse, ToolTrace
from backend.app.agent.conversation import ConversationError
from backend.app.agent.conversation_manager import ConversationManager
from backend.app.agent.customer_context import CustomerContext
from backend.app.agent.mcp_client import GenieMCPClient
from backend.app.agent.orchestrator import AgentOrchestrator
from backend.app.agent.trace_events import listen_for_tools
from backend.app.database.connection import get_db
from backend.app.services.auth_service import AuthenticationError, get_authenticated_user

router = APIRouter(prefix="/api/agent", tags=["Genie"])
logger = logging.getLogger(__name__)
bearer = HTTPBearer(auto_error=False)

# Both routes MUST use the same instance, so an approval on one route
# can continue a preview created through the other.
agent = AgentOrchestrator(ConversationManager())


def authenticated_customer(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Annotated[Session, Depends(get_db)],
) -> CustomerContext:
    if credentials is None:
        raise HTTPException(
            status_code=401,
            detail="A valid bearer token is required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        user = get_authenticated_user(db, credentials.credentials)
        return CustomerContext.from_authenticated_user(user, credentials.credentials)
    except (AuthenticationError, ConversationError) as exc:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


Customer = Annotated[CustomerContext, Depends(authenticated_customer)]


def sse(event: str, payload: dict[str, Any]) -> str:
    """Serialize an event as one complete UTF-8 SSE record."""
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False, allow_nan=False)}\n\n"


@router.post("/chat", response_model=AgentResponse)
async def chat(request: AgentRequest, customer: Customer) -> AgentResponse:
    try:
        return await agent.run(request, customer)
    except ConversationError as exc:
        raise HTTPException(status_code=404, detail="Conversation not found") from exc


async def chat_events(
    request: AgentRequest, customer: Customer
) -> AsyncIterator[str]:
    events: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue()

    def on_tool(trace: ToolTrace) -> None:
        events.put_nowait(("tool", trace.model_dump(mode="json")))

    async def execute_turn() -> None:
        try:
            with listen_for_tools(on_tool):
                result = await agent.run(request, customer)
            events.put_nowait(("result", result.model_dump(mode="json")))
        except ConversationError:
            events.put_nowait(("error", {"code": "CONVERSATION_NOT_FOUND",
                                         "message": "Conversation not found."}))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Streaming agent failed: %s", type(exc).__name__)
            events.put_nowait(("error", {"code": "AGENT_EXECUTION_ERROR",
                                         "message": "Genie could not finish. Check your cart or orders before retrying."}))

    task = asyncio.create_task(execute_turn())
    try:
        yield sse("start", {"message": "Genie is working on your request."})
        while True:
            try:
                event, payload = await asyncio.wait_for(events.get(), timeout=12)
            except asyncio.TimeoutError:
                yield ": heartbeat\n\n"
                continue
            yield sse(event, payload)
            if event in {"result", "error"}:
                break
    finally:
        if not task.done():
            task.cancel()
        with suppress(asyncio.CancelledError):
            await task


@router.post("/chat/stream")
async def stream_chat(request: AgentRequest, customer: Customer) -> StreamingResponse:
    return StreamingResponse(
        chat_events(request, customer),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


async def read_mcp(
    customer: CustomerContext, name: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    """Read-only MCP bridge for UI state. Never changes carts or orders."""
    if name not in {"view_cart", "track_order"}:
        raise ValueError("Unsupported UI read tool")
    client = GenieMCPClient(customer.access_token.get_secret_value())
    try:
        async with client.connect():
            result = client.extract_result(await client.call_tool(name, arguments))
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("UI MCP read failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Commerce service unavailable") from exc
    if result["success"] is not True or not isinstance(result.get("data"), dict):
        raise HTTPException(status_code=404, detail="Requested resource unavailable")
    return result["data"]


@router.get("/cart")
async def live_cart(customer: Customer) -> dict[str, Any]:
    return await read_mcp(customer, "view_cart", {})


@router.get("/orders/{order_id}")
async def live_order(order_id: str, customer: Customer) -> dict[str, Any]:
    return await read_mcp(customer, "track_order", {"order_id": order_id})


async def order_events(
    order_id: str, customer: Customer, initial: dict[str, Any]
) -> AsyncIterator[str]:
    current = initial
    previous: str | None = None
    # End after ten minutes; the UI may reconnect with the same order ID.
    for _ in range(200):
        status = str(current.get("status", "UNKNOWN"))
        if status != previous:
            yield sse("order", current)
            previous = status
        else:
            yield ": heartbeat\n\n"
        if status in {"DELIVERED", "CANCELLED"}:
            yield sse("done", {"status": status})
            return
        await asyncio.sleep(3)
        try:
            current = await read_mcp(customer, "track_order", {"order_id": order_id})
        except HTTPException:
            yield sse("error", {"message": "Order tracking unavailable. Reconnect to retry."})
            return
    yield sse("done", {"status": previous, "reconnect": True})


@router.get("/orders/{order_id}/stream")
async def stream_order(order_id: str, customer: Customer) -> StreamingResponse:
    # Verify ownership before sending a 200 SSE response.
    initial = await read_mcp(customer, "track_order", {"order_id": order_id})
    return StreamingResponse(
        order_events(order_id, customer, initial),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )
