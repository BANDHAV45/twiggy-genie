from dataclasses import FrozenInstanceError

import pytest

from backend.app.agent.cart_safety import (
    CartSafetyError,
    CartSafetyState,
    CartSafetyStatus,
)
from backend.app.agent.cart_safety_gate import (
    CartSafetyGate,
)
from backend.app.agent.safety_responses import (
    SafetyResponseBuilder,
)

# ==========================================================
# FIXTURES
# ==========================================================


@pytest.fixture
def safe_data():
    return {
        "cart_id": "cart-001",
        "cart_version": 1,
        "stored_allergens": ["peanut"],
        "additional_allergens": ["dairy"],
        "effective_allergens": ["dairy", "peanut"],
        "conflicts": [],
        "has_conflicts": False,
    }


@pytest.fixture
def conflict_data(safe_data):
    return {
        **safe_data,
        "cart_version": 2,
        "has_conflicts": True,
        "conflicts": [
            {
                "dish_id": "D001",
                "dish_name": "Rasmalai",
                "quantity": 2,
                "conflicting_allergens": ["dairy"],
            }
        ],
    }


@pytest.fixture
def safe_state(safe_data):
    return CartSafetyState.from_restriction_response(safe_data)


@pytest.fixture
def conflicted_state(conflict_data):
    return CartSafetyState.from_restriction_response(conflict_data)


@pytest.fixture
def unknown_state():
    return CartSafetyState.unknown()


@pytest.fixture
def gate():
    return CartSafetyGate()


@pytest.fixture
def builder():
    return SafetyResponseBuilder()


# ==========================================================
# SECTION 1: CART SAFETY STATE
# ==========================================================


def test_unknown_state(unknown_state):
    assert unknown_state.status == CartSafetyStatus.UNKNOWN
    assert not unknown_state.is_verified
    assert not unknown_state.has_conflicts
    assert unknown_state.requires_resolution


def test_safe_state(safe_state):
    assert safe_state.status == CartSafetyStatus.SAFE
    assert safe_state.is_verified
    assert not safe_state.has_conflicts
    assert not safe_state.requires_resolution


def test_conflicted_state(conflicted_state):
    assert conflicted_state.status == CartSafetyStatus.CONFLICTED
    assert conflicted_state.is_verified
    assert conflicted_state.has_conflicts
    assert conflicted_state.requires_resolution


def test_effective_allergens(safe_state):
    assert safe_state.effective_allergens == (
        "dairy",
        "peanut",
    )


def test_conflicting_dish_ids(conflicted_state):
    assert conflicted_state.conflicting_dish_ids == {"D001"}


def test_cart_version(conflicted_state):
    assert conflicted_state.cart_version == 2


def test_state_immutable(safe_state):
    with pytest.raises(FrozenInstanceError):
        safe_state.cart_version = 99


def test_conflict_immutable(conflicted_state):
    with pytest.raises(FrozenInstanceError):
        conflicted_state.conflicts[0].quantity = 99


def test_serialization(conflicted_state):
    result = conflicted_state.to_dict()

    assert result["status"] == "conflicted"
    assert result["has_conflicts"] is True
    assert result["requires_resolution"] is True
    assert result["conflicts"][0]["dish_id"] == "D001"


def test_serialization_does_not_mutate_state(
    conflicted_state,
):
    result = conflicted_state.to_dict()

    result["effective_allergens"].clear()
    result["conflicts"].clear()

    assert conflicted_state.effective_allergens
    assert conflicted_state.conflicts


def test_empty_cart_state():
    state = CartSafetyState.from_restriction_response(
        {
            "cart_id": None,
            "cart_version": 0,
            "stored_allergens": ["peanut"],
            "additional_allergens": [],
            "effective_allergens": ["peanut"],
            "conflicts": [],
            "has_conflicts": False,
        }
    )

    assert state.status == CartSafetyStatus.SAFE
    assert state.cart_id is None


def test_update_metadata_accepted(safe_data):
    state = CartSafetyState.from_restriction_response(
        {
            **safe_data,
            "changed": True,
            "newly_added": ["dairy"],
            "message": "Restrictions updated.",
        }
    )

    assert state.is_verified


def test_duplicate_allergens_normalized(safe_data):
    safe_data["effective_allergens"] = [
        "peanut",
        "dairy",
        "peanut",
    ]

    state = CartSafetyState.from_restriction_response(safe_data)

    assert state.effective_allergens == (
        "dairy",
        "peanut",
    )


@pytest.mark.parametrize(
    "invalid",
    [None, [], "invalid", 123, True],
)
def test_invalid_response_types(invalid):
    with pytest.raises(CartSafetyError) as exc:
        CartSafetyState.from_restriction_response(invalid)

    assert exc.value.code == "INVALID_RESTRICTION_RESPONSE"


@pytest.mark.parametrize(
    "field,value",
    [
        ("cart_version", -1),
        ("stored_allergens", ["sesame"]),
        ("additional_allergens", ["invalid"]),
        ("effective_allergens", None),
        ("conflicts", "invalid"),
        ("has_conflicts", None),
    ],
)
def test_invalid_schema_fields(
    safe_data,
    field,
    value,
):
    safe_data[field] = value

    with pytest.raises(CartSafetyError) as exc:
        CartSafetyState.from_restriction_response(safe_data)

    assert exc.value.code == "INVALID_RESTRICTION_RESPONSE"


def test_inconsistent_effective_allergens(safe_data):
    safe_data["effective_allergens"] = ["peanut"]

    with pytest.raises(CartSafetyError) as exc:
        CartSafetyState.from_restriction_response(safe_data)

    assert exc.value.code == "INCONSISTENT_ALLERGEN_STATE"


def test_inconsistent_conflict_flag(conflict_data):
    conflict_data["has_conflicts"] = False

    with pytest.raises(CartSafetyError) as exc:
        CartSafetyState.from_restriction_response(conflict_data)

    assert exc.value.code == "INCONSISTENT_CONFLICT_STATE"


def test_missing_cart_with_conflicts(conflict_data):
    conflict_data["cart_id"] = None

    with pytest.raises(CartSafetyError) as exc:
        CartSafetyState.from_restriction_response(conflict_data)

    assert exc.value.code == "INCONSISTENT_CART_STATE"


def test_conflict_outside_effective_allergens(
    conflict_data,
):
    conflict_data["conflicts"][0]["conflicting_allergens"] = ["soy"]

    with pytest.raises(CartSafetyError) as exc:
        CartSafetyState.from_restriction_response(conflict_data)

    assert exc.value.code == "INVALID_CONFLICT_ALLERGENS"


def test_duplicate_conflicting_dish(conflict_data):
    conflict_data["conflicts"].append(conflict_data["conflicts"][0].copy())

    with pytest.raises(CartSafetyError) as exc:
        CartSafetyState.from_restriction_response(conflict_data)

    assert exc.value.code == "DUPLICATE_CART_CONFLICT"


# ==========================================================
# SECTION 2: ACTION GATING
# ==========================================================


@pytest.mark.parametrize(
    "tool",
    [
        "search_restaurants",
        "get_menu",
        "view_cart",
        "add_to_cart",
        "preview_order",
        "track_order",
        "get_restrictions",
    ],
)
def test_safe_operations(gate, safe_state, tool):
    assert gate.evaluate(safe_state, tool).allowed


@pytest.mark.parametrize(
    "tool",
    [
        "search_restaurants",
        "get_menu",
        "view_cart",
        "track_order",
        "get_restrictions",
    ],
)
def test_conflicted_read_operations(
    gate,
    conflicted_state,
    tool,
):
    assert gate.evaluate(
        conflicted_state,
        tool,
    ).allowed


@pytest.mark.parametrize(
    "tool",
    [
        "add_to_cart",
        "preview_order",
        "place_order",
    ],
)
def test_conflicted_ordering_blocked(
    gate,
    conflicted_state,
    tool,
):
    decision = gate.evaluate(
        conflicted_state,
        tool,
        user_authorized=True,
    )

    assert not decision.allowed
    assert decision.error_code == "CART_ALLERGEN_CONFLICT"


@pytest.mark.parametrize(
    "tool",
    [
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "update_cart",
        "preview_order",
        "place_order",
    ],
)
def test_unknown_state_fails_closed(
    gate,
    unknown_state,
    tool,
):
    decision = gate.evaluate(
        unknown_state,
        tool,
        user_authorized=True,
    )

    assert not decision.allowed
    assert decision.error_code == "CART_SAFETY_UNKNOWN"


@pytest.mark.parametrize(
    "tool",
    [
        "view_cart",
        "track_order",
        "get_restrictions",
    ],
)
def test_unknown_state_independent_reads(
    gate,
    unknown_state,
    tool,
):
    assert gate.evaluate(
        unknown_state,
        tool,
    ).allowed


@pytest.mark.parametrize(
    "tool",
    [
        "remove_from_cart",
        "cancel_order",
        "place_order",
    ],
)
def test_authorization_required(
    gate,
    safe_state,
    tool,
):
    decision = gate.evaluate(safe_state, tool)

    assert not decision.allowed
    assert decision.error_code == "USER_AUTHORIZATION_REQUIRED"


@pytest.mark.parametrize(
    "tool",
    [
        "remove_from_cart",
        "cancel_order",
    ],
)
def test_authorized_recovery_operations(
    gate,
    unknown_state,
    tool,
):
    assert gate.evaluate(
        unknown_state,
        tool,
        user_authorized=True,
    ).allowed


def test_authorized_checkout(gate, safe_state):
    assert gate.evaluate(
        safe_state,
        "place_order",
        user_authorized=True,
    ).allowed


def test_model_cannot_update_restrictions(
    gate,
    safe_state,
):
    decision = gate.evaluate(
        safe_state,
        "add_restrictions",
    )

    assert not decision.allowed
    assert decision.error_code == "TRUSTED_APPLICATION_REQUIRED"


def test_trusted_restriction_update(
    gate,
    unknown_state,
):
    assert gate.evaluate(
        unknown_state,
        "add_restrictions",
        trusted_application=True,
    ).allowed


@pytest.mark.parametrize(
    "tool",
    ["delete_user", "refund_order", "", None, 123],
)
def test_unknown_tools(gate, safe_state, tool):
    decision = gate.evaluate(safe_state, tool)

    assert not decision.allowed
    assert decision.error_code == "UNKNOWN_TOOL"


@pytest.mark.parametrize(
    "arguments",
    [[], "invalid", 123, True],
)
def test_invalid_arguments(
    gate,
    safe_state,
    arguments,
):
    decision = gate.evaluate(
        safe_state,
        "search_restaurants",
        arguments,
    )

    assert not decision.allowed
    assert decision.error_code == "INVALID_TOOL_ARGUMENTS"


@pytest.mark.parametrize(
    "quantity",
    [-1, 100, True, False, 1.5, "2", None],
)
def test_invalid_quantities(
    gate,
    safe_state,
    quantity,
):
    decision = gate.evaluate(
        safe_state,
        "update_cart",
        {
            "dish_id": "D001",
            "quantity": quantity,
        },
        user_authorized=True,
    )

    assert not decision.allowed
    assert decision.error_code == "INVALID_QUANTITY"


@pytest.mark.parametrize(
    "dish_id",
    ["", " ", None, 123],
)
def test_invalid_dish_ids(
    gate,
    safe_state,
    dish_id,
):
    decision = gate.evaluate(
        safe_state,
        "update_cart",
        {
            "dish_id": dish_id,
            "quantity": 1,
        },
        user_authorized=True,
    )

    assert not decision.allowed
    assert decision.error_code == "INVALID_DISH_ID"


@pytest.mark.parametrize(
    "quantity,allowed",
    [
        (0, True),
        (1, True),
        (2, True),
        (3, False),
        (99, False),
    ],
)
def test_conflicted_quantity_changes(
    gate,
    conflicted_state,
    quantity,
    allowed,
):
    decision = gate.evaluate(
        conflicted_state,
        "update_cart",
        {
            "dish_id": "D001",
            "quantity": quantity,
        },
        user_authorized=True,
        current_quantity=2,
    )

    assert decision.allowed is allowed


def test_nonconflicting_item_increase_blocked(
    gate,
    conflicted_state,
):
    decision = gate.evaluate(
        conflicted_state,
        "update_cart",
        {
            "dish_id": "D002",
            "quantity": 3,
        },
        user_authorized=True,
        current_quantity=2,
    )

    assert not decision.allowed
    assert decision.error_code == "CART_ALLERGEN_CONFLICT"


@pytest.mark.parametrize(
    "current_quantity",
    [None, True, 0, -1, 100, "2", 1.5],
)
def test_unverified_current_quantity(
    gate,
    conflicted_state,
    current_quantity,
):
    decision = gate.evaluate(
        conflicted_state,
        "update_cart",
        {
            "dish_id": "D001",
            "quantity": 1,
        },
        user_authorized=True,
        current_quantity=current_quantity,
    )

    assert not decision.allowed
    assert decision.error_code == "CURRENT_QUANTITY_REQUIRED"


def test_unauthorized_quantity_update(
    gate,
    safe_state,
):
    decision = gate.evaluate(
        safe_state,
        "update_cart",
        {
            "dish_id": "D001",
            "quantity": 2,
        },
    )

    assert not decision.allowed
    assert decision.error_code == "USER_AUTHORIZATION_REQUIRED"


def test_authorized_safe_quantity_update(
    gate,
    safe_state,
):
    assert gate.evaluate(
        safe_state,
        "update_cart",
        {
            "dish_id": "D001",
            "quantity": 5,
        },
        user_authorized=True,
    ).allowed


# ==========================================================
# SECTION 3: SAFETY RESPONSES
# ==========================================================


def test_conflict_response(builder, conflicted_state):
    response = builder.build_conflict_response(conflicted_state)

    assert response.status == "clarification_required"
    assert response.error_code == "CART_ALLERGEN_CONFLICT"
    assert "Rasmalai" in response.message
    assert "quantity: 2" in response.message
    assert "dairy" in response.message
    assert "Checkout is blocked" in response.message


def test_no_silent_removal_claim(
    builder,
    conflicted_state,
):
    response = builder.build_conflict_response(conflicted_state)

    assert "No items have been automatically removed" in (response.message)


def test_unknown_response(builder):
    response = builder.build_unknown_state_response()

    assert response.status == "failed"
    assert response.error_code == "CART_SAFETY_UNKNOWN"


def test_restriction_confirmation(builder, safe_state):
    response = builder.build_restriction_confirmation(safe_state)

    assert response.status == "completed"
    assert "dairy, peanut" in response.message
    assert "cross-contamination" in response.message


def test_conflicted_confirmation(
    builder,
    conflicted_state,
):
    response = builder.build_restriction_confirmation(conflicted_state)

    assert response.error_code == "CART_ALLERGEN_CONFLICT"


def test_unknown_confirmation(
    builder,
    unknown_state,
):
    response = builder.build_restriction_confirmation(unknown_state)

    assert response.error_code == "CART_SAFETY_UNKNOWN"


def test_allergy_clarification(builder):
    response = builder.build_allergy_clarification()

    assert response.status == "clarification_required"
    assert response.error_code == ("ALLERGY_CLARIFICATION_REQUIRED")


def test_restriction_removal_response(builder):
    response = builder.build_restriction_removal_response()

    assert response.error_code == "ALLERGEN_REMOVAL_BLOCKED"
    assert "remain active" in response.message


def test_sync_failure_response(builder):
    response = builder.build_sync_failure_response()

    assert response.status == "failed"
    assert response.error_code == "RESTRICTION_SYNC_FAILED"


def test_invalid_conflict_response(builder, safe_state):
    with pytest.raises(ValueError):
        builder.build_conflict_response(safe_state)


@pytest.mark.parametrize(
    "allergens,expected",
    [
        ([], "none"),
        (["peanut"], "peanut"),
        (["tree_nut"], "tree nuts"),
        (["soy", "dairy"], "dairy, soy"),
        (["egg", "egg"], "egg"),
    ],
)
def test_allergen_formatting(
    builder,
    allergens,
    expected,
):
    assert builder.format_allergens(allergens) == expected


def test_deterministic_conflict_response(
    builder,
    conflicted_state,
):
    first = builder.build_conflict_response(conflicted_state)

    second = builder.build_conflict_response(conflicted_state)

    assert first == second


# ==========================================================
# SECTION 4: COMBINED SAFETY PIPELINE
# ==========================================================


def test_blocked_checkout_pipeline(
    gate,
    builder,
    conflicted_state,
):
    decision = gate.evaluate(
        conflicted_state,
        "place_order",
        user_authorized=True,
    )

    response = builder.build_blocked_action_response(
        decision,
        conflicted_state,
    )

    assert not decision.allowed
    assert response.error_code == "CART_ALLERGEN_CONFLICT"


def test_unknown_recommendation_pipeline(
    gate,
    builder,
    unknown_state,
):
    decision = gate.evaluate(
        unknown_state,
        "search_restaurants",
    )

    response = builder.build_blocked_action_response(
        decision,
        unknown_state,
    )

    assert response.error_code == "CART_SAFETY_UNKNOWN"


def test_missing_approval_pipeline(
    gate,
    builder,
    safe_state,
):
    decision = gate.evaluate(
        safe_state,
        "place_order",
    )

    response = builder.build_blocked_action_response(
        decision,
        safe_state,
    )

    assert response.status == "clarification_required"
    assert response.error_code == "USER_AUTHORIZATION_REQUIRED"


def test_unknown_tool_pipeline(
    gate,
    builder,
    safe_state,
):
    decision = gate.evaluate(
        safe_state,
        "delete_user",
    )

    response = builder.build_blocked_action_response(
        decision,
        safe_state,
    )

    assert response.status == "failed"
    assert response.error_code == "UNKNOWN_TOOL"


def test_allowed_decision_cannot_generate_rejection(
    gate,
    builder,
    safe_state,
):
    decision = gate.evaluate(
        safe_state,
        "view_cart",
    )

    with pytest.raises(ValueError):
        builder.build_blocked_action_response(
            decision,
            safe_state,
        )
