from copy import deepcopy
from decimal import Decimal

import pytest
import pytest_asyncio

from backend.app.agent.argument_validator import (
    ArgumentValidationError,
    ArgumentValidator,
)
from backend.app.agent.tool_registry import ToolRegistry
from backend.app.mcp.server import mcp


@pytest_asyncio.fixture
async def registry():
    tools = await mcp.list_tools()
    return ToolRegistry(tools)


@pytest.fixture
def validator(registry):
    return ArgumentValidator(registry)


# ---------------------------------------------------------
# Valid tool arguments: 10 tests
# ---------------------------------------------------------


@pytest.mark.parametrize(
    ("tool_name", "arguments"),
    [
        ("search_restaurants", {}),
        (
            "search_restaurants",
            {
                "max_price": 300,
                "min_spice": 3,
                "max_eta_minutes": 30,
                "additional_allergens": ["peanut"],
            },
        ),
        (
            "search_restaurants",
            {"max_price": "299.99"},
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
            {"dish_id": "D0001", "quantity": 0},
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
def test_valid_arguments(
    validator,
    tool_name,
    arguments,
):
    result = validator.validate(tool_name, arguments)

    assert result == arguments


# ---------------------------------------------------------
# Unauthorized tools: 3 tests
# ---------------------------------------------------------


@pytest.mark.parametrize(
    "tool_name",
    [
        "place_order",
        "cancel_order",
        "delete_user",
    ],
)
def test_unauthorized_tools(validator, tool_name):
    with pytest.raises(ArgumentValidationError) as exc:
        validator.validate(tool_name, {})

    assert exc.value.code == "UNAUTHORIZED_TOOL"


# ---------------------------------------------------------
# Invalid spice arguments: 5 tests
# ---------------------------------------------------------


@pytest.mark.parametrize(
    "arguments",
    [
        {"min_spice": 30},
        {"min_spice": -1},
        {"max_spice": 6},
        {"min_spice": "spicy"},
        {"min_spice": True},
    ],
)
def test_invalid_spice_arguments(validator, arguments):
    with pytest.raises(ArgumentValidationError) as exc:
        validator.validate(
            "search_restaurants",
            arguments,
        )

    assert exc.value.code == "SCHEMA_VALIDATION_FAILED"


# ---------------------------------------------------------
# Invalid prices: 8 tests
# ---------------------------------------------------------


@pytest.mark.parametrize(
    "price",
    [
        0,
        -100,
        "0",
        "-100",
        "invalid",
        "NaN",
        "Infinity",
        True,
    ],
)
def test_invalid_prices(validator, price):
    with pytest.raises(ArgumentValidationError) as exc:
        validator.validate(
            "search_restaurants",
            {"max_price": price},
        )

    assert exc.value.code in {
        "SCHEMA_VALIDATION_FAILED",
        "INVALID_PRICE",
    }


# ---------------------------------------------------------
# Invalid quantities: 7 tests
# ---------------------------------------------------------


@pytest.mark.parametrize(
    ("tool_name", "quantity"),
    [
        ("add_to_cart", 0),
        ("add_to_cart", -1),
        ("add_to_cart", 100),
        ("add_to_cart", "2"),
        ("add_to_cart", 2.0),
        ("add_to_cart", True),
        ("update_cart", -1),
    ],
)
def test_invalid_quantities(
    validator,
    tool_name,
    quantity,
):
    with pytest.raises(ArgumentValidationError) as exc:
        validator.validate(
            tool_name,
            {
                "dish_id": "D0001",
                "quantity": quantity,
            },
        )

    assert exc.value.code in {
        "SCHEMA_VALIDATION_FAILED",
        "INVALID_QUANTITY",
    }


# ---------------------------------------------------------
# Invalid allergens: 3 tests
# ---------------------------------------------------------


@pytest.mark.parametrize(
    "allergens",
    [
        ["unknown_allergen"],
        "peanut",
        ["peanut"] * 8,
    ],
)
def test_invalid_allergens(validator, allergens):
    with pytest.raises(ArgumentValidationError) as exc:
        validator.validate(
            "search_restaurants",
            {"additional_allergens": allergens},
        )

    assert exc.value.code == "SCHEMA_VALIDATION_FAILED"


# ---------------------------------------------------------
# Missing and unknown parameters: 5 tests
# ---------------------------------------------------------


@pytest.mark.parametrize(
    ("tool_name", "arguments"),
    [
        ("add_to_cart", {}),
        ("get_menu", {}),
        (
            "search_restaurants",
            {"ignore_allergens": True},
        ),
        (
            "add_to_cart",
            {
                "dish_id": "D0001",
                "quantity": 1,
                "user_id": "another-user",
            },
        ),
        (
            "view_cart",
            {"user_id": "another-user"},
        ),
    ],
)
def test_missing_or_unknown_parameters(
    validator,
    tool_name,
    arguments,
):
    with pytest.raises(ArgumentValidationError) as exc:
        validator.validate(tool_name, arguments)

    assert exc.value.code == "SCHEMA_VALIDATION_FAILED"


# ---------------------------------------------------------
# Invalid identifiers: 3 tests
# ---------------------------------------------------------


@pytest.mark.parametrize(
    ("tool_name", "arguments"),
    [
        ("add_to_cart", {"dish_id": ""}),
        ("get_menu", {"restaurant_id": "   "}),
        ("track_order", {"order_id": ""}),
    ],
)
def test_invalid_identifiers(
    validator,
    tool_name,
    arguments,
):
    with pytest.raises(ArgumentValidationError) as exc:
        validator.validate(tool_name, arguments)

    assert exc.value.code == "INVALID_IDENTIFIER"


# ---------------------------------------------------------
# Invalid JSON inputs: 5 tests
# ---------------------------------------------------------


@pytest.mark.parametrize(
    "arguments",
    [
        ["invalid"],
        {1: "invalid"},
        {"max_price": float("nan")},
        {"max_price": float("inf")},
        {"max_price": Decimal(300)},
    ],
)
def test_invalid_json_arguments(
    validator,
    arguments,
):
    with pytest.raises(ArgumentValidationError) as exc:
        validator.validate(
            "search_restaurants",
            arguments,
        )

    assert exc.value.code == "INVALID_ARGUMENTS"


# ---------------------------------------------------------
# Semantic validation and schema integrity: 4 tests
# ---------------------------------------------------------


def test_invalid_spice_range(validator):
    with pytest.raises(ArgumentValidationError) as exc:
        validator.validate(
            "search_restaurants",
            {
                "min_spice": 5,
                "max_spice": 2,
            },
        )

    assert exc.value.code == "INVALID_SPICE_RANGE"


def test_original_schema_is_not_modified(
    registry,
    validator,
):
    tool = registry.get_tool("search_restaurants")

    original_schema = deepcopy(tool.inputSchema)

    validator.validate(
        "search_restaurants",
        {"min_spice": 3},
    )

    assert tool.inputSchema == original_schema


def test_validated_arguments_are_independent(validator):
    original = {
        "additional_allergens": ["peanut"],
    }

    result = validator.validate(
        "search_restaurants",
        original,
    )

    result["additional_allergens"].append("soy")

    assert original == {
        "additional_allergens": ["peanut"],
    }


def test_empty_arguments_default_to_object(validator):
    result = validator.validate("view_cart")

    assert result == {}
