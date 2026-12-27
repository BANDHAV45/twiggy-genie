from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import uuid4

from google.genai import types

VALID_ALLERGENS = frozenset(
    {
        "peanut",
        "tree_nut",
        "dairy",
        "gluten",
        "egg",
        "soy",
        "shellfish",
    }
)


class ConversationError(Exception):
    """Raised when a conversation operation is invalid."""


def utc_now() -> datetime:
    """Return the current timezone-aware UTC timestamp."""

    return datetime.now(timezone.utc)


@dataclass
class ConversationState:
    """State belonging to one authenticated conversation."""

    user_id: str

    conversation_id: str = field(default_factory=lambda: str(uuid4()))

    messages: list[types.Content] = field(
        default_factory=list,
        repr=False,
    )

    additional_allergens: set[str] = field(default_factory=set)

    created_at: datetime = field(default_factory=utc_now)

    updated_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if not self.user_id.strip():
            raise ConversationError("Conversation requires a valid user ID.")

        if not self.conversation_id.strip():
            raise ConversationError("Conversation requires a valid ID.")

        if not self.additional_allergens.issubset(VALID_ALLERGENS):
            raise ConversationError("Unsupported allergen restriction.")

        self.additional_allergens = set(self.additional_allergens)

        self.messages = [message.model_copy(deep=True) for message in self.messages]

    def touch(self) -> None:
        """Update the last activity timestamp."""

        self.updated_at = utc_now()

    def append_content(
        self,
        content: types.Content,
    ) -> None:
        """Append native Gemini conversation content."""

        if content.role not in {"user", "model"}:
            raise ConversationError("Unsupported conversation role.")

        if not content.parts:
            raise ConversationError("Conversation content cannot be empty.")

        self.messages.append(content.model_copy(deep=True))

        self.touch()

    def add_user_message(
        self,
        message: str,
    ) -> None:
        """Append a customer text message."""

        if not isinstance(message, str):
            raise ConversationError("Customer message must be text.")

        message = message.strip()

        if not message:
            raise ConversationError("Customer message cannot be empty.")

        self.append_content(
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=message)],
            )
        )

    def add_model_content(
        self,
        content: types.Content,
    ) -> None:
        """Preserve the complete Gemini model response."""

        if content.role != "model":
            raise ConversationError("Expected model-generated content.")

        self.append_content(content)

    def get_history(self) -> list[types.Content]:
        """Return an independent copy of the history."""

        return [message.model_copy(deep=True) for message in self.messages]

    def add_allergen_restrictions(
        self,
        allergens: list[str],
    ) -> None:
        """Extend session restrictions without removing any."""

        if not isinstance(allergens, list):
            raise ConversationError("Allergens must be provided as a list.")

        normalized: set[str] = set()

        for allergen in allergens:
            if not isinstance(allergen, str):
                raise ConversationError("Invalid allergen restriction.")

            value = allergen.strip().lower()

            if value not in VALID_ALLERGENS:
                raise ConversationError("Unsupported allergen restriction.")

            normalized.add(value)

        self.additional_allergens.update(normalized)

        self.touch()

    def get_effective_allergens(
        self,
        stored_allergens: list[str],
    ) -> list[str]:
        """Combine profile and conversation restrictions."""

        if not isinstance(stored_allergens, list):
            raise ConversationError("Stored allergens must be a list.")

        effective = set(self.additional_allergens)

        for allergen in stored_allergens:
            if not isinstance(allergen, str) or allergen not in VALID_ALLERGENS:
                raise ConversationError("Invalid stored allergen restriction.")

            effective.add(allergen)

        return sorted(effective)

    @property
    def message_count(self) -> int:
        """Return the number of stored content objects."""

        return len(self.messages)
