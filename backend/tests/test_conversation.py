import pytest
from google.genai import types

from backend.app.agent.conversation import (
    ConversationError,
    ConversationState,
)
from backend.app.agent.conversation_manager import (
    ConversationManager,
)
from backend.app.agent.history_manager import HistoryManager
from backend.app.agent.restriction_manager import (
    RestrictionManager,
)


@pytest.fixture
def conversation():
    return ConversationState(user_id="customer-a")


@pytest.fixture
def manager():
    return ConversationManager()


@pytest.fixture
def history():
    return HistoryManager(max_turns=2, max_messages=20)


@pytest.fixture
def restrictions():
    return RestrictionManager()


def model_text(text):
    return types.Content(
        role="model",
        parts=[types.Part.from_text(text=text)],
    )


def add_turn(conversation, text="Find food"):
    conversation.add_user_message(text)
    conversation.add_model_content(model_text("Here are your options."))


# =========================================================
# CONVERSATION STATE: 15 TESTS
# =========================================================


def test_conversation_initial_state(conversation):
    assert conversation.user_id == "customer-a"
    assert conversation.conversation_id
    assert conversation.message_count == 0
    assert conversation.additional_allergens == set()


def test_unique_conversation_ids():
    first = ConversationState(user_id="customer-a")
    second = ConversationState(user_id="customer-a")

    assert first.conversation_id != second.conversation_id


def test_empty_user_id_rejected():
    with pytest.raises(ConversationError):
        ConversationState(user_id="")


def test_empty_conversation_id_rejected():
    with pytest.raises(ConversationError):
        ConversationState(
            user_id="customer-a",
            conversation_id="",
        )


def test_add_user_message(conversation):
    conversation.add_user_message("Find spicy food")

    assert conversation.message_count == 1
    assert conversation.messages[0].role == "user"
    assert conversation.messages[0].parts[0].text == "Find spicy food"


@pytest.mark.parametrize("message", ["", "   ", None])
def test_invalid_user_message(conversation, message):
    with pytest.raises(ConversationError):
        conversation.add_user_message(message)

    assert conversation.message_count == 0


def test_add_model_content(conversation):
    conversation.add_model_content(model_text("Your cart is empty."))

    assert conversation.message_count == 1
    assert conversation.messages[0].role == "model"


def test_invalid_model_role(conversation):
    content = types.Content(
        role="user",
        parts=[types.Part.from_text(text="Hello")],
    )

    with pytest.raises(ConversationError):
        conversation.add_model_content(content)


def test_empty_content_rejected(conversation):
    with pytest.raises(ConversationError):
        conversation.append_content(types.Content(role="user", parts=[]))


def test_history_copy_is_independent(conversation):
    conversation.add_user_message("Original message")

    copied = conversation.get_history()
    copied[0].parts[0].text = "Modified message"

    assert conversation.messages[0].parts[0].text == "Original message"


def test_allergen_accumulation(conversation):
    conversation.add_allergen_restrictions(["peanut"])
    conversation.add_allergen_restrictions(["soy", "peanut"])

    assert conversation.additional_allergens == {
        "peanut",
        "soy",
    }


def test_effective_allergen_union(conversation):
    conversation.add_allergen_restrictions(["soy"])

    assert conversation.get_effective_allergens(["peanut", "dairy"]) == [
        "dairy",
        "peanut",
        "soy",
    ]


def test_invalid_allergen_is_atomic(conversation):
    conversation.add_allergen_restrictions(["peanut"])

    with pytest.raises(ConversationError):
        conversation.add_allergen_restrictions(["soy", "unknown"])

    assert conversation.additional_allergens == {"peanut"}


# =========================================================
# CONVERSATION MANAGER: 15 TESTS
# =========================================================


def test_create_conversation(manager):
    state = manager.create_conversation("customer-a")

    assert state.user_id == "customer-a"
    assert manager.conversation_count == 1


def test_get_owned_conversation(manager):
    state = manager.create_conversation("customer-a")

    retrieved = manager.get_conversation(
        "customer-a",
        state.conversation_id,
    )

    assert retrieved is state


def test_cross_user_access_blocked(manager):
    state = manager.create_conversation("customer-a")

    with pytest.raises(
        ConversationError,
        match="Conversation not found",
    ):
        manager.get_conversation(
            "customer-b",
            state.conversation_id,
        )


def test_unknown_conversation_rejected(manager):
    with pytest.raises(ConversationError):
        manager.get_conversation(
            "customer-a",
            "unknown-id",
        )


def test_list_only_owned_conversations(manager):
    first = manager.create_conversation("customer-a")
    manager.create_conversation("customer-b")

    result = manager.list_conversations("customer-a")

    assert len(result) == 1
    assert result[0]["conversation_id"] == first.conversation_id


def test_empty_conversation_listing(manager):
    assert manager.list_conversations("customer-a") == []


def test_delete_owned_conversation(manager):
    state = manager.create_conversation("customer-a")

    manager.delete_conversation(
        "customer-a",
        state.conversation_id,
    )

    assert manager.conversation_count == 0


def test_cross_user_deletion_blocked(manager):
    state = manager.create_conversation("customer-a")

    with pytest.raises(ConversationError):
        manager.delete_conversation(
            "customer-b",
            state.conversation_id,
        )

    assert manager.conversation_count == 1


def test_get_or_create_new(manager):
    state = manager.get_or_create_conversation("customer-a")

    assert state.user_id == "customer-a"
    assert manager.conversation_count == 1


def test_get_or_create_existing(manager):
    state = manager.create_conversation("customer-a")

    retrieved = manager.get_or_create_conversation(
        "customer-a",
        state.conversation_id,
    )

    assert retrieved is state
    assert manager.conversation_count == 1


def test_global_capacity_limit():
    manager = ConversationManager(max_conversations=1)

    manager.create_conversation("customer-a")

    with pytest.raises(ConversationError):
        manager.create_conversation("customer-b")


def test_per_user_capacity_limit():
    manager = ConversationManager(max_conversations_per_user=1)

    manager.create_conversation("customer-a")

    with pytest.raises(ConversationError):
        manager.create_conversation("customer-a")

    manager.create_conversation("customer-b")

    assert manager.conversation_count == 2


@pytest.mark.parametrize("limit", [0, -1, True])
def test_invalid_manager_capacity(limit):
    with pytest.raises(ValueError):
        ConversationManager(max_conversations=limit)


# =========================================================
# HISTORY MANAGER: 12 TESTS
# =========================================================


def test_empty_history(conversation, history):
    assert history.get_context(conversation) == []
    assert history.get_turn_count(conversation) == 0


def test_customer_message_detection(history):
    content = types.Content(
        role="user",
        parts=[types.Part.from_text(text="Find food")],
    )

    assert history.is_customer_message(content)


def test_model_message_not_customer(history):
    assert not history.is_customer_message(model_text("Hello"))


def test_function_response_not_customer(history):
    part = history.build_function_response(
        "view_cart",
        {"success": True},
    )

    content = types.Content(
        role="user",
        parts=[part],
    )

    assert not history.is_customer_message(content)


def test_split_turns(conversation, history):
    add_turn(conversation)
    add_turn(conversation)

    turns = history.split_turns(conversation.get_history())

    assert len(turns) == 2
    assert all(len(turn) == 2 for turn in turns)


def test_trim_oldest_turns(conversation, history):
    for i in range(5):
        add_turn(conversation, f"Request {i}")

    assert history.trim_history(conversation) == 6
    assert conversation.message_count == 4
    assert history.get_turn_count(conversation) == 2
    assert conversation.messages[0].parts[0].text == "Request 3"


def test_message_count_limit(conversation):
    history = HistoryManager(
        max_turns=10,
        max_messages=4,
    )

    for _ in range(3):
        add_turn(conversation)

    history.trim_history(conversation)

    assert conversation.message_count == 4


def test_oversized_turn_rejected(conversation):
    history = HistoryManager(
        max_turns=2,
        max_messages=1,
    )

    add_turn(conversation)

    with pytest.raises(ConversationError):
        history.trim_history(conversation)

    assert conversation.message_count == 2


def test_trimming_preserves_allergens(
    conversation,
    history,
):
    conversation.add_allergen_restrictions(["peanut"])

    for _ in range(5):
        add_turn(conversation)

    history.trim_history(conversation)

    assert conversation.additional_allergens == {"peanut"}


def test_function_response_call_id_preserved(history):
    part = history.build_function_response(
        "view_cart",
        {"success": True},
        call_id="call-123",
    )

    assert part.function_response.name == "view_cart"
    assert part.function_response.id == "call-123"
    assert part.function_response.response == {"success": True}


def test_complete_tool_turn_preserved(
    conversation,
    history,
):
    add_turn(conversation)
    add_turn(conversation)

    conversation.add_user_message("Show my cart")

    conversation.add_model_content(
        types.Content(
            role="model",
            parts=[
                types.Part.from_function_call(
                    name="view_cart",
                    args={},
                )
            ],
        )
    )

    response = history.build_function_response(
        "view_cart",
        {"total_quantity": 0},
    )

    history.add_function_responses(
        conversation,
        [response],
    )

    conversation.add_model_content(model_text("Your cart is empty."))

    context = history.get_context(conversation)

    assert len(context) == 6
    assert context[-3].parts[0].function_call.name == "view_cart"
    assert context[-2].parts[0].function_response.name == "view_cart"


def test_orphan_model_message_rejected(
    conversation,
    history,
):
    conversation.add_model_content(model_text("Orphan response"))

    with pytest.raises(ConversationError):
        history.get_context(conversation)


# =========================================================
# RESTRICTION MANAGER: 13 TESTS
# =========================================================


def test_normalize_allergens(restrictions):
    result = restrictions.validate_allergens([" Peanut ", "SOY", "peanut"])

    assert result == ["peanut", "soy"]


@pytest.mark.parametrize(
    "allergens",
    [
        ["unknown"],
        [123],
        "peanut",
        None,
    ],
)
def test_invalid_restrictions(restrictions, allergens):
    with pytest.raises(ConversationError):
        restrictions.validate_allergens(allergens)


def test_remember_session_allergens(
    conversation,
    restrictions,
):
    restrictions.remember_allergens(
        conversation,
        ["soy"],
    )

    restrictions.remember_allergens(
        conversation,
        ["dairy"],
    )

    assert conversation.additional_allergens == {
        "soy",
        "dairy",
    }


@pytest.mark.parametrize(
    "tool_name",
    [
        "search_restaurants",
        "get_menu",
        "add_to_cart",
    ],
)
def test_allergen_aware_tools(
    conversation,
    restrictions,
    tool_name,
):
    conversation.add_allergen_restrictions(["soy"])

    prepared = restrictions.prepare_tool_arguments(
        conversation,
        tool_name,
        {},
        ["peanut"],
    )

    assert prepared["additional_allergens"] == [
        "peanut",
        "soy",
    ]


def test_empty_model_allergens_cannot_remove_restrictions(
    conversation,
    restrictions,
):
    conversation.add_allergen_restrictions(["soy"])

    prepared = restrictions.prepare_tool_arguments(
        conversation,
        "search_restaurants",
        {"additional_allergens": []},
        ["peanut"],
    )

    assert prepared["additional_allergens"] == [
        "peanut",
        "soy",
    ]


def test_additional_tool_allergens_merged(
    conversation,
    restrictions,
):
    conversation.add_allergen_restrictions(["soy"])

    prepared = restrictions.prepare_tool_arguments(
        conversation,
        "search_restaurants",
        {"additional_allergens": ["dairy"]},
        ["peanut"],
    )

    assert prepared["additional_allergens"] == [
        "dairy",
        "peanut",
        "soy",
    ]


def test_unsupported_tool_arguments_unchanged(
    conversation,
    restrictions,
):
    prepared = restrictions.prepare_tool_arguments(
        conversation,
        "view_cart",
        {},
        ["peanut"],
    )

    assert prepared == {}


def test_original_arguments_not_modified(
    conversation,
    restrictions,
):
    arguments = {
        "max_price": 300,
        "additional_allergens": ["soy"],
    }

    prepared = restrictions.prepare_tool_arguments(
        conversation,
        "search_restaurants",
        arguments,
        ["peanut"],
    )

    assert arguments == {
        "max_price": 300,
        "additional_allergens": ["soy"],
    }

    assert prepared["additional_allergens"] == [
        "peanut",
        "soy",
    ]
