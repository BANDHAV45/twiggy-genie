from threading import RLock

from backend.app.agent.conversation import (
    ConversationError,
    ConversationState,
)


class ConversationManager:
    """Manage user-isolated in-memory conversations."""

    def __init__(
        self,
        max_conversations: int = 1000,
        max_conversations_per_user: int = 20,
    ) -> None:
        if type(max_conversations) is not int or max_conversations <= 0:
            raise ValueError("Maximum conversations must be a positive integer.")

        if (
            type(max_conversations_per_user) is not int
            or max_conversations_per_user <= 0
        ):
            raise ValueError("Per-user conversation limit must be positive.")

        self._max_conversations = max_conversations

        self._max_conversations_per_user = max_conversations_per_user

        self._conversations: dict[str, ConversationState] = {}

        self._lock = RLock()

    @staticmethod
    def _validate_user_id(user_id: str) -> None:
        """Validate the authenticated user identifier."""

        if not isinstance(user_id, str) or not user_id.strip():
            raise ConversationError("A valid user ID is required.")

    @staticmethod
    def _validate_conversation_id(
        conversation_id: str,
    ) -> None:
        """Validate the conversation identifier."""

        if not isinstance(conversation_id, str) or not conversation_id.strip():
            raise ConversationError("A valid conversation ID is required.")

    def create_conversation(
        self,
        user_id: str,
    ) -> ConversationState:
        """Create a conversation for an authenticated user."""

        self._validate_user_id(user_id)

        with self._lock:
            if len(self._conversations) >= self._max_conversations:
                raise ConversationError("Conversation capacity reached.")

            user_count = sum(
                conversation.user_id == user_id
                for conversation in (self._conversations.values())
            )

            if user_count >= self._max_conversations_per_user:
                raise ConversationError("User conversation limit reached.")

            conversation = ConversationState(
                user_id=user_id,
            )

            self._conversations[conversation.conversation_id] = conversation

            return conversation

    def get_conversation(
        self,
        user_id: str,
        conversation_id: str,
    ) -> ConversationState:
        """Retrieve a conversation after verifying ownership."""

        self._validate_user_id(user_id)

        self._validate_conversation_id(conversation_id)

        with self._lock:
            conversation = self._conversations.get(conversation_id)

            if conversation is None or conversation.user_id != user_id:
                raise ConversationError("Conversation not found.")

            conversation.touch()

            return conversation

    def get_or_create_conversation(
        self,
        user_id: str,
        conversation_id: str | None = None,
    ) -> ConversationState:
        """Resume an existing session or create a new one."""

        if conversation_id is None:
            return self.create_conversation(user_id)

        return self.get_conversation(
            user_id,
            conversation_id,
        )

    def list_conversations(
        self,
        user_id: str,
    ) -> list[dict[str, str | int]]:
        """Return metadata for conversations owned by a user."""

        self._validate_user_id(user_id)

        with self._lock:
            conversations = [
                conversation
                for conversation in (self._conversations.values())
                if conversation.user_id == user_id
            ]

            conversations.sort(
                key=lambda conversation: conversation.updated_at,
                reverse=True,
            )

            return [
                {
                    "conversation_id": (conversation.conversation_id),
                    "created_at": (conversation.created_at.isoformat()),
                    "updated_at": (conversation.updated_at.isoformat()),
                    "message_count": (conversation.message_count),
                }
                for conversation in conversations
            ]

    def delete_conversation(
        self,
        user_id: str,
        conversation_id: str,
    ) -> None:
        """Delete a conversation after verifying ownership."""

        with self._lock:
            conversation = self.get_conversation(
                user_id,
                conversation_id,
            )

            del self._conversations[conversation.conversation_id]

    @property
    def conversation_count(self) -> int:
        """Return the number of managed conversations."""

        with self._lock:
            return len(self._conversations)
