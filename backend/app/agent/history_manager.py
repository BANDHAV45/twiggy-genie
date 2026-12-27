from typing import Any

from google.genai import types

from backend.app.agent.conversation import (
    ConversationError,
    ConversationState,
)


class HistoryManager:
    """Manage native Gemini conversation history."""

    def __init__(
        self,
        max_turns: int = 10,
        max_messages: int = 100,
    ) -> None:
        if type(max_turns) is not int or max_turns <= 0:
            raise ValueError("Maximum turns must be a positive integer.")

        if type(max_messages) is not int or max_messages <= 0:
            raise ValueError("Maximum messages must be a positive integer.")

        self.max_turns = max_turns
        self.max_messages = max_messages

    @staticmethod
    def is_customer_message(
        content: types.Content,
    ) -> bool:
        """Distinguish customer messages from tool responses."""

        if content.role != "user":
            return False

        parts = content.parts or []

        if any(part.function_response is not None for part in parts):
            return False

        return any(part.text is not None and bool(part.text.strip()) for part in parts)

    def split_turns(
        self,
        messages: list[types.Content],
    ) -> list[list[types.Content]]:
        """Group messages into customer-initiated turns."""

        turns: list[list[types.Content]] = []
        current_turn: list[types.Content] = []

        for message in messages:
            if self.is_customer_message(message):
                if current_turn:
                    turns.append(current_turn)

                current_turn = [message]

            else:
                if not current_turn:
                    raise ConversationError(
                        "History must begin with a customer message."
                    )

                current_turn.append(message)

        if current_turn:
            turns.append(current_turn)

        return turns

    def trim_history(
        self,
        conversation: ConversationState,
    ) -> int:
        """Remove oldest turns while preserving recent context."""

        turns = self.split_turns(conversation.get_history())

        if not turns:
            return 0

        original_count = conversation.message_count

        retained_turns = turns[-self.max_turns :]

        retained_count = sum(len(turn) for turn in retained_turns)

        while retained_count > self.max_messages and len(retained_turns) > 1:
            removed_turn = retained_turns.pop(0)
            retained_count -= len(removed_turn)

        if retained_count > self.max_messages:
            raise ConversationError(
                "Current conversation turn exceeds the maximum history size."
            )

        conversation.messages = [message for turn in retained_turns for message in turn]

        removed_count = original_count - conversation.message_count

        if removed_count:
            conversation.touch()

        return removed_count

    @staticmethod
    def build_function_response(
        tool_name: str,
        result: dict[str, Any],
        call_id: str | None = None,
    ) -> types.Part:
        """Build a native Gemini function response part."""

        if not isinstance(tool_name, str) or not tool_name.strip():
            raise ConversationError("Tool name cannot be empty.")

        if not isinstance(result, dict):
            raise ConversationError("Tool result must be a dictionary.")

        response = types.FunctionResponse(
            name=tool_name,
            response=result,
            id=call_id,
        )

        return types.Part(function_response=response)

    def add_function_responses(
        self,
        conversation: ConversationState,
        responses: list[types.Part],
    ) -> None:
        """Append a group of Gemini function responses."""

        if not responses:
            raise ConversationError("Function responses cannot be empty.")

        if not all(part.function_response is not None for part in responses):
            raise ConversationError("Invalid function response content.")

        conversation.append_content(
            types.Content(
                role="user",
                parts=responses,
            )
        )

    def get_context(
        self,
        conversation: ConversationState,
    ) -> list[types.Content]:
        """Return bounded native Gemini history."""

        self.trim_history(conversation)

        return conversation.get_history()

    def get_turn_count(
        self,
        conversation: ConversationState,
    ) -> int:
        """Return the number of customer-initiated turns."""

        return len(self.split_turns(conversation.get_history()))
