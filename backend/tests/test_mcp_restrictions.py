from datetime import datetime
from decimal import Decimal
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio
from mcp.server.fastmcp.exceptions import ToolError
from sqlalchemy.orm import sessionmaker
from test_catalogue import db as db  # noqa: PLC0414

from backend.app.agent.argument_validator import (
    ArgumentValidationError,
    ArgumentValidator,
)
from backend.app.agent.mcp_client import GenieMCPClient
from backend.app.agent.tool_executor import SafeToolExecutor
from backend.app.agent.tool_registry import (
    ToolRegistry,
    ToolRegistryError,
)
from backend.app.api.main import create_mcp_server
from backend.app.mcp import authentication, server
from backend.app.models.user import User
from backend.app.recommendation.availability import IST
from backend.app.schemas.cart import AddToCartRequest
from backend.app.schemas.restriction import (
    RestrictionStateResponse,
    RestrictionUpdateResponse,
)
from backend.app.services.cart_service import (
    add_to_cart,
    get_cart,
)

FIXED_TIME = datetime(2026, 12, 26, 19, 0, tzinfo=IST)


def create_customer(
    db,
    email="mcp-restriction@example.com",
    allergens=("peanut",),
    is_active=True,
):
    customer = User(
        name="MCP Restriction Test User",
        email=email,
        city="Bengaluru",
        address="Test delivery address",
        diet="veg",
        allergens=list(allergens),
        budget=Decimal(500),
        is_active=is_active,
    )

    db.add(customer)
    db.commit()

    return customer


@pytest.fixture
def customer(db):
    return create_customer(db)


@pytest.fixture
def authenticated_customer(
    db,
    customer,
    monkeypatch,
):
    session_factory = sessionmaker(
        bind=db.get_bind(),
        expire_on_commit=False,
    )

    monkeypatch.setattr(
        authentication,
        "SessionLocal",
        session_factory,
    )

    token = authentication.authenticated_user_id.set(customer.id)

    try:
        yield customer
    finally:
        authentication.authenticated_user_id.reset(token)


@pytest_asyncio.fixture
async def registry():
    mcp_server = create_mcp_server()

    tools = await mcp_server.list_tools()

    return ToolRegistry(tools)


@pytest.fixture
def fixed_clock(monkeypatch):
    from backend.app.recommendation import availability, search
    from backend.app.services import cart_service

    original_open = availability.is_restaurant_open
    original_search = search.search_dishes
    original_add = cart_service.add_to_cart

    def fixed_open(restaurant, now=None):
        return original_open(
            restaurant,
            now=now or FIXED_TIME,
        )

    def fixed_search(db, user, request, now=None):
        return original_search(
            db,
            user,
            request,
            now=now or FIXED_TIME,
        )

    def fixed_add(db, user, request, now=None):
        return original_add(
            db,
            user,
            request,
            now=now or FIXED_TIME,
        )

    monkeypatch.setattr(
        server,
        "is_restaurant_open",
        fixed_open,
    )

    monkeypatch.setattr(
        server,
        "search_dishes",
        fixed_search,
    )

    monkeypatch.setattr(
        cart_service,
        "add_to_cart",
        fixed_add,
    )


# SECTION 1: Registration and permissions


@pytest.mark.asyncio
async def test_all_twelve_tools_registered():
    mcp_server = create_mcp_server()

    tools = await mcp_server.list_tools()

    assert len(tools) == 12

    names = {tool.name for tool in tools}

    assert "get_restrictions" in names
    assert "add_restrictions" in names


def test_eight_model_callable_tools(registry):
    assert len(registry.get_model_tool_names()) == 8


def test_two_protected_tools(registry):
    assert set(registry.get_protected_tool_names()) == {
        "place_order",
        "cancel_order",
    }


def test_two_trusted_application_tools(registry):
    assert set(registry.get_trusted_application_tool_names()) == {
        "get_restrictions",
        "add_restrictions",
    }


@pytest.mark.parametrize(
    "tool_name",
    [
        "get_restrictions",
        "add_restrictions",
    ],
)
def test_restriction_tools_not_model_callable(
    registry,
    tool_name,
):
    assert not registry.is_model_callable(tool_name)

    with pytest.raises(ToolRegistryError):
        registry.authorize_model_call(tool_name)


def test_restrictions_excluded_from_gemini(registry):
    declarations = registry.build_function_declarations()

    names = {declaration.name for declaration in declarations}

    assert len(names) == 8
    assert "get_restrictions" not in names
    assert "add_restrictions" not in names


@pytest.mark.parametrize(
    "tool_name",
    [
        "get_restrictions",
        "add_restrictions",
    ],
)
def test_argument_validator_blocks_restriction_tools(
    registry,
    tool_name,
):
    validator = ArgumentValidator(registry)

    with pytest.raises(ArgumentValidationError) as exc:
        validator.validate(tool_name, {})

    assert exc.value.code == "UNAUTHORIZED_TOOL"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tool_name",
    [
        "get_restrictions",
        "add_restrictions",
    ],
)
async def test_executor_blocks_restriction_tools(
    registry,
    tool_name,
):
    client = Mock(spec=GenieMCPClient)
    client.call_tool = AsyncMock()

    executor = SafeToolExecutor(
        registry,
        client,
    )

    result = await executor.execute(
        tool_name,
        {},
    )

    assert result.success is False
    assert result.executed is False
    assert result.error_code == "UNAUTHORIZED_TOOL"

    client.call_tool.assert_not_awaited()


# SECTION 2: Authentication


def test_get_restrictions_requires_authentication():
    token = authentication.authenticated_user_id.set(None)

    try:
        with pytest.raises(authentication.MCPAuthenticationError):
            server.get_restrictions()
    finally:
        authentication.authenticated_user_id.reset(token)


def test_add_restrictions_requires_authentication():
    token = authentication.authenticated_user_id.set(None)

    try:
        with pytest.raises(authentication.MCPAuthenticationError):
            server.add_restrictions(["soy"])
    finally:
        authentication.authenticated_user_id.reset(token)


def test_inactive_customer_rejected(
    db,
    authenticated_customer,
):
    authenticated_customer.is_active = False
    db.commit()

    with pytest.raises(authentication.MCPAuthenticationError):
        server.get_restrictions()


# SECTION 3: Restriction retrieval


def test_get_initial_restrictions(
    authenticated_customer,
):
    result = server.get_restrictions()

    assert isinstance(
        result,
        RestrictionStateResponse,
    )

    assert result.stored_allergens == ["peanut"]
    assert result.additional_allergens == []
    assert result.effective_allergens == ["peanut"]
    assert result.cart_id is None
    assert result.cart_version == 0
    assert result.has_conflicts is False


def test_read_does_not_create_cart(
    db,
    authenticated_customer,
):
    server.get_restrictions()

    assert (
        get_cart(
            db,
            authenticated_customer,
        )
        is None
    )


def test_retrieve_persisted_restrictions(
    authenticated_customer,
):
    server.add_restrictions(["soy", "egg"])

    result = server.get_restrictions()

    assert result.additional_allergens == [
        "egg",
        "soy",
    ]

    assert result.effective_allergens == [
        "egg",
        "peanut",
        "soy",
    ]


# SECTION 4: Additive persistence


def test_add_restrictions_success(
    authenticated_customer,
):
    result = server.add_restrictions(["soy"])

    assert isinstance(
        result,
        RestrictionUpdateResponse,
    )

    assert result.changed is True
    assert result.newly_added == ["soy"]
    assert result.cart_version == 1
    assert result.effective_allergens == [
        "peanut",
        "soy",
    ]


def test_duplicate_restriction_is_idempotent(
    authenticated_customer,
):
    first = server.add_restrictions(["soy"])
    second = server.add_restrictions(["soy"])

    assert second.changed is False
    assert second.newly_added == []
    assert second.cart_version == first.cart_version


def test_restrictions_are_additive(
    authenticated_customer,
):
    server.add_restrictions(["soy"])

    result = server.add_restrictions(["egg"])

    assert result.additional_allergens == [
        "egg",
        "soy",
    ]

    assert result.newly_added == ["egg"]
    assert result.cart_version == 2


def test_profile_allergens_are_preserved(
    db,
    authenticated_customer,
):
    server.add_restrictions(["soy"])

    db.refresh(authenticated_customer)

    assert authenticated_customer.allergens == ["peanut"]


def test_user_isolation(
    db,
    authenticated_customer,
):
    server.add_restrictions(["soy"])

    other = create_customer(
        db,
        email="other-mcp@example.com",
        allergens=(),
    )

    token = authentication.authenticated_user_id.set(other.id)

    try:
        result = server.get_restrictions()

        assert result.effective_allergens == []
        assert result.cart_id is None

        server.add_restrictions(["egg"])

    finally:
        authentication.authenticated_user_id.reset(token)

    result = server.get_restrictions()

    assert result.additional_allergens == ["soy"]
    assert "egg" not in result.effective_allergens


# SECTION 5: Cart conflicts


def test_existing_cart_conflict_detected(
    db,
    authenticated_customer,
):
    add_to_cart(
        db,
        authenticated_customer,
        AddToCartRequest(
            dish_id="D008",
            quantity=2,
        ),
        now=FIXED_TIME,
    )

    result = server.add_restrictions(["soy"])

    assert result.has_conflicts is True
    assert len(result.conflicts) == 1

    conflict = result.conflicts[0]

    assert conflict.dish_id == "D008"
    assert conflict.quantity == 2
    assert conflict.conflicting_allergens == ["soy"]


def test_conflicting_cart_item_not_deleted(
    db,
    authenticated_customer,
):
    add_to_cart(
        db,
        authenticated_customer,
        AddToCartRequest(dish_id="D008"),
        now=FIXED_TIME,
    )

    server.add_restrictions(["soy"])

    cart = server.view_cart()

    assert len(cart.items) == 1
    assert cart.items[0].dish_id == "D008"


def test_conflict_visible_in_subsequent_read(
    db,
    authenticated_customer,
):
    add_to_cart(
        db,
        authenticated_customer,
        AddToCartRequest(dish_id="D008"),
        now=FIXED_TIME,
    )

    server.add_restrictions(["soy"])

    result = server.get_restrictions()

    assert result.has_conflicts
    assert result.conflicts[0].dish_id == "D008"


def test_remove_conflict_preserves_restriction(
    db,
    authenticated_customer,
):
    add_to_cart(
        db,
        authenticated_customer,
        AddToCartRequest(dish_id="D008"),
        now=FIXED_TIME,
    )

    server.add_restrictions(["soy"])
    server.remove_from_cart("D008")

    result = server.get_restrictions()

    assert result.has_conflicts is False
    assert result.additional_allergens == ["soy"]


# SECTION 6: Commerce integration


def test_search_respects_persisted_allergens(
    authenticated_customer,
    fixed_clock,
):
    server.add_restrictions(["soy"])

    result = server.search_restaurants(
        max_price=Decimal(500),
        limit=50,
    )

    assert result.results

    dish_ids = {dish.dish_id for dish in result.results}

    assert "D001" in dish_ids
    assert "D003" not in dish_ids
    assert "D008" not in dish_ids

    for dish in result.results:
        assert "soy" not in dish.allergens
        assert "peanut" not in dish.allergens


def test_menu_respects_persisted_allergens(
    authenticated_customer,
    fixed_clock,
):
    server.add_restrictions(["soy"])

    result = server.get_menu("R001")

    assert result.results

    dish_ids = {dish.dish_id for dish in result.results}

    assert "D001" in dish_ids
    assert "D003" not in dish_ids
    assert "D008" not in dish_ids


def test_unsafe_addition_blocked(
    authenticated_customer,
    fixed_clock,
):
    server.add_restrictions(["soy"])

    with pytest.raises(
        ToolError,
        match="ALLERGEN_VIOLATION",
    ):
        server.add_to_cart("D008")

    result = server.get_restrictions()

    assert result.additional_allergens == ["soy"]


def test_compatible_addition_allowed(
    authenticated_customer,
    fixed_clock,
):
    server.add_restrictions(["soy"])

    cart = server.add_to_cart("D001")

    assert cart.total_quantity == 1
    assert cart.additional_allergens == ["soy"]


# SECTION 7: MCP input schemas


def test_add_restrictions_input_schema(registry):
    tool = registry.get_tool("add_restrictions")

    schema = tool.inputSchema

    assert schema["type"] == "object"
    assert "allergens" in schema["required"]

    allergens = schema["properties"]["allergens"]

    assert allergens["minItems"] == 1
    assert allergens["maxItems"] == 7


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"allergens": []},
        {"allergens": ["sesame"]},
        {"allergens": ["unknown"]},
        {"allergens": "soy"},
        {"allergens": ["soy"] * 8},
    ],
)
def test_invalid_mcp_arguments_rejected(
    registry,
    arguments,
):
    from jsonschema import Draft202012Validator

    tool = registry.get_tool("add_restrictions")

    validator = Draft202012Validator(tool.inputSchema)

    assert not validator.is_valid(arguments)


def test_valid_mcp_arguments_accepted(registry):
    from jsonschema import Draft202012Validator

    tool = registry.get_tool("add_restrictions")

    validator = Draft202012Validator(tool.inputSchema)

    assert validator.is_valid({"allergens": ["soy", "egg"]})
