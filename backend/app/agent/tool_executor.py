import asyncio
import logging
from dataclasses import dataclass
from time import perf_counter
from typing import Any

from backend.app.agent.argument_validator import (
    ArgumentValidationError,
    ArgumentValidator,
)
from backend.app.agent.mcp_client import GenieMCPClient
from backend.app.agent.tool_registry import ToolRegistry

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ToolExecutionResult:
    """Structured result of an attempted tool execution."""

    tool_name: str
    success: bool
    executed: bool
    latency_ms: float
    data: Any = None
    error_code: str | None = None
    error_message: str | None = None
    outcome_unknown: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Convert the result into a serializable dictionary."""

        return {
            "tool_name": self.tool_name,
            "success": self.success,
            "executed": self.executed,
            "latency_ms": self.latency_ms,
            "data": self.data,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "outcome_unknown": self.outcome_unknown,
        }


class SafeToolExecutor:
    """Authorize, validate and execute model-generated MCP calls."""

    def __init__(
        self,
        registry: ToolRegistry,
        mcp_client: GenieMCPClient,
    ) -> None:
        self._validator = ArgumentValidator(registry)
        self._mcp_client = mcp_client

    @staticmethod
    def _elapsed_ms(started_at: float) -> float:
        return round(
            (perf_counter() - started_at) * 1000,
            2,
        )

    async def execute(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
    ) -> ToolExecutionResult:
        """Validate arguments before dispatching an MCP call."""

        started_at = perf_counter()

        try:
            validated_arguments = self._validator.validate(
                tool_name,
                arguments,
            )

        except ArgumentValidationError as exc:
            return ToolExecutionResult(
                tool_name=tool_name,
                success=False,
                executed=False,
                latency_ms=self._elapsed_ms(started_at),
                error_code=exc.code,
                error_message=str(exc),
            )

        try:
            result = await self._mcp_client.call_tool(
                tool_name,
                validated_arguments,
            )

            envelope = self._mcp_client.extract_result(result)

            if not envelope["success"]:
                return ToolExecutionResult(
                    tool_name=tool_name,
                    success=False,
                    executed=True,
                    latency_ms=self._elapsed_ms(started_at),
                    error_code="MCP_TOOL_ERROR",
                    error_message=("The MCP server rejected the tool call."),
                    data=envelope["content"],
                )

            return ToolExecutionResult(
                tool_name=tool_name,
                success=True,
                executed=True,
                latency_ms=self._elapsed_ms(started_at),
                data=envelope["data"],
            )

        except asyncio.CancelledError:
            raise

        # Intentional exception boundary for remote MCP execution.
        # A failed response does not guarantee that a mutation failed.
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "MCP execution failed: %s",
                type(exc).__name__,
            )

            return ToolExecutionResult(
                tool_name=tool_name,
                success=False,
                executed=True,
                latency_ms=self._elapsed_ms(started_at),
                error_code="MCP_EXECUTION_ERROR",
                error_message=(
                    "Tool execution could not be verified. "
                    "Check the current state before retrying."
                ),
                outcome_unknown=True,
            )
