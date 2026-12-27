
import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio

from backend.app.agent.mcp_client import GenieMCPClient
from backend.app.agent.tool_executor import (
    SafeToolExecutor,
    ToolExecutionResult,
)
from backend.app.agent.tool_registry import ToolRegistry
from backend.app.mcp.server import mcp


@pytest_asyncio.fixture
async def registry():
    tools = await mcp.list_tools()
    return ToolRegistry(tools)


@pytest.fixture
def mock_client():
    client = Mock(spec=GenieMCPClient)
    client.call_tool = AsyncMock()
    client.extract_result.return_value = {
        "success": True,
        "data": {"message": "Operation successful"},
        "content": [],
    }

    return client


@pytest.fixture
def executor(registry, mock_client):
    return SafeToolExecutor(registry, mock_client)


# ---------------------------------------------------------
# Successful tool execution: 8 tests
# ---------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool_name", "arguments"),
    [
        (
            "search_restaurants",
            {"max_price": 300, "min_spice": 3},
        ),
        (
            "get_menu",
            {"restaurant_id": "R001"},
        ),
        (
            "add_to_cart",
            {"dish_id": "D0001", "quantity": 2},
        ),
        ("view_cart", {}),
        (
            "update_cart",
            {"dish_id": "D0001", "quantity": 3},
        ),
        (
            "remove_from_cart",
            {"dish_id": "D0001"},
        ),
        (
            "preview_order",
            {"max_total": 500},
        ),
        (
            "track_order",
            {"order_id": "test-order-id"},
        ),
    ],
)
async def test_successful_execution(
    executor,
    mock_client,
    tool_name,
    arguments,
):
    result = await executor.execute(
        tool_name,
        arguments,
    )

    assert result.success is True
    assert result.executed is True
    assert result.outcome_unknown is False
    assert result.tool_name == tool_name
    assert result.error_code is None
    assert result.error_message is None
    assert result.data == {
        "message": "Operation successful",
    }

    mock_client.call_tool.assert_awaited_once_with(
        tool_name,
        arguments,
    )


# ---------------------------------------------------------
# Protected and unknown tools: 3 tests
# ---------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tool_name",
    [
        "place_order",
        "cancel_order",
        "delete_user",
    ],
)
async def test_unauthorized_tools_are_blocked(
    executor,
    mock_client,
    tool_name,
):
    result = await executor.execute(
        tool_name,
        {},
    )

    assert result.success is False
    assert result.executed is False
    assert result.error_code == "UNAUTHORIZED_TOOL"
    assert result.outcome_unknown is False

    mock_client.call_tool.assert_not_awaited()
    mock_client.extract_result.assert_not_called()


# ---------------------------------------------------------
# Invalid argument rejection: 6 tests
# ---------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tool_name", "arguments"),
    [
        (
            "search_restaurants",
            {"min_spice": 30},
        ),
        (
            "search_restaurants",
            {"max_price": -100},
        ),
        (
            "search_restaurants",
            {"additional_allergens": ["invalid"]},
        ),
        (
            "add_to_cart",
            {"dish_id": "D0001", "quantity": 0},
        ),
        (
            "add_to_cart",
            {},
        ),
        (
            "view_cart",
            {"user_id": "another-user"},
        ),
    ],
)
async def test_invalid_arguments_are_blocked(
    executor,
    mock_client,
    tool_name,
    arguments,
):
    result = await executor.execute(
        tool_name,
        arguments,
    )

    assert result.success is False
    assert result.executed is False
    assert result.outcome_unknown is False
    assert result.error_code == "SCHEMA_VALIDATION_FAILED"

    mock_client.call_tool.assert_not_awaited()
    mock_client.extract_result.assert_not_called()


# ---------------------------------------------------------
# MCP server rejection: 1 test
# ---------------------------------------------------------


@pytest.mark.asyncio
async def test_mcp_server_rejection(
    executor,
    mock_client,
):
    mock_client.extract_result.return_value = {
        "success": False,
        "data": None,
        "content": [
            {
                "type": "text",
                "text": "ALLERGEN_VIOLATION",
            },
        ],
    }

    result = await executor.execute(
        "add_to_cart",
        {"dish_id": "D0001", "quantity": 1},
    )

    assert result.success is False
    assert result.executed is True
    assert result.error_code == "MCP_TOOL_ERROR"
    assert result.outcome_unknown is False
    assert result.data == [
        {
            "type": "text",
            "text": "ALLERGEN_VIOLATION",
        },
    ]

    mock_client.call_tool.assert_awaited_once()


# ---------------------------------------------------------
# Execution failures: 3 tests
# ---------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error_type",
    [
        ConnectionError,
        TimeoutError,
        RuntimeError,
    ],
)
async def test_execution_failure(
    executor,
    mock_client,
    error_type,
):
    mock_client.call_tool.side_effect = error_type(
        "Sensitive internal error details",
    )

    result = await executor.execute(
        "add_to_cart",
        {"dish_id": "D0001", "quantity": 2},
    )

    assert result.success is False
    assert result.executed is True
    assert result.outcome_unknown is True
    assert result.error_code == "MCP_EXECUTION_ERROR"
    assert result.error_message is not None

    assert (
        "Sensitive internal error details"
        not in result.error_message
    )

    mock_client.call_tool.assert_awaited_once()


# ---------------------------------------------------------
# Async cancellation: 1 test
# ---------------------------------------------------------


@pytest.mark.asyncio
async def test_async_cancellation_is_propagated(
    executor,
    mock_client,
):
    mock_client.call_tool.side_effect = (
        asyncio.CancelledError()
    )

    with pytest.raises(asyncio.CancelledError):
        await executor.execute("view_cart", {})

    mock_client.call_tool.assert_awaited_once()


# ---------------------------------------------------------
# No automatic retries: 1 test
# ---------------------------------------------------------


@pytest.mark.asyncio
async def test_mutation_is_not_automatically_retried(
    executor,
    mock_client,
):
    mock_client.call_tool.side_effect = ConnectionError(
        "Connection lost after dispatch",
    )

    result = await executor.execute(
        "add_to_cart",
        {"dish_id": "D0001", "quantity": 2},
    )

    assert result.success is False
    assert result.outcome_unknown is True
    assert mock_client.call_tool.await_count == 1


# ---------------------------------------------------------
# Result serialization: 1 test
# ---------------------------------------------------------


def test_result_serialization():
    result = ToolExecutionResult(
        tool_name="view_cart",
        success=True,
        executed=True,
        latency_ms=12.5,
        data={"total": 200},
    )

    assert result.to_dict() == {
        "tool_name": "view_cart",
        "success": True,
        "executed": True,
        "latency_ms": 12.5,
        "data": {"total": 200},
        "error_code": None,
        "error_message": None,
        "outcome_unknown": False,
    }


# ---------------------------------------------------------
# Argument immutability: 1 test
# ---------------------------------------------------------


@pytest.mark.asyncio
async def test_original_arguments_are_not_modified(
    executor,
    mock_client,
):
    arguments = {
        "additional_allergens": ["peanut"],
    }

    async def mutate_arguments(
        tool_name,
        received_arguments,
    ):
        received_arguments[
            "additional_allergens"
        ].append("soy")

        return Mock()

    mock_client.call_tool.side_effect = mutate_arguments

    result = await executor.execute(
        "search_restaurants",
        arguments,
    )

    assert result.success is True
    assert arguments == {
        "additional_allergens": ["peanut"],
    }


# ---------------------------------------------------------
# Latency measurement: 1 test
# ---------------------------------------------------------


@pytest.mark.asyncio
async def test_execution_latency(
    executor,
):
    result = await executor.execute(
        "view_cart",
        {},
    )

    assert result.success is True
    assert isinstance(result.latency_ms, float)
    assert result.latency_ms >= 0
