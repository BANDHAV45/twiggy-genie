from copy import deepcopy
from typing import Any

from backend.app.agent.conversation import (
    VALID_ALLERGENS,
    ConversationError,
    ConversationState,
)

ALLERGEN_AWARE_TOOLS = frozenset(
    {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
    }
)


class RestrictionManager:
    """Preserve and apply conversation-level food restrictions."""

    @staticmethod
    def validate_allergens(
        allergens: list[str],
    ) -> list[str]:
        """Validate and normalize supported allergen values."""

        if not isinstance(allergens, list):
            raise ConversationError("Allergens must be provided as a list.")

        normalized: set[str] = set()

        for allergen in allergens:
            if not isinstance(allergen, str):
                raise ConversationError("Allergen values must be strings.")

            value = allergen.strip().lower()

            if value not in VALID_ALLERGENS:
                raise ConversationError("Unsupported allergen restriction.")

            normalized.add(value)

        return sorted(normalized)

    def remember_allergens(
        self,
        conversation: ConversationState,
        allergens: list[str],
    ) -> list[str]:
        """Accumulate additional conversation restrictions."""

        validated = self.validate_allergens(allergens)

        conversation.add_allergen_restrictions(validated)

        return sorted(conversation.additional_allergens)

    def get_effective_allergens(
        self,
        conversation: ConversationState,
        stored_allergens: list[str],
    ) -> list[str]:
        """Combine stored and session-level restrictions."""

        validated = self.validate_allergens(stored_allergens)

        return conversation.get_effective_allergens(validated)

    def prepare_tool_arguments(
        self,
        conversation: ConversationState,
        tool_name: str,
        arguments: dict[str, Any] | None,
        stored_allergens: list[str],
    ) -> dict[str, Any]:
        """Enrich supported tool calls without mutating inputs."""

        if not isinstance(tool_name, str) or not tool_name.strip():
            raise ConversationError("A valid tool name is required.")

        if arguments is None:
            arguments = {}

        if not isinstance(arguments, dict):
            raise ConversationError("Tool arguments must be a dictionary.")

        prepared = deepcopy(arguments)

        if tool_name not in ALLERGEN_AWARE_TOOLS:
            return prepared

        effective = set(
            self.get_effective_allergens(
                conversation,
                stored_allergens,
            )
        )

        requested = self.validate_allergens(prepared.get("additional_allergens", []))

        effective.update(requested)

        prepared["additional_allergens"] = sorted(effective)

        return prepared
