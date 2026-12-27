from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from google.genai import types

from backend.app.agent.history_manager import HistoryManager

MAX_TOOL_CALLS_PER_ITERATION = 5
MAX_TOOL_CALLS_PER_TURN = 20

ToolExecutionCallback = Callable[
    [str, dict[str, Any]],
    Awaitable[dict[str, Any]],
]


class ToolBatchError(Exception):
    """Raised when a tool batch cannot be processed safely."""

    def __init__(
        self,
        code: str,
        message: str,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ToolBatchResult:
    """Result of a sequential tool execution batch."""

    responses: list[types.Part]

    attempted_calls: int

    outcome_unknown: bool = False


class ToolBatchExecutor:
    """Execute multiple native function calls sequentially."""

    def __init__(
        self,
        max_calls_per_iteration: int = (MAX_TOOL_CALLS_PER_ITERATION),
        max_calls_per_turn: int = (MAX_TOOL_CALLS_PER_TURN),
    ) -> None:
        if type(max_calls_per_iteration) is not int or max_calls_per_iteration <= 0:
            raise ValueError("Iteration tool limit must be a positive integer.")

        if type(max_calls_per_turn) is not int or max_calls_per_turn <= 0:
            raise ValueError("Turn tool limit must be a positive integer.")

        self.max_calls_per_iteration = max_calls_per_iteration

        self.max_calls_per_turn = max_calls_per_turn

        self.history_manager = HistoryManager()

    def validate_batch(
        self,
        calls: list[types.FunctionCall],
        previous_tool_calls: int = 0,
    ) -> None:
        """Validate the complete batch before execution."""

        if type(previous_tool_calls) is not int or previous_tool_calls < 0:
            raise ToolBatchError(
                "INVALID_TOOL_COUNT",
                "Previous tool count is invalid.",
            )

        if not calls:
            raise ToolBatchError(
                "EMPTY_TOOL_BATCH",
                "No function calls were provided.",
            )

        if len(calls) > self.max_calls_per_iteration:
            raise ToolBatchError(
                "TOOL_BATCH_LIMIT",
                "Too many function calls in one reasoning iteration.",
            )

        if previous_tool_calls + len(calls) > self.max_calls_per_turn:
            raise ToolBatchError(
                "TURN_TOOL_LIMIT",
                "The customer turn exceeded its tool execution limit.",
            )

        seen_call_ids: set[str] = set()

        for call in calls:
            if not call.name or not call.name.strip():
                raise ToolBatchError(
                    "INVALID_TOOL_NAME",
                    "Function call name is missing.",
                )

            if call.args is not None and not isinstance(call.args, dict):
                raise ToolBatchError(
                    "INVALID_TOOL_ARGUMENTS",
                    "Function arguments must be an object.",
                )

            if call.id is not None:
                if not call.id.strip():
                    raise ToolBatchError(
                        "INVALID_CALL_ID",
                        "Function call ID is empty.",
                    )

                if call.id in seen_call_ids:
                    raise ToolBatchError(
                        "DUPLICATE_CALL_ID",
                        "Duplicate function call ID.",
                    )

                seen_call_ids.add(call.id)

    async def execute(
        self,
        calls: list[types.FunctionCall],
        execute_tool: ToolExecutionCallback,
        previous_tool_calls: int = 0,
    ) -> ToolBatchResult:
        """Execute a validated batch in its original order."""

        self.validate_batch(
            calls,
            previous_tool_calls,
        )

        responses: list[types.Part] = []

        attempted_calls = 0

        for call in calls:
            tool_name = call.name

            if tool_name is None:
                raise ToolBatchError(
                    "INVALID_TOOL_NAME",
                    "Function call name is missing.",
                )

            arguments = dict(call.args or {})

            attempted_calls += 1

            result = await execute_tool(
                tool_name,
                arguments,
            )

            if result.get("outcome_unknown"):
                return ToolBatchResult(
                    responses=responses,
                    attempted_calls=attempted_calls,
                    outcome_unknown=True,
                )

            function_response = self.history_manager.build_function_response(
                tool_name,
                result,
                call_id=call.id,
            )

            responses.append(function_response)

        return ToolBatchResult(
            responses=responses,
            attempted_calls=attempted_calls,
        )
